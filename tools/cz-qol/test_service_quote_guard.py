#!/usr/bin/env python3
"""Offline quote-guard contracts for the one-stop service NPC; no script VM or live data."""
from dataclasses import dataclass, replace
from pathlib import Path
import re
import unittest


ROOT = Path(__file__).resolve().parents[2]
SOURCE = (ROOT / 'npc/custom/cz/cz_services.txt').read_text(encoding='utf-8')
RAW = SOURCE.split('一站式服务员::cz_service\t', 1)[1].split('\n}\n', 1)[0]
NPC = re.sub(r'//.*', '', SOURCE.split('一站式服务员::cz_service\t', 1)[1].split('\n}', 1)[0])
MAIN, REST = NPC.split('L_Checklist:')
BEFORE_QUOTE, L_QUOTE = MAIN.split('L_Quote:')
QUOTE = BEFORE_QUOTE.split('case 4:')[1].split('case 5:')[0]
SUMMARY, REST = REST.split('L_Details:')
DETAILS, REST = REST.split('L_Page:')
PAGE, COUNT = REST.split('L_Count:')
ENGINE = (ROOT / 'src/map/script.cpp').read_text(encoding='utf-8')
DOCS = (ROOT / 'doc/script_commands.txt').read_text(encoding='utf-8')
PRICES = tuple(map(int, re.search(r'setarray \.@price\[0\], (\d+), (\d+);', MAIN).groups()))
CMDS, JUMPS = map(int, re.search(r'(\d+), (\d+), //warn_func_mismatch_paramnum/check_cmdcount/check_gotocount', ENGINE).groups())
CARD0_PET = 0x0100  # src/map/itemdb.hpp


def builtin(name):
    return ENGINE.split(f'BUILDIN_FUNC({name})', 1)[1].split('\n}', 1)[0]


def row_args(block):
    stmt = block.split('sprintf(', 1)[1].split(');', 1)[0]
    fmt = re.search(r'"([^"]+)"', stmt)[1]
    return fmt, re.findall(r'@inventorylist_\w+\$?\[\.@i\]', stmt)


@dataclass(frozen=True)
class Stack:
    slot: int
    id: int = 2102
    amount: int = 1
    uid: str = '102'
    identify: int = 1
    attribute: int = 0
    cards: tuple = (0, 0, 0, 0)


def encoded(item, repair):
    fields = [item.id, item.amount, item.uid]
    fields.append(item.identify if repair else item.attribute)
    fields.extend(item.cards)
    return ':'.join(map(str, fields))


def quote_rows(bag, repair):
    """Mirror getinventorylist row order/filters and L_Quote's reverse-slot signature."""
    rows = []
    for item in sorted(bag, key=lambda row: row.slot):
        if not (item.id > 0 and item.amount > 0):
            continue
        if repair:
            hit = item.attribute == 1 and item.cards[0] != CARD0_PET
        else:
            hit = item.identify != 1
        if hit:
            rows.append(encoded(item, repair))
    return list(reversed(rows))


def signature(bag, repair):
    return ';'.join(quote_rows(bag, repair))


