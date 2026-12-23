#!/usr/bin/env python3
"""Offline album NPC source contracts and synthetic inventories; not a script VM."""
from dataclasses import dataclass, replace
from pathlib import Path
import re
import unittest


ROOT = Path(__file__).resolve().parents[2]
SOURCE = (ROOT / 'npc/custom/cz/cz_services.txt').read_text(encoding='utf-8')
NPC = re.sub(r'//.*', '', SOURCE.split('::cz_album\t', 1)[1].split('\n}', 1)[0])
DESK, MAIN = NPC.split('L_List:')
MAIN, HELPERS = MAIN.split('L_Bag:')
BAG, VERIFY = HELPERS.split('L_Verify:')
VERIFY, PROTECT = VERIFY.split('L_Protect:')
PROTECT, LOGIN = PROTECT.split('OnPCLoginEvent:')
LIST, PAY = MAIN.split('if (select("取消:确认交付 1 张") != 2) goto L_List;')
PAY, RESULT = PAY.split('L_Return:')
SIZE = int(re.search(r'\.@size = (\d+);', DESK)[1])
NEED = tuple(map(int, re.search(r'setarray \.@need\[0\], ([\d, ]+);', DESK)[1].split(',')))


@dataclass(frozen=True)
class Stack:
    slot: int
    item: int = 4001
    qty: int = 1
    card: bool = True
    flag: str = ''


def inspect(bag, item, known=False):
    """Physical slot, total including rentals, and the only state allowed to pay."""
    rows = [s for s in bag if s.item == item]
    if not rows or not rows[0].card:
        return None
    n = sum(s.qty for s in rows)
    first = rows[0]
    status = '已收录' if known else '保护' if first.flag or n != first.qty else '未交'
    return first.slot, n, status


