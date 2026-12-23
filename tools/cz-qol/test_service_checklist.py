#!/usr/bin/env python3
"""Offline service NPC contracts and synthetic inventory boundaries; not a script VM."""
from pathlib import Path
import re
import unittest


ROOT = Path(__file__).resolve().parents[2]
SOURCE = (ROOT / 'npc/custom/cz/cz_services.txt').read_text(encoding='utf-8')
NPC = re.sub(r'//.*', '', SOURCE.split('一站式服务员::cz_service\t', 1)[1].split('\n}', 1)[0])
MAIN, REST = NPC.split('L_Checklist:')
SUMMARY, REST = REST.split('L_Details:')
DETAILS, REST = REST.split('L_Page:')
PAGE, COUNT = REST.split('L_Count:')
QUOTE = MAIN.split('case 4:')[1].split('case 5:')[0]
PRICES = tuple(map(int, re.search(r'setarray \.@price\[0\], (\d+), (\d+);', MAIN).groups()))
SIZE = int(re.search(r'\.@size = (\d+);', DETAILS)[1])
ENGINE = (ROOT / 'src/map/script.cpp').read_text(encoding='utf-8')


def builtin(name):
    return ENGINE.split(f'BUILDIN_FUNC({name})', 1)[1].split('\n}', 1)[0]


