#!/usr/bin/env python3
"""流派衣柜和试衣镜：脚本和 C++ 对同一批编号的约定，菜单长度，旧搭配的搬迁。"""
import re
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
SETS = (ROOT / 'npc/custom/cz/cz_sets.txt').read_text(encoding='utf-8')
MIRROR = (ROOT / 'npc/custom/cz/cz_style.txt').read_text(encoding='utf-8')
LOOK = (ROOT / 'src/map/cz_look.inc').read_text(encoding='utf-8')
STATE = (ROOT / 'src/map/cz_checkpoint.hpp').read_text(encoding='utf-8')
REASONS = re.search(r'enum class Reason : uint8 \{([^}]+)\}',
                    (ROOT / 'src/common/cz_checkpoint.hpp').read_text(encoding='utf-8'))[1].replace(' ', '').split(',')
WEAPONS = re.search(r'enum weapon_type : uint8 \{(.*?)MAX_WEAPON_TYPE,', (ROOT / 'src/map/pc.hpp').read_text(encoding='utf-8'), re.S)[1]


class WardrobeLooks(unittest.TestCase):
    def test_script_and_map_server_use_the_same_look_slots(self):
        self.assertIn('(left ? 40 : 10) + held.subtype : 4', LOOK)
        self.assertIn('10 + .@right, (.@left ? 40 + .@left : 4)', SETS)
        types = len(re.findall(r'\bW_\w+', WEAPONS))
        names = re.search(r'setarray \.@w\$\[1\], (.*?);', SETS, re.S)[1]
        self.assertEqual(len(re.findall('"[^"]+"', names)), types - 1)   # every type but bare hands
        self.assertLessEqual(10 + types, 40)
        self.assertLessEqual(40 + types, 64)   # a saved outfit copies 64 places
        self.assertEqual(SETS.count(', 64;'), 2)

    def test_piece_places_and_reasons_match_the_script(self):
        places = dict((k, int(v)) for k, v in re.findall(r'(at_\w+) = (-?\d+)', STATE))
        self.assertEqual(places, {'at_nowhere': -1, 'at_cart': 100, 'at_bag': 101, 'at_worn': 102})
        self.assertEqual((REASONS[9], REASONS[10]), ('weight', 'space'))
        self.assertIn('.@cz_why[.@i] == 9 ? "（负重不够）" : (.@cz_why[.@i] == 10 ? "（背包满了）"', SETS)

    def test_longest_menus_fit_the_client(self):
        row = '：' + '某' * 25 + '（在用）'   # item names hold at most 50 bytes
        page = ':'.join(['跟随装备'] + [row] * 8 + ['下一页', '上一页', '返回'])
        self.assertLess(len(page.encode('gbk')), 2000)
        for text in (SETS, MIRROR):
            text.encode('gbk')
            for line in re.findall(r'"([^"\n]*)"', text):
                self.assertLessEqual(len(line.encode('gbk')), 250)

    def test_questions_are_never_half_of_a_condition(self):
        # && and || run both sides: a menu there would open even when it is not wanted
        for text in (SETS, MIRROR):
            self.assertNotRegex(text, r'(&&|\|\|)[^;{\n]*\b(select|prompt|input)\(')

    def test_only_the_wardrobe_owns_fixed_looks(self):
        self.assertNotRegex(MIRROR, r'LOOK_HEAD|LOOK_ROBE|cz_look|getinventorylist|bindatcmd')
        self.assertEqual(re.findall(r'bindatcmd "(\w+)"', SETS), ['czset', 'czstyle'])


if __name__ == '__main__':
    unittest.main()
