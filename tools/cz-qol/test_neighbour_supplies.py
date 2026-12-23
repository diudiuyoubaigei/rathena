#!/usr/bin/env python3
"""Offline source contracts for Ahe's read-only supply list, not an NPC VM."""
import json
from pathlib import Path
import re
import unittest


ROOT = Path(__file__).resolve().parents[2]
SOURCE = (ROOT / 'npc/custom/cz/cz_neighbours.txt').read_text(encoding='utf-8')
MENU, PAGES = re.sub(r'//.*', '', SOURCE).split('L_Book:', 1)
BOOK, SUPPLIES = PAGES.split('L_RaceReview:', 1)[0].split('S_Supplies:', 1)
VIEW = SUPPLIES.split('L_SupplyView:', 1)[1]
FEED = SOURCE.split('function\tscript\tF_CzNbFeed\t{', 1)[1]


def table(key):
    row = SUPPLIES.split(f'setarray .@{key}[1],', 1)[1].split(';', 1)[0]
    return json.loads('[' + row + ']')


class NeighbourSupplies(unittest.TestCase):
    def test_book_entry_and_return(self):
        self.assertEqual(SOURCE.encode('gbk').decode('gbk'), SOURCE)
        self.assertRegex(MENU, r'select\("坐骑册和寻访路线:[^"]+"\)\) \{\s+case 1:\s+goto L_Book;')
        self.assertIn('select("伙伴备粮:职业坐骑:告辞")) { case 1: callsub S_Supplies; next; goto L_Book;',
                      ' '.join(BOOK.split()))
        self.assertIn('cz_nb_ride[.@i]', BOOK)
        self.assertIn('照常拜访', BOOK)
        self.assertIn('照常拜访（喂食或应援）:南门合照，请它赴约', FEED)

    def test_three_rows_follow_actual_visits(self):
        names, spots, ids = table('name$'), table('spot$'), table('food')
        rows = re.findall(r'^prt_fild08,(\d+),(\d+),4\tscript\t野外NPC(\w+)::[^\n]+\n\s*'
                          r'callfunc "F_CzNbFeed", (\d+), "(\w+)", (\d+),', FEED, re.M)
        self.assertEqual(len(rows), 3)
        foods = {512: '苹果', 515: '胡萝卜', 513: '香蕉'}
        self.assertEqual(len(names), len(spots))
        self.assertEqual(set(ids), set(foods))
        self.assertEqual(len(names), 3)
        for i, (x, y, npc, slot, name, item) in enumerate(rows):
            self.assertEqual((npc, int(slot), name, int(item)), (names[i], i + 1, names[i], ids[i]))
            self.assertEqual(spots[i], f'({x},{y}) {foods[ids[i]]}')
        self.assertIn('.@i == 2 ? "(48,58)" : "(104,49)"', VIEW)
        self.assertIn('(104,49) 卖苹果、香蕉，(48,58) 卖胡萝卜', FEED)
        self.assertIn('prt_fild08', VIEW)

    def test_requery_rereads_character_inventory_and_time(self):
        self.assertIn('L_SupplyList: .@pick = 0; L_SupplyView: next;', ' '.join(SUPPLIES.split()))
        self.assertIn('select(.@name$[1], .@name$[2], .@name$[3], "重查", "返回坐骑册"); '
                      'if (.@pick == 4) goto L_SupplyList; if (.@pick < 1 || .@pick > 3) return; '
                      'goto L_SupplyView;', ' '.join(VIEW.split()))
        self.assertIn('select("重查这只:返回备粮单:返回坐骑册")) { case 1: goto L_SupplyView; '
                      'case 2: goto L_SupplyList; default: return;', ' '.join(VIEW.split()))
        for read in ('.@now = gettimetick(2);', 'for (.@i = 1; .@i <= 3; .@i++)',
                     'if (.@pick && .@pick != .@i) continue;', 'cz_nb_seen[.@i]',
                     '.@mate = cz_nb_mate$ == .@name$[.@i];', '.@need = max(0, 3 - cz_nb_bond[.@i]);',
                     '.@have = countitem(.@food[.@i]);', '.@lack = max(0, .@need - .@have);',
                     '.@left = max(0, cz_nb_next[.@i] - .@now);'):
            self.assertIn(read, VIEW)
        self.assertIn('还需 %d 份  现有 %d  缺口 %d", .@need, .@have, .@lack', VIEW)
        self.assertIn('仅供参考', VIEW)

    def test_full_bond_bypasses_cooldown_and_restock(self):
        self.assertIn('if (cz_nb_bond[.@i] < 3) { .@left = cz_nb_next[.@i] - gettimetick(2);',
                      ' '.join(FEED.split()))
        self.assertIn('delitem .@food, 1; cz_nb_bond[.@i]++; cz_nb_next[.@i] = gettimetick(2) + 60;',
                      ' '.join(FEED.split()))
        status, advice = VIEW.split('if (!.@pick) continue;', 1)
        self.assertIn('if (!.@need) .@when$ = "不用再喂"; else if (.@left)', ' '.join(status.split()))
        self.assertRegex(advice, r'if \(!\.@need\) \{\s+mes \.@mate \? [^;]+;\s+continue;\s*\}\s+if \(\.@lack\)')
        for guard in ('if (!cz_nb_seen[.@i])', 'if (.@left)', 'else if (!.@have)', 'if (.@need == 1)'):
            self.assertIn(guard, advice)

    def test_only_dialogue_locals_and_read_only_inputs(self):
        code = re.sub(r'"[^"]*"', '', BOOK + SUPPLIES)
        self.assertEqual(code.count('setarray '), code.count('setarray .@'))
        code = re.sub(r'\.@\w+\$?\s*(?:=(?!=)|\+\+)', '', code)
        self.assertNotRegex(code, r'(?<![!=<>])=(?!=)|\+\+|--')
        code = re.sub(r'\.@\w+\$?', '', code)
        allowed = set('L_Book S_Supplies L_SupplyList L_SupplyView .mount$ cz_nb_ride cz_nb_seen '
                      'cz_nb_mate$ cz_nb_bond cz_nb_next mes next close select switch case default '
                      'callsub goto return if else for continue setarray gettimetick countitem max sprintf'.split())
        self.assertFalse(set(re.findall(r'[a-zA-Z_.$@#][\w$]*', code)) - allowed)


if __name__ == '__main__':
    unittest.main()