class AlbumDesk(unittest.TestCase):
    def test_entry_and_original_progression(self):
        self.assertIn('prontera,166,189,4\tscript\t卡片图鉴管理员::cz_album', SOURCE)
        self.assertIn('select("交一张卡片:查看图鉴加成:怪物图鉴（免费查阅）:不了")', DESK)
        self.assertRegex(DESK, r'case 1:\s*\.@start = 0;\s*goto L_List;')
        self.assertRegex(DESK, r'case 3:\s*callfunc "F_CzFieldBook";\s*close;\s*case 4:\s*close;')
        self.assertEqual(NEED, (10, 30, 60, 100, 150, 220, 300))
        self.assertIn('if (.@lv < getarraysize(.@need))', LIST)
        self.assertIn('(.@need[.@lv] - .@total)', LIST)
        self.assertIn('已达最高档', LIST)
        self.assertIn('if (.@new > .@lv)', PAY)
        self.assertIn('callfunc "F_CzAlbumApply";', PAY)
        self.assertIn('if (callfunc("F_CzAlbumLevel") != cz_album_applied_lv)', LOGIN)
        self.assertEqual(NPC.count('F_CzAlbumApply'), 2)
        labels = re.findall(r'^(L_\w+):', NPC, re.M)
        self.assertEqual(len(labels), len(set(labels)))
        for label in re.findall(r'\b(?:goto |callsub[ (])(L_\w+)', NPC):
            self.assertIn(label, labels)

    def test_menu_byte_bounds_and_page_indices(self):
        self.assertEqual(NPC.encode('gbk').decode('gbk'), NPC)
        self.assertEqual(SIZE, 6)
        self.assertNotRegex(LIST, r'\.@menu\$ [^;]*(?:getitemname|\.\@why\$)')
        self.assertIn('.@menu$ += ":" + (.@i + 1) + ". " + .@tag$ + " #" + .@id;', LIST)
        menus = re.findall(r'select\("([^"\n]+)"\)', NPC)
        self.assertEqual(len(menus) + 1, NPC.count('select('))
        menus.append('取消，返回主菜单' + ''.join(f':{i + 1}. 已收录 #4294967295' for i in range(SIZE))
                     + ':上一页:下一页:跳到指定页')
        for text in menus:
            for encoding in ('gbk', 'utf-8'):
                self.assertLess(len(text.encode(encoding)), 255)
        for token in ('while (.@i < @inventorylist_count)', '.@seen[.@id] == .@scan',
                      '.@seen[.@id] = .@scan;', '.@cards[.@c] = .@id;', 'if (!.@c)',
                      '.@start = min(.@start, (.@pages - 1) * .@size);',
                      '.@rows = min(.@size, .@c - .@start);', '.@pick = select(.@menu$) - 2;',
                      'if (.@pick == -1) goto L_Desk;', 'if (.@pick < 0 || .@pick >= .@opts) close;',
                      'if (.@pick >= .@rows) close;', '.@id = .@cards[.@start + .@pick];',
                      'if (input(.@page, 0, .@pages) != 0) close;', 'if (.@page > 0) .@start = (.@page - 1) * .@size;'):
            self.assertIn(token, LIST)
        scan = LIST.split('while (.@i < @inventorylist_count)')[1].split('if (!.@c)')[0]
        self.assertNotRegex(scan, r'\b(?:for|while|inarray|countitem4?|callsub|select)\b')
        for opt, label in [('prev', '上一页'), ('more', '下一页'), ('jump', '跳到指定页')]:
            self.assertIn('.@' + opt + ' = -1;', LIST)
            self.assertRegex(LIST, rf'\.@{opt} = \.@opts;\s*\.@opts\+\+;\s*\.@menu\$ \+= ":{label}";')
        for n in (1, 5, 6, 7, 12, 13, 599, 600):
            visited = []
            for start in range(0, n, SIZE):
                rows = min(SIZE, n - start)
                moves = [key for key, ok in [('prev', start > 0), ('more', start + rows < n),
                                             ('jump', n > SIZE * 2)] if ok]
                options = ['cancel', *range(start, start + rows), *moves]
                for pick, action in enumerate(options, -1):
                    if 0 <= pick < rows:
                        self.assertEqual(action, start + pick)
                        visited.append(action)
                    elif pick >= rows:
                        self.assertEqual(action, moves[pick - rows])
            self.assertEqual(visited, list(range(n)))

    def test_inventory_engine_contract_and_full_page_budget(self):
        engine = (ROOT / 'src/map/script.cpp').read_text(encoding='utf-8')
        exports = (ROOT / 'src/map/script_constants.hpp').read_text(encoding='utf-8')
        for key in ('INT_MAX', 'MAX_INVENTORY', 'ITEMINFO_SUBTYPE', 'CARD_NORMAL'):
            self.assertIn(f'export_constant({key});', exports)
        inventory = engine.split('BUILDIN_FUNC(getinventorylist)', 1)[1].split('\n}', 1)[0]
        for field in set(re.findall(r'@inventorylist_\w+\$?', NPC)):
            self.assertIn(f'"{field}"', inventory)
        self.assertIn('"@inventorylist_idx"), j),i);', inventory)
        self.assertIn('std::to_string(sd->inventory.u.items_inventory[i].unique_id)', inventory)
        self.assertIn('items_inventory[i].amount > 0', inventory)
        debit = engine.split('BUILDIN_FUNC(delitemidx)', 1)[1].split('\n}', 1)[0]
        self.assertIn('pc_delitem(sd, idx, amount, 0, 0, LOG_TYPE_SCRIPT) == 0', debit)
        self.assertIn('itm->option[j].param != it.option[j].param', engine)
        self.assertIn('(!rental && itm->expire_time == 0)', engine)
        self.assertIn('id, MAX_INVENTORY, expanded, st, sd, true)', engine)
        self.assertLess(BAG.index('deletearray @inventorylist_id[0];'), BAG.index('getinventorylist;'))
        self.assertIn('getarraysize(@inventorylist_id) != @inventorylist_count', LIST)
        self.assertLess(LIST.index('max(@inventorylist_id) > INT_MAX'), LIST.index('.@seen[.@id]'))

        # Source defaults per run_script_main, not live settings. Longest scan: every
        # row is new. while + read + i++ + if + two indexed sets + c++ + back edge.
        cmd, jumps = map(int, re.search(r'(\d+), (\d+), //warn_func_mismatch_paramnum/check_cmdcount/check_gotocount', engine).groups())
        scan = LIST.split('while (.@i < @inventorylist_count)')[1].split('if (!.@c)')[0]
        self.assertEqual(scan.count(';'), 6)  # Recount opcodes if the scan changes.
        self.assertEqual(scan.count('if ('), 1)
        per_slot = 9 + 10 + 9 + 20 + 10 + 10 + 9 + 5
        # Conservative allowances for the six displayed rows and fixed page work.
        self.assertLess(600 * per_slot + SIZE * 1024 + 4096, cmd)
        self.assertLess(600 * 2 + SIZE * 32 + 128, jumps)

    def test_only_single_ordinary_stack_even_if_interleaved(self):
        self.assertIn('countitem(.@id) + rentalcountitem(.@id)', LIST)
        self.assertIn('.@why$[.@i] = callsub(L_Protect, .@id, .@slot[.@i], .@held[.@i]);', LIST)
        self.assertIn('if (.@known[.@pick] || .@why$[.@pick] != "")', LIST)
        self.assertIn('保护原因：', LIST)
        self.assertIn('goto L_Return;', LIST)
        self.assertIn('select("离开:返回列表") == 2) goto L_List;', RESULT)
        self.assertLess(BAG.index('deletearray @inventorylist_uniqueid$[0];'), BAG.index('getinventorylist;'))
        self.assertLess(PROTECT.index('.@row < 0 || .@row >= @inventorylist_count'), PROTECT.index('[.@row]'))
        for token in ('@inventorylist_id[.@row] != .@id', 'getiteminfo(.@id, ITEMINFO_TYPE) != IT_CARD',
                      '@inventorylist_idx[.@row] != .@idx', '.@idx < 0 || .@idx >= MAX_INVENTORY',
                      '.@rent = rentalcountitem(.@id);', '.@n < 1 || countitem(.@id) + .@rent != .@n',
                      '@inventorylist_amount[.@row] != .@n', '@inventorylist_uniqueid$[.@row] != "0"',
                      'getiteminfo(.@id, ITEMINFO_SUBTYPE) != CARD_NORMAL', 'if (!@inventorylist_tradable[.@row])',
                      'countitem4(.@id, 1, 0, 0, 0, 0, 0, 0, 0, .@zero, .@zero, .@zero) != .@n'):
            self.assertIn(token, PROTECT)
        for flag in ('favorite', 'bound', 'equip', 'expire'):
            self.assertIn('@inventorylist_' + flag + '[.@row]', PROTECT)
        ordinary = Stack(0, qty=4)
        self.assertEqual(inspect([ordinary], 4001), (0, 4, '未交'))
        self.assertEqual(inspect([ordinary], 4001, True), (0, 4, '已收录'))
        middle = [Stack(i, 5000 + i) for i in range(1, 599)]
        for flag in ('', 'favorite', 'bound', 'equip', 'expire', 'unique', 'option', 'grade', 'card4', 'enchant', 'untradable'):
            other = Stack(599, qty=2, flag=flag)
            self.assertEqual(inspect([other], 4001), (599, 2, '保护' if flag else '未交'))
            for bag in ([ordinary, *middle, other], [replace(other, slot=0), *middle, replace(ordinary, slot=599)]):
                self.assertEqual(len(dict.fromkeys(row.item for row in bag)), 599)
                self.assertEqual(inspect(bag, 4001), (0, 6, '保护'))

    def test_confirm_twice_against_original_selection_then_verified_debit(self):
        verify = 'if (!callsub(L_Verify, .@cid, .@aid, .@total, .@id, .@idx, .@n)) goto L_Changed;'
        for token in ('getcharid(0) != getarg(0)', 'getcharid(3) != getarg(1)', 'cz_album_cnt != getarg(2)',
                      'getd("cz_album_" + .@id)', 'callsub L_Bag;', 'callsub(L_Protect, .@id, getarg(4), getarg(5)) == ""'):
            self.assertIn(token, VERIFY)
        self.assertIn(verify, LIST)
        self.assertIn('永久消耗 1 张', LIST)
        self.assertIn('.@idx = .@slot[.@pick];', LIST)
        self.assertIn('.@n = .@held[.@pick];', LIST)
        order = [verify, 'if (!delitemidx(.@idx, 1)) goto L_Error;',
                 'if (countitem(.@id) != .@n - 1 || rentalcountitem(.@id)) goto L_Error;',
                 'setd "cz_album_" + .@id, 1;', 'if (getd("cz_album_" + .@id) != 1) goto L_RecordError;',
                 'cz_album_cnt++;', 'if (cz_album_cnt != .@total + 1) goto L_RecordError;',
                 'callfunc("F_CzAlbumLevel")', 'F_CzAlbumApply']
        positions = [PAY.index(token) for token in order]
        self.assertEqual(positions, sorted(positions))
        self.assertNotRegex(PAY + HELPERS, r'\b(?:next|prompt|select|input|sleep2?|progressbar)\b')
        self.assertNotRegex(NPC, r'\b(?:delitem|getitem|freeloop|query_sql|attachrid|bonus_script)\b')
        for token in ('delitemidx(', 'setd ', 'cz_album_cnt++;'):
            self.assertEqual(NPC.count(token), 1)
        self.assertRegex(RESULT, r'L_RecordError:\s*mes "已扣 1 张[^;]+;\s*close;')
        self.assertRegex(RESULT, r'L_Error:\s*mes [^;]+;\s*close;\s*$')
        original = Stack(515, qty=3)
        target = inspect([original], 4001)
        for changed in ([], [replace(original, item=4002)], [replace(original, card=False)],
                        [replace(original, qty=2)], [replace(original, qty=4)], [replace(original, slot=516)],
                        [replace(original, qty=2), Stack(599)], [replace(original, flag='favorite')]):
            self.assertNotEqual(inspect(changed, 4001), target)
        self.assertNotEqual(inspect([original], 4001, True), target)
        self.assertEqual(inspect([Stack(0, 501, card=False), original], 4001), target)


if __name__ == '__main__':
    unittest.main()