class ServiceChecklist(unittest.TestCase):
    def test_indices_and_menu_bytes(self):
        self.assertIn('prontera,162,189,4\tscript\t一站式服务员::cz_service', SOURCE)
        menu = re.search(r'\.@service = select\("([^"]+)"\);', MAIN)[1]
        self.assertEqual(menu, '治疗（免费）:祝福和加速（免费）:鉴定全部物品（每件 40 Zeny）:'
                         '修理全部装备（每件 5,000 Zeny）:打开仓库:在这里记录重生点:解除异常状态:'
                         '打开银行:传送和上次地点(指路):不用了:出发前清点')
        self.assertEqual(list(map(int, re.findall(r'case (\d+):', MAIN))), list(range(1, 12)))
        self.assertRegex(MAIN, r'case 10:\s*close;\s*case 11:\s*goto L_Checklist;')
        self.assertIn('menu_countoptions(text, sd->npc_menu, &menu)', builtin('select'))
        self.assertIn('++(*total);', ENGINE.split('static int32 menu_countoptions(')[1].split('\n}')[0])
        for token in ('"返回服务菜单:离开"', '(.@unid ? "鉴定（重新报价）" : "")',
                      '(.@broken ? "修理（重新报价）" : "")', '(.@unid ? "待鉴定明细" : "")',
                      'if (.@broken) .@menu$ += ":待修理明细";', 'if (.@pick == 1) goto L_Menu;',
                      'if (.@pick == 2) close;', 'if (.@pick != 5 && .@pick != 6) close;',
                      'callsub L_Details, .@pick == 6, .@pick == 6 ? .@broken : .@unid;'):
            self.assertIn(token, SUMMARY)
        self.assertEqual(NPC.encode('gbk').decode('gbk'), NPC)
        for text in (menu, '返回服务菜单:离开:鉴定（重新报价）:修理（重新报价）:待鉴定明细:待修理明细',
                     '返回清单:上一页:下一页:跳到指定页', '取消（不扣费）:确认全部鉴定'):
            for enc in ('utf-8', 'gbk'):
                self.assertLess(len(text.encode(enc)), 255)

    def test_only_original_single_service_can_charge(self):
        self.assertRegex(SUMMARY, r'if \(\.@pick == 3 \|\| \.@pick == 4\) {\s*\.@service = \.@pick;\s*goto L_Service;')
        self.assertRegex(MAIN, r'L_Service:\s*switch \(\.@service\) {')
        self.assertRegex(MAIN, r'case 3:\s*case 4:\s*\.@repair = \(\.@service == 4\);')
        order = ['.@unit = .@price[.@repair];', '.@count = callsub(L_Quote, .@repair, .@quote$);', 'if (.@count <= 0)',
                 'close;', '.@cost = .@count * .@unit;', '单价：', '合计：', '持有：', 'next;',
                 'if (select("取消（不扣费）:确认全部" + .@action$) != 2)', 'close;',
                 '.@now = callsub(L_Quote, .@repair, .@current$);', 'if (.@now != .@count || .@current$ != .@quote$)',
                 'close;', 'if (Zeny < .@cost)', 'close;',
                 'Zeny -= .@cost;', 'if (.@repair)', 'repairall;', 'else', 'identifyall;', 'close;']
        pos = 0
        for token in order:
            pos = QUOTE.index(token, pos) + len(token)
        self.assertFalse(QUOTE[pos:].strip())
        self.assertNotRegex(QUOTE.split('件数有变')[1], r'\b(next|select|input|sleep2?|goto)\b')
        for token in ('Zeny -=', 'repairall;', 'identifyall;'):
            self.assertEqual(NPC.count(token), 1)
        # The preview can only read self, show dialog, and call the two local helpers.
        preview = SUMMARY + DETAILS + PAGE + COUNT
        self.assertEqual(set(re.findall(r'callfunc\("(\w+)"', preview)), {'F_InsertComma'})
        self.assertNotRegex(preview, r'(?:Zeny|@inventorylist_\w+(?:\[.*?\])?)\s*[-+*/]?=(?!=)')
        code = re.sub(r'"[^"]*"|\.@\w+\$?|@inventorylist_\w+', '', preview)
        self.assertFalse(set(re.findall(r'[a-zA-Z_@#$][\w$]*', code)) - {
            'if', 'else', 'for', 'while', 'goto', 'callsub', 'callfunc', 'return', 'getarg', 'min',
            'L_Service', 'L_Menu', 'L_Details', 'L_Page', 'L_Checklist', 'L_Count', 'mes', 'clear',
            'next', 'select', 'input', 'close', 'Zeny', 'identifyall', 'getbrokenid', 'getinventorylist',
            'CARD0_PET', 'copyarray', 'getitemname'})

    def test_self_counts_match_batch_commands(self):
        pc = (ROOT / 'src/map/pc.cpp').read_text(encoding='utf-8').split('int32 pc_identifyall(')[1].split('\n}')[0]
        egg = (ROOT / 'src/map/itemdb.cpp').read_text(encoding='utf-8').split('bool itemdb_ishatched_egg(')[1].split('\n}')[0]
        self.assertIn('export_constant(CARD0_PET);', (ROOT / 'src/map/script_constants.hpp').read_text(encoding='utf-8'))
        self.assertIn('item->card[0] == CARD0_PET && item->attribute == 1', egg)
        self.assertIn('identify_item = script_getnum(st, 2) != 0;', builtin('identifyall'))
        self.assertIn('pc_identifyall(sd, identify_item)', builtin('identifyall'))
        self.assertIn('nameid > 0 && sd->inventory.u.items_inventory[i].identify != 1', pc)
        self.assertIn('unidentified_count++;', pc)
        for command in ('getbrokenid', 'repairall'):
            self.assertIn('attribute == 1 && !itemdb_ishatched_egg(', builtin(command))
        self.assertIn('items_inventory[i].nameid &&', builtin('repairall'))
        self.assertEqual(' '.join(COUNT.split()), 'if (!getarg(0)) return identifyall(0); .@n = getarg(1, -1); '
                         'if (.@n >= 0) { if ((.@n && !getbrokenid(.@n)) || getbrokenid(.@n + 1)) return -1; '
                         'return .@n; } .@n = 0; while (getbrokenid(.@n + 1)) .@n++; return .@n;')
        self.assertIn('.@unid = callsub(L_Count, 0);', SUMMARY)
        self.assertIn('.@broken = callsub(L_Count, 1);', SUMMARY)
        self.assertIn('if (.@unid < 0 || .@broken < 0)', SUMMARY)

    def test_per_slot_fees_overlap_and_balance(self):
        self.assertEqual(PRICES, (40, 5000))
        for token in ('.@idFee = .@unid * .@price[0];', '.@fixFee = .@broken * .@price[1];',
                      '.@total = .@idFee + .@fixFee;', '.@wallet = Zeny;', 'if (.@wallet < .@total)',
                      '无需鉴定或修理', '清点不扣费'):
            self.assertIn(token, SUMMARY)
        for value in ('price[0]', 'price[1]', 'idFee', 'fixFee', 'total', 'wallet', 'total - .@wallet', 'wallet - .@total'):
            self.assertIn(f'callfunc("F_InsertComma", .@{value})', SUMMARY)
        # Physical slot, ID, quantity, identify, attribute, hatched-egg marker. Duplicate IDs,
        # stacks, noncanonical flags, and a broken unknown item all count by slot, not ID/amount.
        bag = [(0, 501, 99, 0, 0, False), (9, 1101, 1, 0, 1, False), (12, 1101, 1, 1, 1, False),
               (13, 9001, 1, 1, 1, True), (14, 1101, 1, 2, 2, False), (599, 501, 1, 1, 0, False)]
        unid = [slot for slot, _, _, known, _, _ in bag if known != 1]
        broken = [(slot, item if known == 1 else None) for slot, item, _, known, attr, pet in bag if attr == 1 and not pet]
        self.assertEqual(unid, [0, 9, 14])
        self.assertEqual(broken, [(9, None), (12, 1101)])
        self.assertRegex(' '.join(SUMMARY.split()), r'if \(\.@wallet < \.@total\) mes "两项还差：" \+ '
                         r'callfunc\("F_InsertComma", \.@total - \.@wallet\)[^;]*; else mes "预计剩余：" \+ '
                         r'callfunc\("F_InsertComma", \.@wallet - \.@total\)')
        for a, b, wallet, expected in [
            (0, 0, 0, (0, '余', 0)), (1, 0, 39, (40, '差', 1)), (0, 1, 5000, (5000, '余', 0)),
            (len(unid), len(broken), 10121, (10120, '余', 1)), (600, 600, 0, (3024000, '差', 3024000)),
            (600, 600, 2000000000, (3024000, '余', 1996976000)),
        ]:
            total = a * PRICES[0] + b * PRICES[1]
            self.assertEqual((total, '差' if wallet < total else '余', abs(wallet - total)), expected)

    def test_snapshot_fails_closed_and_never_names_unknowns(self):
        inventory = builtin('getinventorylist')
        for token in ('items_inventory[i].amount > 0', '"@inventorylist_idx"), j),i);',
                      '"@inventorylist_card%d",k+1', 'items_inventory[i].card[k]', '"@inventorylist_count"),j);'):
            self.assertIn(token, inventory)
        for token in ('.@count = callsub(L_Count, .@repair);', 'if (.@count <= 0 || .@count != getarg(1))',
                      'getinventorylist;', 'while (.@i < @inventorylist_count)', '@inventorylist_attribute[.@i] == 1',
                      '@inventorylist_card1[.@i] != CARD0_PET', '@inventorylist_identify[.@i] != 1',
                      '.@row[.@n] = .@i;', '.@n++;', 'if (.@n != .@count)', '件数不符，只列总数。'):
            self.assertIn(token, DETAILS)
        self.assertRegex(DETAILS, r'件数不符，只列总数。";\s*next;\s*return;')
        self.assertNotRegex(DETAILS.split('getinventorylist;')[1].split('if (.@n != .@count)')[0], r'\b(next|select|input|sleep2?)\b')
        for dst, src in [('slot', 'idx'), ('known', 'identify'), ('item', 'id')]:
            self.assertIn(f'copyarray .@{dst}[0], @inventorylist_{src}[0], @inventorylist_count;', DETAILS)
        self.assertNotIn('@inventorylist', PAGE)
        self.assertNotIn('getitemname', DETAILS + SUMMARY)
        self.assertEqual(PAGE.count('getitemname'), 1)
        self.assertIn('.@name$ = "未鉴定物品"; if (.@repair && .@known[.@r] == 1) '
                      '.@name$ = getitemname(.@item[.@r]); mes "背包槽 " + (.@slot[.@r] + 1) + "：" + .@name$;', ' '.join(PAGE.split()))
        self.assertNotRegex(PAGE, r'mes [^;]*\.@(?:item|known|row)\[')
        # The engine considers positive IDs even with zero quantity; the list omits them.
        self.assertNotIn('inventorylist_amount', DETAILS)
        self.assertNotIn('getarraysize', DETAILS)
        bag = [(11, 1), (15, 0)]  # two unknown, broken positive IDs; one zero-quantity row
        rows = [slot for slot, amount in bag if amount > 0]
        self.assertEqual((len(bag), len(rows)), (2, 1))
        self.assertEqual(DETAILS.count('if (.@n != .@count)'), 1)
        self.assertLess(DETAILS.index('if (.@n != .@count)'), DETAILS.index('copyarray'))

    def test_pagination_and_full_bag_budget(self):
        self.assertEqual(SIZE, 5)
        self.assertIn('.@pages = (.@n + .@size - 1) / .@size;', DETAILS)
        for token in ('.@start = (.@page - 1) * .@size;', '.@i < min(.@start + .@size, .@n)', '.@r = .@row[.@i];',
                      'if (.@turn == 1) return;', 'if (.@turn == 2 && .@page > 1) .@page--;',
                      'if (.@turn == 3 && .@page < .@pages) .@page++;', 'if (input(.@target, 0, .@pages) != 0) close;',
                      'if (.@target) .@page = .@target;', 'goto L_Page;'):
            self.assertIn(token, PAGE)
        for n in (1, 4, 5, 6, 10, 11, 599, 600):
            visited = []
            for page in range(1, (n + SIZE - 1) // SIZE + 1):
                start = (page - 1) * SIZE
                visited.extend(range(start, min(start + SIZE, n)))
            self.assertEqual(visited, list(range(n)))
        # run_script_main defaults; one getbrokenid loop plus one row scan before select.
        cmds, jumps = map(int, re.search(r'(\d+), (\d+), //warn_func_mismatch_paramnum/check_cmdcount/check_gotocount', ENGINE).groups())
        scan = DETAILS.split('while (.@i < @inventorylist_count)')[1].split('.@action$ =')[0]
        self.assertEqual((scan.count(';'), scan.count('if (')), (3, 1))
        # Count loop: condition, increment, jump. Scan: while, both ternary arms, indexed
        # assignment, increments, if end, loop end. Reserve fixed work and five rendered rows.
        count_ops = 11 + 9 + 5
        scan_ops = 9 + 30 + 10 + 9 + 6 + 9 + 5
        self.assertLess(600 * (count_ops + scan_ops) + 1024 + SIZE * 256, cmds)
        self.assertLess(600 * 3 + 128, jumps)


if __name__ == '__main__':
    unittest.main()
