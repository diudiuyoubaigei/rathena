#!/usr/bin/env python3
"""Offline market-counter source contracts and synthetic menus; not a script VM."""
from itertools import product
from pathlib import Path
import re
import unittest


ROOT = Path(__file__).resolve().parents[2]


def read(path):
    return (ROOT / path).read_text(encoding='utf-8')


def code(source):
    lines = re.sub(r'//.*', '', source).splitlines()
    return ' '.join(line.strip() for line in lines if line.strip())


SOURCE = read('npc/custom/cz/cz_market_desk.txt')
NPC = code(SOURCE)
WIRE = code(read('src/common/cz_market_desk.hpp'))
MAP = code(read('src/map/cz_market_desk.inc'))
ENGINE = read('src/map/script.cpp')
SIZE = int(re.search(r'page_size\s*=\s*(\d+)', WIRE)[1])


def section(start, end):
    return NPC.split('L_' + start + ': ', 1)[1].split(' L_' + end + ':', 1)[0]


def statements(pattern, text):
    """Read just the counter's straight-line options/branches. Never skip unknown code."""
    matches = list(re.finditer(pattern, text))
    if ' '.join(m[0] for m in matches) != text:
        raise AssertionError('Unrecognized counter statements: ' + text)
    return [m.groups() for m in matches]