class ServiceQuoteGuard(unittest.TestCase):
    def test_quote_signature_fields_filters_and_fail_closed(self):
        self.assertEqual(PRICES, (40, 5000))
        self.assertIn('.@repair = getarg(0);', L_QUOTE)
        for token in ('deletearray @inventorylist_uniqueid$[0];', 'deletearray @inventorylist_id[0];',
                      'deletearray .@rows$[0];', 'getinventorylist;',
                      'if (.@i < 0 || .@i > MAX_INVENTORY || getarraysize(@inventorylist_uniqueid$) != .@i ||',
                      'inarray(@inventorylist_uniqueid$, "") >= 0 || getarraysize(@inventorylist_id) != .@i) return -1;',
                      'if (.@i && max(@inventorylist_id) > INT_MAX) return -1;',
                      '.@n = getarraysize(.@rows$);', 'if (.@n != callsub(L_Count, .@repair, .@n)) return -1;',
                      'if (.@n) set getarg(1), implode(.@rows$, ";");', 'return .@n;'):
            self.assertIn(token, L_QUOTE)
        for token in ('deletearray @inventorylist_uniqueid$[0];', 'deletearray @inventorylist_id[0];',
                      'deletearray .@rows$[0];'):
            self.assertLess(L_QUOTE.index(token), L_QUOTE.index('getinventorylist;'))
        self.assertEqual(L_QUOTE.count('getinventorylist;'), 1)
        self.assertEqual(L_QUOTE.count('callsub(L_Count'), 1)
        self.assertEqual(L_QUOTE.count('while (.@i--)'), 2)

        repair_block, identify_block = L_QUOTE.split('} else {', 1)
        self.assertIn('if (.@repair) {', repair_block)
        self.assertIn('if (@inventorylist_attribute[.@i] == 1 && @inventorylist_card1[.@i] != CARD0_PET)',
                      repair_block)
        self.assertIn('if (@inventorylist_identify[.@i] != 1)', identify_block)
        self.assertEqual(repair_block.count('.@rows$[getarraysize(.@rows$)] = sprintf('), 1)
        self.assertEqual(identify_block.count('.@rows$[getarraysize(.@rows$)] = sprintf('), 1)

        rfmt, rargs = row_args(repair_block)
        ifmt, iargs = row_args(identify_block)
        self.assertEqual(re.findall(r'%[ds]', rfmt), ['%d', '%d', '%s', '%d', '%d', '%d', '%d', '%d'])
        self.assertEqual(re.findall(r'%[ds]', ifmt), ['%d', '%d', '%s', '%d', '%d', '%d', '%d', '%d'])
        self.assertEqual(rargs, ['@inventorylist_id[.@i]', '@inventorylist_amount[.@i]',
                                 '@inventorylist_uniqueid$[.@i]', '@inventorylist_identify[.@i]',
                                 '@inventorylist_card1[.@i]', '@inventorylist_card2[.@i]',
                                 '@inventorylist_card3[.@i]', '@inventorylist_card4[.@i]'])
        self.assertEqual(iargs, ['@inventorylist_id[.@i]', '@inventorylist_amount[.@i]',
                                 '@inventorylist_uniqueid$[.@i]', '@inventorylist_attribute[.@i]',
                                 '@inventorylist_card1[.@i]', '@inventorylist_card2[.@i]',
                                 '@inventorylist_card3[.@i]', '@inventorylist_card4[.@i]'])
        # L_Quote only inspects the snapshot; it cannot charge, name items, or write playable state.
        for token in ('getitemname', 'mes ', 'Zeny', 'repairall', 'identifyall', 'getbrokenid',
                      'setd ', 'getd ', 'delitem', 'getitem ', 'freeloop', 'sleep', 'next', 'select', 'input',
                      'query_sql', 'attachrid'):
            self.assertNotIn(token, L_QUOTE)
        self.assertNotRegex(L_QUOTE, r'\b(?:mes|setd|delitem|getitem|repairall|identifyall|freeloop|sleep2?)\b')

    def test_same_count_swaps_rename_damage_and_stack_changes_blocked(self):
        egg = Stack(13, 9001, 1, '103', 1, 1, (CARD0_PET, 7, 0, 1))
        base = [
            Stack(0, 501, 99, '0', 1, 0),
            Stack(5, 1101, 1, '100', 1, 1, (0x00FF, 42, 1, 2)),
            Stack(9, 2101, 1, '101', 0, 0, (0, 0, 0, 0)),
            Stack(12, 2102, 1, '102', 0, 1),
            egg,
            Stack(20, 501, 5, '0', 1, 1),
            Stack(30, 501, 3, '0', 0, 0),
            Stack(599, 2103, 1, '18446744073709551615', 1, 0, (4001, 4002, 4003, 4004)),
        ]
        self.assertEqual([row.slot for row in sorted(base, key=lambda item: item.slot)
                          if row.attribute == 1 and row.cards[0] != CARD0_PET], [5, 12, 20])
        self.assertEqual(len(quote_rows(base, False)), 3)  # slots 9, 12, 30
        repair_sig, identify_sig = signature(base, True), signature(base, False)
        self.assertEqual(len(quote_rows(base, True)), 3)
        self.assertEqual(len(quote_rows(base, False)), 3)

        def changed(index, item):
            bag = list(base)
            bag[index] = item
            return bag

        for i, item in enumerate(base):
            if item.attribute == 1 and item.cards[0] != CARD0_PET:
                self.assertIn(encoded(item, True), repair_sig)
        # Same-count replacement, UID, identify, amount, and every card/name slot.
        for new in (replace(base[1], id=1102), replace(base[1], uid='999'),
                    replace(base[1], identify=0), replace(base[1], amount=2)):
            self.assertNotEqual(signature(changed(1, new), True), repair_sig)
        for pos in range(4):
            cards = list(base[1].cards)
            cards[pos] += 11
            self.assertNotEqual(signature(changed(1, replace(base[1], cards=tuple(cards))), True), repair_sig)
            icards = list(base[2].cards)
            icards[pos] += 11
            self.assertNotEqual(signature(changed(2, replace(base[2], cards=tuple(icards))), False), identify_sig)

        # Repair: damage is exact attribute == 1; changing it drops the target row.
        for attr in (0, 2):
            self.assertNotEqual(signature(changed(1, replace(base[1], attribute=attr)), True), repair_sig)
        # Identify: damage state is part of the row, and identify status changes membership.
        self.assertNotEqual(signature(changed(2, replace(base[2], attribute=1)), False), identify_sig)
        self.assertNotEqual(signature(changed(2, replace(base[2], identify=1)), False), identify_sig)
        self.assertNotEqual(signature(changed(7, replace(base[7], identify=0)), False), identify_sig)
        # Stack amount changes on stackable targets.
        self.assertNotEqual(signature(changed(5, replace(base[5], amount=6)), True), repair_sig)
        self.assertNotEqual(signature(changed(6, replace(base[6], amount=4)), False), identify_sig)
        # Renaming a hatched egg (card[3] name flag) must not make it a repair target.
        egg_named = replace(egg, cards=(CARD0_PET, 7, 0, 0), uid='103')
        self.assertEqual(signature(changed(4, egg_named), True), repair_sig)
        self.assertNotIn(encoded(egg, True), repair_sig)

        # Same-count swap of two distinct target rows changes order/identity even without slot index.
        swapped = list(base)
        swapped[1], swapped[3] = replace(base[3], slot=1), replace(base[1], slot=3)
        self.assertNotEqual(signature(swapped, True), repair_sig)
        self.assertNotEqual(signature(swapped, False), identify_sig)

    def test_unidentified_details_never_name_or_expose_uid(self):
        self.assertNotIn('getitemname', L_QUOTE)
        self.assertNotIn('uniqueid', PAGE)
        self.assertNotIn('uniqueid', DETAILS)
        self.assertNotIn('uniqueid', SUMMARY)
        self.assertIn('.@name$ = "未鉴定物品";', PAGE)
        self.assertIn('if (.@repair && .@known[.@r] == 1)', PAGE)
        self.assertIn('.@name$ = getitemname(.@item[.@r]);', PAGE)
        self.assertEqual(PAGE.count('getitemname'), 1)
        self.assertNotRegex(QUOTE, r'mes [^;]*(?:\.@quote\$|\.@current\$|\.@rows\$|uniqueid|getitemname)')
        self.assertNotRegex(PAGE, r'mes [^;]*uniqueid')
        # Detail name model: unknown items never reach getitemname; rows never append a UID.
        def detail_line(item, repair, page_slot):
            name = 'unidentified' if not (repair and item.identify == 1) else f'item-{item.id}'
            return f'背包槽 {page_slot + 1}：{name}'

        unknown = Stack(12, 2102, 1, 'secret-uid', 0, 1)
        self.assertEqual(detail_line(unknown, True, 12), '背包槽 13：unidentified')
        self.assertEqual(detail_line(unknown, False, 12), '背包槽 13：unidentified')
        self.assertNotIn(unknown.uid, detail_line(unknown, True, 12))

    def test_quote_display_cancel_priority_and_confirm_recheck(self):
        for token in ('"待" + .@action$ + "：" + .@count + " 件"',
                      '"单价：" + callfunc("F_InsertComma", .@unit) + " Zeny / 件"',
                      '"合计：^0000FF" + callfunc("F_InsertComma", .@cost) + " Zeny^000000"',
                      '.@wallet = Zeny;', '"持有：" + callfunc("F_InsertComma", .@wallet) + " Zeny"',
                      'if (.@wallet < .@cost)', '"还差：" + callfunc("F_InsertComma", .@cost - .@wallet) + " Zeny"',
                      '"办理后剩余：" + callfunc("F_InsertComma", .@wallet - .@cost) + " Zeny"',
                      '.@cost = .@count * .@unit;', '.@unit = .@price[.@repair];'):
            self.assertIn(token, QUOTE)
        for token in ('if (select("取消（不扣费）:确认全部" + .@action$) != 2)',
                      'if (getcharid(0) != .@cid || getcharid(3) != .@aid || .@service != .@quoted || .@quoted != 3 + .@repair)',
                      '.@now = callsub(L_Quote, .@repair, .@current$);',
                      'if (.@now != .@count || .@current$ != .@quote$)',
                      'if (Zeny < .@cost)', 'Zeny -= .@cost;', 'if (.@repair)', 'repairall;', 'else', 'identifyall;'):
            self.assertIn(token, QUOTE)
        order = ['if (select("取消（不扣费）:确认全部" + .@action$) != 2)',
                 'if (getcharid(0) != .@cid', 'if (.@now != .@count || .@current$ != .@quote$)',
                 'if (Zeny < .@cost)', 'Zeny -= .@cost;', 'if (.@repair)', 'repairall;', 'else', 'identifyall;']
        pos = 0
        for token in order:
            pos = QUOTE.index(token, pos) + len(token)
        before_debit = QUOTE.split('Zeny -= .@cost;', 1)[0]
        for message in ('暂时无法核对背包，请重新查看报价。没有扣费。', '角色或服务有变，请重新查看报价。没有扣费。',
                        '名单或件数有变，请重新查看报价。没有扣费。', 'Zeny 不足，没有扣费。'):
            pos = before_debit.index(message)
            self.assertIn('close;', before_debit[pos:pos + 120])
        self.assertEqual(NPC.count('Zeny -='), 1)
        self.assertEqual(NPC.count('repairall;'), 1)
        self.assertEqual(NPC.count('identifyall;'), 1)

        def confirm(original, current, repair, choose=2, actor=(1, 2), quoted=(1, 2), service=None, wallet=100000):
            service = (4 if repair else 3) if service is None else service
            unit = PRICES[repair]
            n = len(quote_rows(original, repair))
            sig = signature(original, repair)
            if n <= 0:
                return ('empty', wallet)
            cost = n * unit
            if choose != 2:  # cancel is option 1 and beats every other guard
                return ('cancel', wallet)
            if actor != quoted or service != (4 if repair else 3):
                return ('actor', wallet)
            now, cur = len(quote_rows(current, repair)), signature(current, repair)
            if now != n or cur != sig:
                return ('list', wallet)
            if wallet < cost:
                return ('poor', wallet)
            return ('charged', wallet - cost, n, cost)

        base = [Stack(1, 1101, 1, '1', 1, 1), Stack(2, 2101, 1, '2', 0, 1)]
        changed_bag = [base[0], replace(base[1], cards=(4001, 0, 0, 0))]
        self.assertEqual(confirm(base, changed_bag, True, choose=1), ('cancel', 100000))
        self.assertEqual(confirm(base, changed_bag, True, choose=0), ('cancel', 100000))
        for repair in (False, True):
            count = len(quote_rows(base, repair))
            cost = count * PRICES[repair]
            self.assertEqual(confirm(base, changed_bag, repair), ('list', 100000))
            self.assertEqual(confirm(base, list(base), repair, actor=(2, 2)), ('actor', 100000))
            self.assertEqual(confirm(base, list(base), repair, service=3 if repair else 4), ('actor', 100000))
            self.assertEqual(confirm(base, list(base), repair, wallet=cost - 1),
                             ('poor', cost - 1))
            status = confirm(base, list(base), repair, wallet=20000)
            self.assertEqual(status[0], 'charged')
            self.assertEqual(status[1:], (20000 - cost, count, cost))

        # Display math and full-bag boundaries at 40/5000 per piece.
        for n, unit, wallet in [(1, 40, 0), (1, 40, 39), (600, 40, 24000), (600, 5000, 0),
                                (600, 5000, 2000000000), (0, 40, 0)]:
            cost = n * unit
            remaining = wallet - cost
            label = '还差' if remaining < 0 else '办理后剩余'
            text = f'{label}：{abs(remaining):,} Zeny'
            for enc in ('utf-8', 'gbk'):
                self.assertLess(len(text.encode(enc)), 255)
            if n == 600 and unit == 5000 and wallet == 0:
                self.assertEqual(text, '还差：3,000,000 Zeny')
            if n == 600 and unit == 5000 and wallet == 2000000000:
                self.assertEqual(text, '办理后剩余：1,997,000,000 Zeny')
        for text in ('取消（不扣费）:确认全部鉴定', '取消（不扣费）:确认全部修理',
                     '待修理：600 件', '单价：5,000 Zeny / 件', '合计：3,000,000 Zeny',
                     '持有：2,000,000,000 Zeny'):
            for enc in ('utf-8', 'gbk'):
                self.assertLess(len(text.encode(enc)), 255)

    def test_engine_implode_getarg_inventory_and_budget_contracts(self):
        implode = builtin('implode')
        self.assertIn('is_string_variable(name)', implode)
        self.assertIn('len += strlen(temp);', implode)
        self.assertIn('len += glue_len * (size_t)( array_size - 1 );', implode)
        self.assertIn('char* output = (char*)aMalloc( len + 1 );', implode)
        self.assertNotRegex(implode, r'\b255\b|MAX_STRING|truncate|snprintf')
        self.assertIn('*implode(<string_array>{,<glue>})', DOCS)
        getarg = builtin('getarg')
        self.assertIn('push_copy(st->stack, st->stack->defsp - 1 - ri->nargs + idx)', getarg)
        callsub = builtin('callsub')
        self.assertIn("if (name[0] == '.' && name[1] == '@')", callsub)
        self.assertIn('data->ref = &ref[0];', callsub)
        setr = builtin('setr')
        self.assertIn('set_reg_str( st, sd, num, name, script_getstr( st, 3 ), script_getref( st, 2 ) )', setr)
        set_reg_str = ENGINE.split('bool set_reg_str(', 1)[1].split('\n}', 1)[0]
        self.assertIn('i64db_put( n->vars, num, aStrdup( value ) )', set_reg_str)
        self.assertIn('set getarg(1), implode(.@rows$, ";");', L_QUOTE)

        inventory = builtin('getinventorylist')
        self.assertIn('items_inventory[i].nameid > 0 && sd->inventory.u.items_inventory[i].amount > 0', inventory)
        self.assertIn('std::to_string(sd->inventory.u.items_inventory[i].unique_id)', inventory)
        self.assertIn('if (st->rid == sd->id)', inventory)
        self.assertIn('sprintf(card_var, "@inventorylist_card%d",k+1)', inventory)
        self.assertIn('pc_setreg(sd,reference_uid(add_str(card_var), j),sd->inventory.u.items_inventory[i].card[k]);',
                      inventory)
        exports = (ROOT / 'src/map/script_constants.hpp').read_text(encoding='utf-8')
        for key in ('MAX_INVENTORY', 'INT_MAX', 'CARD0_PET'):
            self.assertIn(f'export_constant({key});', exports)
        pc = (ROOT / 'src/map/pc.cpp').read_text(encoding='utf-8').split('int32 pc_identifyall(')[1].split('\n}')[0]
        self.assertIn('nameid > 0 && sd->inventory.u.items_inventory[i].identify != 1', pc)
        self.assertIn('unidentified_count++;', pc)
        egg = (ROOT / 'src/map/itemdb.cpp').read_text(encoding='utf-8').split('bool itemdb_ishatched_egg(')[1].split('\n}')[0]
        self.assertIn('item->card[0] == CARD0_PET && item->attribute == 1', egg)
        for command in ('getbrokenid', 'repairall'):
            self.assertIn('attribute == 1 && !itemdb_ishatched_egg(', builtin(command))
        self.assertIn('items_inventory[i].nameid &&', builtin('repairall'))
        self.assertEqual(' '.join(COUNT.split()),
                         'if (!getarg(0)) return identifyall(0); .@n = getarg(1, -1); '
                         'if (.@n >= 0) { if ((.@n && !getbrokenid(.@n)) || getbrokenid(.@n + 1)) return -1; '
                         'return .@n; } .@n = 0; while (getbrokenid(.@n + 1)) .@n++; return .@n;')

        # Opcode accounting for the two 600-slot loops (defaults 65535 cmds / 2048 jumps).
        # Reference/int/op/C_EOL = 1, array read = getelem(1)+ARG(1)+name(1)+idx(1)+FUNC(1) = 5,
        # jump_zero wrapper = 4, goto = 4, inline if close = EOL(1)+goto(4)+next EOL(1) = 6.
        postdec_loop = 8 + 4 + 1  # while (.@i--): setr 8 + jump_zero 4 + EOL 1 = 13
        array_read = 5
        blocks = (L_QUOTE.split('} else {', 1)[0],
                  L_QUOTE.split('} else {', 1)[1].split('\n\t}\n', 1)[0])
        conditions = (array_read + 2 + 1 + array_read + 2, array_read + 2)
        for block, condition_ops, expected in zip(blocks, conditions, (99, 91)):
            fmt, args = row_args(block)
            self.assertEqual(len(re.findall(r'%[ds]', fmt)), len(args))
            sprintf_ops = 1 + 1 + 1 + array_read * len(args) + 1
            getsize_ops = 1 + 1 + 1 + 1  # getarraysize(.@rows$)
            access_ops = 1 + 1 + 1 + getsize_ops + 1
            append_ops = 1 + 1 + access_ops + sprintf_ops + 1
            row_body = append_ops + 1 + 4 + 1  # stmt, close-if EOL, goto FIN, main EOL
            loop_tail = 1 + 4  # close-while EOL + goto while
            per_row = postdec_loop + (condition_ops + 4 + 1) + row_body + loop_tail
            self.assertLess(600 * per_row + 2048, CMDS)
            self.assertLess(600 * 2 + 128, JUMPS)
            self.assertEqual(per_row, expected)

    def test_gbk_roundtrip_and_byte_limits(self):
        self.assertEqual(RAW.encode('gbk').decode('gbk'), RAW)
        self.assertEqual(NPC.encode('gbk').decode('gbk'), NPC)
        menu = re.search(r'\.@service = select\("([^"]+)"\);', MAIN)[1]
        self.assertEqual(menu, '治疗（免费）:祝福和加速（免费）:鉴定全部物品（每件 40 Zeny）:'
                               '修理全部装备（每件 5,000 Zeny）:打开仓库:在这里记录重生点:解除异常状态:'
                               '打开银行:传送和上次地点(指路):不用了:出发前清点')
        for text in (menu, '取消（不扣费）:确认全部鉴定', '取消（不扣费）:确认全部修理',
                     '返回服务菜单:离开', '返回清单:上一页:下一页:跳到指定页',
                     '暂时无法核对背包，请重新查看报价。没有扣费。',
                     '角色或服务有变，请重新查看报价。没有扣费。',
                     '名单或件数有变，请重新查看报价。没有扣费。'):
            for enc in ('utf-8', 'gbk'):
                self.assertLess(len(text.encode(enc)), 255)


if __name__ == '__main__':
    unittest.main()
