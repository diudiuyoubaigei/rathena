#!/usr/bin/env python3
"""Offline checks of the guild picker against the preview and hiring desk, no NPC VM."""
import re
import unittest

from test_mercenary_ranks import DESK, DETAIL, FLOW, GUILD, SOURCE, array


RANK, REST = ' '.join(DETAIL.split()).split('while (.@grade == 13) { ')
PICKER, PREVIEW = REST.split(' } if (.@grade < 1 || .@grade > 10) close; ')
TAIL = PICKER.split('select(.@menu$ + "', 1)[1].split('"', 1)[0]


class MercenaryReady(unittest.TestCase):
    def test_guild_requery_and_read_only(self):
        self.assertTrue(RANK.endswith('换公会:离开:按当前条件挑阶级"); clear; if (.@grade == 11) goto L_Guild; '))
        spear, sword, bow = array(DESK, 'guild')
        self.assertIn(f'.@g = .@guild$ == "Spear" ? {spear} : (.@guild$ == "Sword" ? {sword} : {bow});', GUILD)
        self.assertTrue(PICKER.startswith('.@faith = mercenary_get_faith(.@g); .@menu$ = ""; .@n = 0; '
                                         'for (.@i = 1; .@i <= 10; .@i++) { '))
        self.assertIn('else mes "暂无同时满足这三项条件的阶级。";', PICKER)
        self.assertIn('不能代替招募员核对', PICKER)
        self.assertIn('还需自行使用，不保证能召唤', PICKER)
        code = re.sub(r'"[^"]*"|\.@\w+\$?', '', PICKER)
        self.assertEqual(set(re.findall(r'[A-Za-z_]\w*', code)),
                         {'mercenary_get_faith', 'for', 'if', 'continue', 'BaseLevel', 'Zeny', 'mes',
                          'else', 'select', 'clear', 'goto', 'L_Rank', 'close'})
        self.assertNotRegex(code, r'\b(?:Zeny|BaseLevel)\s*(?:[+*/-]?=|\+\+|--)')

    def test_all_three_thresholds_and_noncontiguous_ranks(self):
        for var in ('level', 'price'):
            formula = re.search(rf'\.@{var} = [^;]+;', PREVIEW)[0]
            self.assertIn(formula.replace('.@grade', '.@i'), PICKER)
        self.assertIn('if (BaseLevel < .@level || .@faith < .@requires[.@i] || Zeny < .@price) continue; '
                      '.@n++; .@ready[.@n] = .@i;', PICKER)
        normal, exchange = DESK.split('case 4:', 1)
        faith10 = int(re.search(r'\.@required = (\d+);', exchange)[1])
        requires = [0] * 7 + list(map(int, array(GUILD, 'requires', 7)))
        self.assertEqual(requires[7:], list(map(int, array(normal, 'requires', 7))) + [faith10])
        lvl10, base, step = map(int, re.search(r'\.@i == 10 \? (\d+) : (\d+) \+ (\d+) \* \.@i;', PICKER).groups())
        cost10, unit = map(int, re.search(r'\.@i == 10 \? (\d+) : (\d+) \* \.@i;', PICKER).groups())

        def ready(level, faith, zeny):
            return [i for i in range(1, 11) if level >= (lvl10 if i == 10 else base + step * i)
                    and faith >= requires[i] and zeny >= (cost10 if i == 10 else unit * i)]

        for i, faith in enumerate([0, 0, 0, 0, 0, 0, 50, 100, 300, 500], 1):
            level, cost = (90, 0) if i == 10 else (5 + 10 * i, 7000 * i)
            self.assertIn(i, ready(level, faith, cost))
            self.assertNotIn(i, ready(level - 1, faith, cost))
            if cost:
                self.assertNotIn(i, ready(level, faith, cost - 1))
            if faith:
                self.assertNotIn(i, ready(level, faith - 1, cost))
        self.assertEqual(ready(90, 500, 0), [10])
        self.assertEqual(ready(94, 500, 63000), list(range(1, 9)) + [10])
        self.assertEqual(ready(95, 500, 63000), list(range(1, 11)))
        self.assertEqual(ready(95, 499, 0), [])

    def test_menu_bounds_and_only_original_detail(self):
        self.assertIn('.@menu$ += .@i + " 阶" + (.@i == 10 ? "（忠诚兑换）" : "") + ":";', PICKER)
        self.assertEqual(TAIL, '重查:返回全部阶级')
        self.assertTrue(PICKER.endswith('.@pick = select(.@menu$ + "' + TAIL + '"); clear; '
                                        'if (.@pick == .@n + 1) continue; if (.@pick == .@n + 2) goto L_Rank; '
                                        'if (.@pick < 1 || .@pick > .@n) close; .@grade = .@ready[.@pick];'))
        self.assertTrue(PREVIEW.startswith('} .@id = '))
        self.assertIn('.@faith = mercenary_get_faith(.@g);', PREVIEW)
        self.assertIn('if (.@browse) { .@pick = select("返回换阶比较:请带路（再确认）:离开");', PREVIEW)
        self.assertEqual(FLOW.count('warp '), 1)
        self.assertEqual(SOURCE.encode('gbk').decode('gbk'), SOURCE)
        longest = ''.join(f'{i} 阶:' for i in range(1, 10)) + '10 阶（忠诚兑换）:' + TAIL
        for encoding in ('gbk', 'utf-8'):
            self.assertLess(len(longest.encode(encoding)), 255)


if __name__ == '__main__':
    unittest.main()