class MarketCounter(unittest.TestCase):
    def test_entry_and_builtin(self):
        conf = read('npc/scripts_custom.conf')
        self.assertEqual(len(re.findall(r'^\s*npc:\s*npc/custom/cz/cz_market_desk\.txt\s*(?://.*)?$', conf, re.M)), 1)
        self.assertIn('prontera,176,189,4\tscript\t托管柜台::cz_market_desk\t', SOURCE)
        for check in ('npc_name2id("cz_market_desk")', 'map_mapid2mapname(sd.m),"prontera"',
                      'nd->x == 176 && nd->y == 189', 'nd->u.scr.script == st.script'):
            self.assertIn(check, MAP)
        for suffix in ('script.inc', 'script_def.inc'):
            self.assertIn('#include <custom/' + suffix + '>', ENGINE)
        self.assertEqual(code(read('src/custom/script_def.inc')).count('BUILDIN_DEF(cz_market_page,"iii")'), 1)
        builtin = code(read('src/custom/script.inc')).split('BUILDIN_FUNC(cz_market_page) {', 1)[1].split('return SCRIPT_CMD_SUCCESS;', 1)[0]
        self.assertIn('cz_map::desk_call(*st, script_getnum64(st,2), script_getnum64(st,3), script_getnum64(st,4))', builtin)
        self.assertIn('if (code == cz_map::desk_wait) st->state = RERUNLINE; else { st->state = RUN; script_pushint(st,code); }', builtin)
        self.assertNotRegex(NPC, r'\b(?:query_sql|callsub|getitem|delitem|Zeny|atcommand|attachrid)\b')
        self.assertEqual(set(re.findall(r'callfunc\("([^"]+)"', NPC)), {'F_InsertComma'})

    def test_modes_and_page_exports(self):
        self.assertEqual(SIZE, 5)
        self.assertIn('Mode : uint8 { all, mine, leading, claims, cancel, receipt }', WIRE)
        self.assertIn('p.count > page_size', WIRE)
        self.assertIn('p.more && p.count != page_size', WIRE)
        self.assertIn('q.mode != Mode::claims || !q.filter', WIRE)
        self.assertIn('if (p.status != cz_desk::Status::ok) return static_cast<int32>(p.status);', MAP)
        self.assertIn('setd_sub_num(&st,nullptr,".@mk_more",0,p.more,nullptr);', MAP)
        self.assertIn('for (int32 i = 0; i < p.count; ++i)', MAP)
        self.assertIn('setd_sub_str(&st,nullptr,".@mk_order$",i,std::to_string(r.order).c_str(),nullptr);', MAP)
        fields = {'kind': 'type', 'item': 'item_id', 'qty': 'quantity', 'price': 'price', 'bid': 'high',
                  'step': 'step', 'end': 'static_cast<int64>(r.expires)', 'own': 'mine', 'lead': 'leading'}
        for key, field in fields.items():
            value = field if key == 'end' else 'r.' + field
            self.assertIn(f'setd_sub_num(&st,nullptr,".@mk_{key}",i,{value},nullptr);', MAP)
            self.assertIn(f'.@mk_{key}[.@i]', NPC)
        self.assertIn('return p.count;', MAP)
        self.assertEqual(re.findall(r'cz_market_page\(([^)]*)\)', NPC),
                         ['5, 0, 0', '.@mode, .@filter, .@action', '0, .@id, 0', '4, .@filter, .@i + 1'])

    def test_first_page_and_requery(self):
        self.assertTrue(section('Desk', 'First').endswith(
            '.@mode = select("全场订单:我的挂单与撤单:我领先的竞拍:我的待领:核对上次撤单结果:发布挂单:离开") - 1; '
            'if (.@mode < 0 || .@mode > 5) close; clear; if (.@mode == 4) { '
            '.@result = cz_market_page(5, 0, 0); goto L_Result; } if (.@mode == 5) goto L_Post; .@filter = 0;'))
        # Home and a new filter both reset the cursor, but only the desk clears the filter.
        self.assertEqual(section('First', 'Read'), '.@page = 1; .@action = 0;')
        self.assertEqual(section('Read', 'List'),
                         '.@n = cz_market_page(.@mode, .@filter, .@action); '
                         'if (.@n < 0) { .@result = .@n; goto L_Result; } if (.@n > 5) close;')
        self.assertIn('if (!.@n) mes "本页暂无记录。', NPC)
        for guard in ('filter < 0 || filter > INT32_MAX', '(mode < 4 && action > 2) || (mode == 3 && filter)',
                      'old.query.mode != q.mode || old.query.filter != q.filter',
                      'if (action == 1 && (!old.more || !old.count)) return stale;',
                      'q.after = action == 1 ? old.rows[old.count-1].id : old.query.after;'):
            self.assertIn(guard, MAP)

    def test_numbered_menus_and_gbk_limit(self):
        self.assertEqual(SOURCE.encode('gbk').decode('gbk'), SOURCE)
        select = ENGINE.split('BUILDIN_FUNC(select)', 1)[1].split('\n}', 1)[0]
        limit = int(re.search(r'StringBuf_Length\(&buf\) >= (\d+)', select)[1])
        self.assertIn('sd->npc_menu >= 0xff', select)
        self.assertIn('safestrncpy(item_name, i_data->ename.c_str(), ITEM_NAME_LENGTH);', ENGINE)
        bounds = read('src/common/mmo.hpp')
        name_bytes = int(re.search(r'#define ITEM_NAME_LENGTH (\d+)', bounds)[1]) - 1
        quantity = int(re.search(r'#define MAX_AMOUNT (\d+)', bounds)[1])
        for fixed in re.findall(r'select\("([^"]*)"\)', NPC):
            self.assertLess(len(fixed.encode('gbk')), limit)
            self.assertNotIn('', fixed.split(':'))

        rows, controls = section('List', 'Post').split(' .@opts = .@n; .@next = 0; .@search = 0; ')
        self.assertIn('.@menu$ = ""; for (.@i = 0; .@i < .@n; .@i++) {', rows)
        self.assertIn('if (.@mode == 3) .@label$ = .@reason$[.@k]; else .@label$ = .@kind$[.@k];', rows)
        self.assertIn('.@name$ = getitemname(.@mk_item[.@i]);', rows)
        self.assertIn('.@what$[.@i] = .@name$ + " #" + .@mk_item[.@i] + " × " + .@mk_qty[.@i];', rows)
        self.assertIn('if (.@name$ == "null" || .@name$ == "") .@name$ = "物品";', rows)
        self.assertIn('.@name$ = replacestr(.@name$, ":", "：");', rows)
        self.assertIn('.@brief$ = .@name$ + " × " + .@mk_qty[.@i];', rows)
        self.assertIn('callfunc("F_InsertComma", .@mk_qty[.@i]) + " 金币"; .@brief$ = .@what$[.@i];', rows)
        self.assertTrue(rows.endswith('.@menu$ += (.@i + 1) + ". " + .@label$ + " · " + .@brief$ + ":"; }'))
        self.assertIn('setarray .@kind$[1], "定价", "求购", "竞拍";', NPC)
        self.assertIn('setarray .@reason$[1], "买入物品", "成交款", "退款", "退回物品";', NPC)

        # Extract both sides independently: visible controls and the actual pick dispatch.
        optional, rest = controls.split('.@pick = select(.@menu$ + "')
        appends = statements(r'if \(([^()]+)\) \{ \.@opts\+\+; \.@(\w+) = \.@opts; \.@menu\$ \+= "([^"]+)"; \}', optional.strip())
        tail, dispatch = rest.split('"); if (.@pick < 1) close; clear; if (.@pick <= .@n) goto L_Detail; ')
        self.assertTrue(dispatch.endswith(' close;'))
        routes = statements(r'if \(\.@pick == \.@(\w+)(?: \+ (\d+))?\) (\{ [^{}]+ \}|goto L_\w+;)',
                            dispatch.removesuffix(' close;'))
        expected = {'下一页': '.@page++; .@action = 1; goto L_Read;',
                    '按物品编号筛选': 'if (input(.@number, 0, 2147483647) != 0) close; .@filter = .@number; clear; goto L_First;',
                    '刷新本页': '.@action = 2; goto L_Read;', '回首页': 'goto L_First;',
                    '返回柜台': 'goto L_Desk;', '离开': 'close;'}
        # A full name of ASCII colons doubles in GBK after escaping. Also exercise Chinese names.
        names = (':' * name_bytes, '药' * (name_bytes // 2) + ':' * (name_bytes % 2))
        post = section('Post', 'Trade')
        materials = [int(i) for i in re.search(r'setarray \.@items\[0\], ([0-9, ]+);', post)[1].split(', ')]
        self.assertEqual(materials, [756, 757, 984, 985, 909, 914, 935, 998, 999, 1002, 1003, 1010, 1011])
        self.assertIn('随身总数含受保护的材料，不等于可交数量', post)
        self.assertIn('.@menu$ = ""; for (.@j = 0; .@j < getarraysize(.@items); .@j++) { .@id = .@items[.@j]; '
                      '.@total = countitem(.@id) + rentalcountitem(.@id); '
                      '.@menu$ += replacestr(getitemname(.@id), ":", "-") + " #" + .@id + "（随身 " + .@total + "）:"; } '
                      '.@pick = select(.@menu$ + "返回柜台") - 1; clear; '
                      'if (.@pick < 0 || .@pick >= getarraysize(.@items)) goto L_Desk; .@id = .@items[.@pick];', post)
        for name, encoding in product(names, ('gbk', 'utf-8')):
            menu = ''.join(name.replace(':', '-') + f' #{item}（随身 2147483647）:' for item in materials) + '返回柜台'
            self.assertEqual(len(menu.split(':')), len(materials) + 1)
            self.assertLess(len(menu.split(':')), 0xff)
            self.assertLess(len(menu.encode(encoding)), limit)
        # The wire only permits more on a full page; include short/empty + more as UI stress cases.
        for mode, n, more in product(range(4), range(SIZE + 1), (False, True)):
            with self.subTest(mode=mode, rows=n, more=more):
                numbers = {'opts': n, 'next': 0, 'search': 0}
                available = {'.@mk_more': more, '.@mode != 3': mode != 3}
                suffix = ''
                for guard, key, text in appends:
                    if available[guard]:
                        numbers['opts'] += 1
                        numbers[key] = numbers['opts']
                        suffix += text
                actions = {}
                for key, offset, body in routes:
                    pick = numbers[key] + int(offset or 0)
                    if not pick:  # disabled optional control, rejected by pick < 1
                        continue
                    self.assertGreater(pick, n)
                    self.assertNotIn(pick, actions)
                    actions[pick] = re.sub(r'^mes "[^"]+"; ', '', body.strip('{} '))
                controls = (suffix + tail).split(':')
                self.assertEqual(controls, (['下一页'] if more else []) + (['按物品编号筛选'] if mode != 3 else [])
                                 + ['刷新本页', '回首页', '返回柜台', '离开'])
                self.assertEqual(actions, {j: expected[c] for j, c in enumerate(controls[:-1], n + 1)})
                self.assertEqual(actions.get(n + len(controls), 'close;'), expected[controls[-1]])
                for name in names:
                    label = '退回物品' if mode == 3 else '竞拍'
                    brief = name.replace(':', '：') + f' × {quantity}'
                    menu = ''.join(f'{i+1}. {label} · {brief}:' for i in range(n)) + suffix + tail
                    self.assertEqual(len(menu.split(':')), n + len(controls))
                    self.assertLess(len(menu.split(':')), 0xff)
                    self.assertLess(len(menu.encode('gbk')), limit)

    def test_trade_builtins_and_arguments(self):
        defs = code(read('src/custom/script_def.inc'))
        builtin = code(read('src/custom/script.inc'))
        for name, signature in (('quote', 'iiiiiii'), ('confirm', '')):
            self.assertEqual(defs.count(f'BUILDIN_DEF(cz_market_{name},"{signature}")'), 1)
            self.assertEqual(builtin.count(f'BUILDIN_FUNC(cz_market_{name})'), 1)
        quote = builtin.split('BUILDIN_FUNC(cz_market_quote)', 1)[1].split('return SCRIPT_CMD_SUCCESS;', 1)[0]
        self.assertEqual(re.findall(r'script_getnum64\(st,(\d+)\)', quote), list('2345678'))
        self.assertIn('cz_map::market_confirm(*st)', builtin)
        self.assertIn('sent.filter != id || sent.after || (hours != 24 && hours != 72)', WIRE)
        self.assertIn('const auto& r = page.rows[row-1];', WIRE)
        self.assertIn('hours || step || !r.plain || r.mine || r.leading || r.type != kind || r.item_id != id', WIRE)
        self.assertEqual(re.findall(r'cz_market_quote\(([^)]*)\)', NPC),
                         ['.@k, .@row, .@id, .@qty, .@price, .@step, .@hours'])
        self.assertEqual(re.findall(r'cz_market_confirm\(([^)]*)\)', NPC), [''])

    def test_post_terms_and_input_bounds(self):
        post = section('Post', 'Trade')
        self.assertEqual(NPC.count('goto L_Post;'), 1)
        self.assertIn('setarray .@tag$[1], "整批定价", "求购单价", "整批起价";', NPC)
        self.assertIn('.@k = select("定价寄售:求购:拍卖:返回柜台"); clear; if (.@k < 1 || .@k > 3) goto L_Desk;', post)
        self.assertTrue(re.sub(r'mes [^;]+; ', '', post).endswith(
            'if (input(.@qty, 1, 30000) != 0) goto L_Invalid; '
            'if (input(.@price, 1, MAX_ZENY) != 0) goto L_Invalid; .@step = 0; '
            'if (.@k == 3) { if (input(.@step, 1, MAX_ZENY) != 0) goto L_Invalid; } '
            '.@term = select("24 小时:72 小时:返回柜台"); clear; if (.@term < 1 || .@term > 2) goto L_Desk; '
            '.@hours = (.@term == 1 ? 24 : 72); .@row = 0; .@n = cz_market_page(0, .@id, 0); '
            'if (.@n < 0) { .@result = .@n; goto L_Result; } goto L_Quote;'))
        # input() stores a clamped amount even on error; a nonzero return must never reach quote.
        self.assertIn('cap_value(amount,min,max)', ENGINE)
        self.assertEqual(section('Invalid', 'Payout'), 'mes "输入已取消或超出范围，未提交。"; next; goto L_Desk;')
        self.assertEqual(NPC.count('goto L_Quote;'), 1)

    def test_public_row_trade_choices_and_terms(self):
        detail, trade = section('Detail', 'Confirm'), section('Trade', 'Quote')
        self.assertIn('setarray .@deal$[1], "整批买入", "按数量交货", "整笔出价";', NPC)
        guard, first, compare = re.search(
            r'if \(([^()]+)\) \{ \.@choice = select\("返回本页:" \+ \.@deal\$\[\.@k\] \+ ":本页比价"\); '
            r'if \(\.@choice == (\d+)\) goto L_Trade; clear; if \(\.@choice == (\d+)\) goto L_Compare; '
            r'goto L_List; \}', detail).groups()
        self.assertEqual((first, compare), ('2', '3'))
        self.assertEqual(NPC.count('goto L_Compare;'), 1)
        self.assertEqual(NPC.count('goto L_Trade;'), 1)
        second = re.search(r'if \(select\("取消，返回柜台:确认提交"\) != (\d+)\) \{ clear; goto L_Desk; \} '
                           r'clear; \.@result = cz_market_confirm\(\);$', section('Quote', 'TradeResult'))[1]
        for mode, plain, own, lead, ask, accept in product(range(4), (0, 1), (0, 1), (0, 1), (1, 2, 3), (1, 2)):
            with self.subTest(state=(mode, plain, own, lead), choices=(ask, accept)):
                values = {'.@mode == 0': mode == 0, '.@mk_plain[.@i]': plain,
                          '.@mk_own[.@i]': own, '.@mk_lead[.@i]': lead}
                offered = all(bool(values[term.lstrip('!')]) != term.startswith('!') for term in guard.split(' && '))
                self.assertEqual(offered, (mode, plain, own, lead) == (0, 1, 0, 0))
                self.assertEqual(offered and ask == int(compare),
                                 (mode, plain, own, lead, ask) == (0, 1, 0, 0, 3))
                self.assertEqual(offered and ask == int(first) and accept == int(second),
                                 (mode, plain, own, lead, ask, accept) == (0, 1, 0, 0, 2, 2))
        # Only a request can override quantity. Only an auction can override the displayed price.
        self.assertEqual(re.sub(r'mes [^;]+; ', '', trade),
                         '.@row = .@i + 1; .@id = .@mk_item[.@i]; .@qty = .@mk_qty[.@i]; .@price = .@mk_price[.@i]; '
                         '.@step = 0; .@hours = 0; if (.@k == 2) { '
                         'if (input(.@qty, 1, .@mk_qty[.@i]) != 0) goto L_Invalid; } else if (.@k == 3) { '
                         '.@minimum = .@price; if (.@mk_bid[.@i]) .@minimum = .@mk_bid[.@i] + .@mk_step[.@i]; '
                         'if (.@minimum > MAX_ZENY) { next; goto L_List; } '
                         'if (input(.@price, .@minimum, MAX_ZENY) != 0) goto L_Invalid; } clear;')

    def test_compare_same_page_read_only(self):
        self.assertEqual(section('Compare', 'CompareView'), '.@trial = 0;')
        view = section('CompareView', 'Detail')
        self.assertIn('仅列本页同款可交易单，按原行号展示。不同类型不比高低，不代表全服最低价。', view)
        self.assertIn('页面有效期 30 秒，超时请刷新后重新选单', view)
        # A shorter refresh only replaces the first n slots; never scan the array's old tail.
        self.assertIn('.@cap = 0; for (.@j = 0; .@j < .@n; .@j++) { '
                      'if (!.@mk_plain[.@j] || .@mk_item[.@j] != .@mk_item[.@i]) continue; '
                      '.@count = .@mk_qty[.@j]; .@amount = .@mk_price[.@j]; '
                      '.@line$ = (.@j + 1) + ". " + .@kind$[.@mk_kind[.@j]] + " × " + .@count', view)
        self.assertEqual(set(re.findall(r'\.@mk_(\w+)', view)), {'item', 'plain', 'qty', 'kind', 'price', 'bid', 'step', 'wallet'})
        self.assertNotRegex(view, r'cz_market_|getarraysize|sortarray|strcharinfo|getcharid|setd\b')
        writes = re.findall(r'\.@(\w+\$?)\s*(?:[+\-*/]?=(?!=)|\+\+|--)', view)
        self.assertEqual(set(writes), {'cap', 'j', 'count', 'amount', 'line$', 'cents', 'unit$', 'units',
                                       'nextbid', 'choice', 'action', 'trial', 'held'})
        self.assertEqual(NPC.count('goto L_Detail;'), 2)
        self.assertEqual(re.findall(r'goto (\w+);', view), ['L_Detail', 'L_Read', 'L_CompareView', 'L_List'])
        self.assertTrue(re.sub(r'mes [^;]+; ', '', view).endswith(
            '.@choice = select("返回本页:回原订单详情:刷新本页" + (.@cap ? ":按数量试算求购" : "")); clear; '
            'if (.@choice == 2) goto L_Detail; if (.@choice == 3) { .@action = 2; goto L_Read; } '
            'if (.@choice == 4 && .@cap) { if (input(.@test, 1, .@cap) == 0) .@trial = .@test; '
            'clear; goto L_CompareView; } goto L_List;'))
        self.assertIn('d.quote = {}; d.quote_row = 0; d.page = {}; d.sent = q;', MAP)
        payout = code(read('src/map/cz_market_payout.inc'))
        self.assertIn('d.sent.key.expected != s.session.revision || DIFF_TICK(gettick(),d.started) >= 30000) return -3;', payout)
        self.assertIn('if (!cz_desk::trade_row(d.page,d.sent,kind,row,id,quantity,price,step,hours,offer)) return -3;', payout)
        self.assertIn('const auto status = trade_recheck(*sd,offer,static_cast<uint8>(row),s.version[pack]+1,p.intent);', payout)

    def test_compare_price_units_and_bounds(self):
        view = section('CompareView', 'Detail')
        fixed, request, auction = re.split(r'if \(\.@mk_kind\[\.@j\] == [123]\) \{ ', view)[1:]
        self.assertEqual(re.findall(r'if \(\.@mk_kind\[\.@j\] == (\d+)\)', view), ['1', '2', '3'])
        self.assertIn('!r.type || !r.quantity', WIRE)
        self.assertIn('int64 i1, int64 i2', ENGINE)
        self.assertIn('.@cents = (.@amount * 100 + .@count / 2) / .@count;', fixed)
        self.assertIn('callfunc("F_InsertComma", .@cents / 100) + "." + (.@cents % 100 < 10 ? "0" : "") + (.@cents % 100)', fixed)
        self.assertIn('if (!.@cents) .@unit$ = "不足 0.01";', fixed)
        self.assertIn('"整批寄售 " + callfunc("F_InsertComma", .@amount) + "，单件折算" + .@unit$', fixed)
        for amount, count, cents in ((1, 8, 13), (2, 3, 67), (1, 30000, 0), (2147483647, 1, 214748364700)):
            self.assertEqual((amount * 100 + count // 2) // count, cents)
        self.assertIn('if (.@count > .@cap) .@cap = .@count; .@units = (.@trial && .@trial < .@count ? .@trial : .@count);', request)
        self.assertIn('"单价 " + callfunc("F_InsertComma", .@amount) + "，交 " + .@units + " 件毛额 " + '
                      'callfunc("F_InsertComma", .@amount * .@units)', request)
        self.assertIn('未扣手续费，以交易预览为准', view)
        self.assertIn('uint64(r.price)*r.quantity + r.gross > MAX_ZENY', WIRE)
        self.assertIn('.@nextbid = .@amount; if (.@mk_bid[.@j]) {', auction)
        self.assertIn('.@nextbid = .@mk_bid[.@j] + .@mk_step[.@j]; } else .@line$ += "无人出价，起价 "', auction)
        self.assertIn('if (.@nextbid > MAX_ZENY) mes .@line$ + "，下一口超出金币上限，无法再加价。"; '
                      'else mes .@line$ + "，下一口整批至少 " + callfunc("F_InsertComma", .@nextbid);', auction)
        self.assertIn('t.price >= (t.high ? uint64(t.high)+t.step : t.listed)', code(read('src/common/cz_checkpoint.hpp')))

    def test_trade_preview_and_receipt_never_resubmit(self):
        preview, result = section('Quote', 'TradeResult'), section('TradeResult', 'Invalid')
        self.assertTrue(preview.startswith('.@result = cz_market_quote(.@k, .@row, .@id, .@qty, .@price, .@step, .@hours); '
                                           'if (.@result != 1) goto L_TradeResult; '
                                           'if (.@mk_units && .@mk_net <= 0) { .@result = -12; goto L_TradeResult; }'))
        for term in ('.@mk_order$[.@i]', '.@until$', '.@hours', 'getitemname(.@id) + " #" + .@id + " × " + .@qty',
                     '.@price', '.@step', '.@mk_cost', '.@mk_wallet', '.@mk_units', '.@mk_owned', '.@mk_net', '.@mk_fee',
                     '整笔出价', '累计成交额取整', '按起价试算', '出价不是成交', '待领', '页面有效期 30 秒'):
            self.assertIn(term, preview)
        self.assertEqual(preview.count('select('), 1)
        trade, follow = result.split(' L_Follow: ')
        refused, receipt = trade.split(' else { ')
        prefix = 'mes "[托管柜台]"; .@follow = 0; '
        self.assertTrue(refused.startswith(prefix))
        # The first refusal uses if. Only the listing cap belongs to the lookup branch.
        by_code = statements(r'else if \(\.@result == (-\d+)\) mes "([^"]+)";',
                             'else ' + refused.removeprefix(prefix))
        self.assertEqual(len(by_code), 6)
        messages = dict(by_code)
        success, other = receipt.split(' } ', 1)
        self.assertTrue(success.startswith('if (.@result == 1) { if (!.@row) mes "已核实发布，请到我的挂单核对。";'))
        for phrase in ('已核实出价，尚未成交', '已核实交货，成交净款转入我的待领', '已核实整批买入，物品转入我的待领'):
            self.assertIn(phrase, success)
        cap = re.fullmatch(r'else if \(\.@result == -11\) mes "([^"]+)"; else mes "([^"]+)"; (.+)', other)
        self.assertIsNotNone(cap, other)
        messages['-11'], unknown, routes = cap.groups()
        for status, phrase in [(-2, '暂未开放'), (-3, '页面过期'), (-8, '正忙'), (-9, '金币不足'),
                               (-10, '背包或材料不符'), (-11, '挂单上限'), (-12, '净收入为零')]:
            self.assertIn(str(status), messages)
            self.assertIn(phrase, messages[str(status)])
        # -1 and any unknown code are unverified, not success or permission to resubmit.
        self.assertNotIn('-1', messages)
        self.assertTrue(unknown.startswith('交易结果未核实。'))
        self.assertIn('不要重复提交', unknown)
        self.assertIn('不能代替交易回执', unknown)
        self.assertNotIn('撤单', result)
        self.assertNotIn('cz_market_', result)
        self.assertEqual(re.findall(r'goto (\w+);', result), ['L_Desk', 'L_First'])
        self.assertEqual(routes, 'if (!.@row || .@result == -11) .@follow = 1; '
                         'else if (.@k == 3) .@follow = 2; else .@follow = 3; }')
        self.assertEqual(follow, '.@menu$ = "返回柜台:离开"; if (.@follow) .@menu$ += ":查" + .@scope$[.@follow]; '
                         '.@alsoClaims = .@follow == 2 || (.@follow == 1 && .@result != 1 && .@result != -11); '
                         'if (.@alsoClaims) .@menu$ += ":查我的待领"; .@after = select(.@menu$); clear; '
                         'if (.@after == 1) goto L_Desk; if (.@after == 3 && .@follow) .@mode = .@follow; '
                         'else if (.@after == 4 && .@alsoClaims) .@mode = 3; else close; '
                         '.@listonly = 0; .@filter = 0; goto L_First;')

    def test_row_identity_and_two_explicit_choices(self):
        detail = section('Detail', 'Confirm')
        self.assertTrue(detail.startswith('.@i = .@pick - 1; .@k = .@mk_kind[.@i]; '
                                          'mes "[订单] " + .@mk_order$[.@i]; mes .@what$[.@i];'))
        self.assertEqual(re.findall(r'\.@i\s*(?:[+\-*/]?=(?!=)|\+\+|--)', NPC.split('L_Detail: ', 1)[1]), ['.@i ='])
        self.assertIn('已有出价不能撤单', detail)
        guard, first = re.search(r'if \(([^()]+)\) \{ if \(select\("返回本页:申请撤回这笔挂单"\) == (\d+)\) '
                                 r'goto L_Confirm; \} else if \(select\("返回本页:离开"\) != 1\) close; '
                                 r'clear; goto L_List;$', detail).groups()
        self.assertEqual(NPC.count('goto L_Confirm;'), 1)
        confirm = section('Confirm', 'Result')
        self.assertIn('mes "[撤单确认] " + .@mk_order$[.@i];', confirm)
        self.assertIn('mes .@kind$[.@k] + " · " + .@what$[.@i];', confirm)
        self.assertIn('只退未成交余款 " + callfunc("F_InsertComma", .@mk_qty[.@i] * .@mk_price[.@i])', confirm)
        self.assertIn('确认后不可恢复。只转入待领，不入包、不到账。', confirm)
        second = re.search(r'if \(select\("先不撤，返回本页:确认撤单并转入待领"\) != (\d+)\) \{ clear; goto L_List; \} '
                           r'clear; \.@result = cz_market_page\(4, \.@filter, \.@i \+ 1\);$', confirm)[1]
        for mode, own, bid, lead, request, accept in product(range(4), (0, 1), (0, 500), (0, 1), (1, 2), (1, 2)):
            with self.subTest(state=(mode, own, bid, lead), choices=(request, accept)):
                values = {'.@mode == 1': mode == 1, '.@mk_own[.@i]': own,
                          '.@mk_bid[.@i]': bid, '.@mk_lead[.@i]': lead}
                offered = all(bool(values[term.lstrip('!')]) != term.startswith('!') for term in guard.split(' && '))
                self.assertEqual(offered, (mode, own, bid, lead) == (1, 1, 0, 0))
                self.assertEqual(offered and request == int(first) and accept == int(second),
                                 (mode, own, bid, lead, request, accept) == (1, 1, 0, 0, 2, 2))

    def test_payout_choices_and_balance(self):
        detail, pay = section('Detail', 'Confirm'), section('Payout', 'Material')
        self.assertIn('if (.@mode == 3) { mes "待领 · " + .@reason$[.@k]; '
                      'if (!.@mk_item[.@i] && (.@k == 2 || .@k == 3)) {', detail)
        self.assertIn('if (.@mk_qty[.@i] > .@mk_limit - .@mk_wallet)', detail)
        self.assertIn('.@mk_qty[.@i] - (.@mk_limit - .@mk_wallet)', detail)
        self.assertIn('} else { mes "领取后：" + callfunc("F_InsertComma", .@mk_wallet + .@mk_qty[.@i])', detail)
        self.assertIn('if (select("返回本页:申请领取这笔金币") == 2) goto L_Payout; clear; goto L_List;', detail)
        self.assertIn('这笔是物品，目前只供查看', detail)
        self.assertEqual(NPC.count('goto L_Payout;'), 1)
        self.assertEqual(NPC.count('cz_market_payout('), 1)
        self.assertIn('mes "[金币提领确认] " + .@mk_order$[.@i]; mes .@reason$[.@k] + " · " + .@what$[.@i];', pay)
        self.assertIn('if (select("先不领，返回本页:确认整笔领入钱包") != 2) { clear; goto L_List; } '
                      'clear; .@paid = cz_market_payout(.@i + 1, .@mk_qty[.@i], .@k);', pay)
        self.assertIn('if (.@paid == 1) mes .@reason$[.@k] + "已到账："', pay)
        self.assertIn('else if (.@paid == -9) mes "钱包空间不足，未领取。', pay)
        self.assertIn('不要重复提交', pay)
        self.assertTrue(pay.endswith('.@after = select("重查我的待领:返回柜台:离开"); clear; '
                                     'if (.@after == 1) goto L_First; if (.@after == 2) goto L_Desk; close;'))
        self.assertNotIn('cz_market_page(', pay)
        self.assertNotIn('goto L_Payout', pay)

    def test_material_claim_is_distinct_and_confirmed(self):
        detail, take = section('Detail', 'Confirm'), section('Material', 'Compare')
        self.assertIn('else if (.@mk_plain[.@i] && .@mk_item[.@i] && (.@k == 1 || .@k == 4))', detail)
        self.assertIn('if (!checkweight(.@mk_item[.@i], .@mk_qty[.@i]))', detail)
        self.assertIn('if (select("返回本页:申请领取这批材料") == 2) goto L_Material;', detail)
        self.assertEqual(NPC.count('goto L_Material;'), 1)
        self.assertEqual(NPC.count('cz_market_material('), 1)
        self.assertIn('if (select("先不领，返回本页:确认整批领入背包") != 2) { clear; goto L_List; } clear; '
                      '.@taken = cz_market_material(.@i + 1, .@mk_qty[.@i], .@k, .@mk_item[.@i]);', take)
        self.assertIn('if (.@taken == 1) mes "已放入背包："', take)
        self.assertNotIn('cz_market_payout', take)
        self.assertNotIn('goto L_Material', take)
        self.assertIn('BUILDIN_DEF(cz_market_material,"iiii")', read('src/custom/script_def.inc'))
        self.assertIn('setd_sub_num(&st,nullptr,".@mk_plain",i,r.plain,nullptr);', MAP)
        names = set(map(int, re.findall(r'case ([0-9]+):', read('src/common/cz_market_material.hpp'))))
        self.assertEqual(names, {756,757,984,985,909,914,935,998,999,1002,1003,1010,1011})
        checkpoint = code(read('src/map/cz_checkpoint.inc'))
        self.assertIn('if (state.payout->housing() || !material_apply(*sd,i,response,snapshot)) hold(*sd); else payout_finish(*sd,1);', checkpoint)
        self.assertIn('state.payout->housing() ? !home_matches(*sd,pending) : !payout_matches(*sd,pending)', checkpoint)
        self.assertIn('if (state.payout->housing()) home_after_save(*sd); else payout_after_save(*sd);', checkpoint)
        self.assertIn('if (m.flags == home_flag) { home_received_change(*sd,ack); return true; } '
                      'if (m.flags == market_flag) { payout_received(*sd,ack); return true; }', checkpoint)
        self.assertIn('state.payout->cancelled = true; state.payout->timed_out = false;', checkpoint)
        self.assertIn('if (pending.attempts + 1 >= checkpoint_attempt_limit) pending.attempts = 0;', checkpoint)

    def test_payout_server_binding_and_recovery(self):
        p = code(read('src/map/cz_market_payout.inc'))
        checkpoint = code(read('src/map/cz_checkpoint.inc'))
        self.assertEqual(code(read('src/custom/script_def.inc')).count('BUILDIN_DEF(cz_market_payout,"iii")'), 1)
        self.assertIn('cz_map::payout_call(*st, script_getnum64(st,2), script_getnum64(st,3), script_getnum64(st,4))',
                      code(read('src/custom/script.inc')))
        for check in ('d.shown_wallet != sd->status.zeny', 'd.sent.key.expected != s.session.revision',
                      'DIFF_TICK(gettick(),d.started) >= 30000', '!desk_bound(*sd,d)',
                      '!cz_desk::payout_row(d.page,d.sent,row,shown,reason,p.intent)',
                      'if (int64(sd->status.zeny) + p.intent.balance > MAX_ZENY) return -9;',
                      'if (!save(*sd,CSAVE_INVENTORY|CSAVE_CART) || !s.pending)',
                      'sd.m != p.map || sd.x != p.x || sd.y != p.y', 's.session.revision != p.key.expected+1',
                      'p.cancelled || !payout_attached(sd,p) || !payout_scene(sd,*sd.st)',
                      'DIFF_TICK(gettick(),s.desk->started) >= 30000', 'm.flags = market_flag;',
                      'ack.result == Result::absent && pending.checking', 'if (ack.result != Result::committed)',
                      'if (!payout_receipt(pending.manifest,p.intent,p.wallet,ack))',
                      'if (s.departing) s.departing->zeny = ack.wallet;'):
            self.assertIn(check, p)
        self.assertEqual(p.count('transmit(*s.pending,false)'), 1)
        self.assertLess(p.index('p.sent = true;'), p.index('transmit(*s.pending,false)'))
        self.assertLess(p.index('!payout_receipt('), p.index('sd.status.zeny = ack.wallet;'))
        self.assertLess(checkpoint.index('ack.checksum != pending.crc'), checkpoint.index('payout_received(*sd,ack)'))
        self.assertLess(checkpoint.index('payout_received(*sd,ack)'), checkpoint.index('if (ack.result == Result::absent && pending.checking)'))
        self.assertIn('if (!state.payout->sent) state.payout->cancelled = true;', checkpoint)
        self.assertIn('else transmit(p,true);', checkpoint)
        self.assertNotIn('pc_getzeny(', p)

    def test_display_to_native_row(self):
        detail_offset = int(re.search(r'\.@i = \.@pick - (\d+);', section('Detail', 'Confirm'))[1])
        cancel_offset = int(re.search(r'cz_market_page\(4, \.@filter, \.@i \+ (\d+)\)', NPC)[1])
        native_offset = int(re.search(r'const auto& row = old.rows\[action-(\d+)\];', MAP)[1])
        for n in range(1, SIZE + 1):
            # Nonconsecutive order IDs cannot double as display indices or fit in signed int64.
            orders = [str(2**63 + 17 * j) for j in range(n)]
            for pick, order in enumerate(orders, 1):
                with self.subTest(rows=n, pick=pick):
                    index = pick - detail_offset
                    action = index + cancel_offset
                    self.assertEqual(orders[index], order)
                    self.assertEqual(action, pick)
                    self.assertEqual(orders[action - native_offset], order)

    def test_server_page_authority(self):
        for check in ('mode == 4 && (!action || action > cz_desk::page_size)',
                      'old.query.mode != M::mine || old.query.filter != filter',
                      'action > old.count || DIFF_TICK(now,d.started) >= 30000',
                      'const auto& row = old.rows[action-1]; if (!row.mine || row.high || row.leading) return stale; '
                      'q.order = row.order; q.version = row.version;',
                      'mode == 5 && (filter || action)', 'if (d.waiting) return desk_wait;',
                      'if (!d.unclear_order) return 0; q.order = d.unclear_order; q.version = d.unclear_version;',
                      'if (d.unclear_order) return static_cast<int32>(S::uncertain);',
                      'd.page.status = release ? S::uncertain : S::unavailable;'):
            self.assertIn(check, MAP)
        self.assertLess(MAP.index('d.unclear_order = q.order;'), MAP.index('WFIFOSET(inter_fd,len)'))

    def test_result_messages_never_resubmit(self):
        status = WIRE.split('Status : int8 { ', 1)[1].split(' };', 1)[0]
        codes = {name: int(value) for name, value in re.findall(r'(\w+) = (-?\d+)', status)}
        messages = {'released': '已经核实撤单', 'not_released': '上次撤单未生效',
                    'uncertain': '不要重复提交，请稍后选核对上次撤单结果', 'bid': '已有出价，不能撤单',
                    'stale': '页面或订单已变化', 'disabled': '这项查询暂未开放', 'busy': '稍等片刻再查'}
        self.assertEqual(codes, {'ok': 0, 'unavailable': -1, 'disabled': -2, 'stale': -3, 'bid': -4,
                                 'uncertain': -5, 'released': -6, 'not_released': -7, 'busy': -8})
        result = NPC.split('L_Result: mes "[托管柜台]"; ', 1)[1]
        branches, fallback = result.split('else if (.@result == 0 && .@mode == 4) ')
        by_code = statements(r'else if \(\.@result == (-\d+)\) mes "([^"]+)";', 'else ' + branches.strip())
        self.assertEqual(len(by_code), len(messages))
        actual = {int(k): msg for k, msg in by_code}
        for key, phrase in messages.items():
            self.assertIn(phrase, actual[codes[key]])
        # Unavailable and unrecognized results are not proof of a cancellation. No automatic retry.
        self.assertEqual(fallback, 'mes "本次连接没有待核对的撤单。重登后请查我的挂单和我的待领。"; '
                         'else mes "暂时无法核实，请稍后再查。不要以订单消失判断是否撤回。"; '
                         '.@follow = (.@result == -6 ? 3 : 0); goto L_Follow; }')


if __name__ == '__main__':
    unittest.main()
