#!/usr/bin/env python3
"""Offline farm menu contracts and seed arithmetic. No NPC VM or live data."""
import json
from pathlib import Path
import re
import unittest


ROOT = Path(__file__).resolve().parents[2]
SOURCE = (ROOT / 'npc/custom/cz/cz_life.txt').read_text(encoding='utf-8')
RULES = (ROOT / 'src/common/cz_life_rules.inc').read_text(encoding='utf-8')
FARM = re.sub(r'//.*', '', SOURCE.split('::cz_farm\t', 1)[1].split('\n}', 1)[0])
COOK = SOURCE.split('::cz_cook\t', 1)[1].split('\n}', 1)[0]
ORIGINAL, PLAN = FARM.split('L_CzFarmPlan:')
ENTRY, PLOTS = ORIGINAL.split('L_CzFarmPlot:')


def values(text, name):
    body = re.search(r'setarray \.@' + re.escape(name) + r'\[0\],\s*([^;]+);', text)[1]
    return json.loads('[' + body + ']')


class FarmPlan(unittest.TestCase):
    def test_status_and_existing_choices_first(self):
        self.assertEqual(FARM.encode('gbk').decode('gbk'), FARM)
        self.assertIn('prontera,164,185,4\tscript\t农场管理员::cz_farm', SOURCE)
        self.assertRegex(ENTRY, r'\.@status = cz_farm_status\(0\);\s*if \(\.@status <= 0\) \{[^}]+close;\s*\}')
        self.assertLess(ENTRY.index('if (.@status <= 0)'), ENTRY.index('select('))
        self.assertRegex(ENTRY, r'if \(\.@ready\)\s*\.@action = select\("逐块操作:批量收获:离开:选种试算"\);\s*'
                                r'else\s*\.@action = select\("逐块操作:离开:选种试算"\);')
        self.assertIn('if ((.@ready == 0 && .@action == 2) || (.@ready && .@action == 3)) close;', ENTRY)
        self.assertIn('if (.@action == (.@ready ? 4 : 3)) goto L_CzFarmPlan;', ENTRY)
        self.assertRegex(ENTRY, r'if \(\.@ready && \.@action == 2\) \{\s*\.@rc = cz_farm_harvest\(\);')
        self.assertEqual(re.findall(r'\bcz_farm_(\w+)\(', FARM), ['status', 'harvest', 'start', 'care', 'claim'])
        steps = ['.@plot = select("1 号地:2 号地:3 号地:走了");', 'if (.@plot == 4) close;',
                 'if (!@cz_plot_crop[.@plot])', '.@k = select(.@menu$ + "不种了") - 1;',
                 'if (.@k >= .@ncrop) close;', 'cz_farm_start(.@plot, .@k + 1)']
        self.assertEqual(sorted(steps, key=PLOTS.index), steps)
        self.assertTrue(PLOTS.rstrip().endswith('close;'))

    def test_crops_and_per_serving_labels_match_both_ingredients(self):
        crops = values(ENTRY, 'crop')
        generated = RULES.split('Crop crops[] = {')[1].split('};')[0]
        self.assertEqual(crops, list(map(int, re.findall(r'\d+', generated))))
        self.assertEqual(len(crops), 9 * 5)
        self.assertIn('.@ncrop = getarraysize(.@crop) / 5;', ENTRY)
        ingredients = {}
        for col in '12':
            for dish, item, need in zip(values(COOK, 'name$'), values(COOK, 'm' + col), values(COOK, 'n' + col), strict=True):
                if item:
                    self.assertNotIn(item, ingredients)
                    ingredients[item] = f'{dish} x{need}'
        self.assertEqual(values(PLAN, 'dish$'), [ingredients.get(item, '无') for item in crops[::5]])
        for token in ('.@i < .@ncrop', '.@id = .@crop[.@i * 5];', 'countitem(.@id)', '.@dish$[.@i]',
                      '背包数不含租赁', '以老饕核对为准', '.@seeds$ += getitemname(.@id) + ":";',
                      'if (.@seed < 0 || .@seed > .@ncrop) close;', 'if (.@seed == .@ncrop) goto L_CzFarmPlot;',
                      '.@row = .@seed * 5;', '.@crop[.@row + 2] + " 小时成熟。"', '每块随机收成', '未计浇水'):
            self.assertIn(token, PLAN)

    def test_empty_only_and_explicit_return(self):
        self.assertRegex(ENTRY, r'\.@empty = 0;\s*for \(\.@i = 1; \.@i <= 3; \.@i\+\+\) \{\s*'
                                r'if \(!@cz_plot_crop\[\.@i\]\) \{\s*\.@empty\+\+;')
        self.assertRegex(PLAN, r'for \(\.@i = 1; \.@i <= \.@empty; \.@i\+\+\)\s*\.@sizes\$ \+= "试算 " \+ \.@i \+ " 块:";')
        self.assertIn('if (!.@empty) mes "没有空地，仍可选种查表。";', PLAN)
        self.assertIn('select(.@seeds$ + "返回逐块操作:离开") - 1;', PLAN)
        self.assertIn('.@more$ = "换种查看:返回逐块操作:离开";', PLAN)
        self.assertRegex(PLAN, r'\.@n = select\(\.@sizes\$ \+ \.@more\$\);\s*if \(\.@n >= 1 && \.@n <= \.@empty\) \{')
        self.assertRegex(PLAN, r'\.@nav = select\(\.@more\$\);\s*\} else\s*\.@nav = \.@n - \.@empty;\s*clear;\s*'
                               r'if \(\.@nav == 1\) goto L_CzFarmTable;\s*if \(\.@nav == 2\) goto L_CzFarmPlot;\s*close;\s*$')

    def test_totals_and_wallet_boundaries(self):
        self.assertIn('.@total = .@crop[.@row + 1] * .@n;', PLAN)
        self.assertIn('max(0, .@total - Zeny)', PLAN)
        columns = list(map(int, re.findall(r'\.@crop\[\.@row \+ (\d+)\] \* \.@n', PLAN)))
        self.assertEqual(columns, [1, 3, 4])  # growth time is per plot, not additive
        crops = values(ENTRY, 'crop')
        for row in range(0, len(crops), 5):
            _, price, hours, low, high = crops[row:row+5]
            self.assertGreater(hours, 0)
            for n in range(1, 4):
                total, lo, hi = (crops[row + col] * n for col in columns)
                self.assertEqual((lo, hi), (sum([low] * n), sum([high] * n)))
                self.assertLess(lo, hi)
                fee = sum([price] * n)
                for wallet, gap in ((0, fee), (fee - 1, 1), (fee, 0), (fee + 1, 0)):
                    self.assertEqual(max(0, total - wallet), gap)

    def test_plan_only_reads_and_uses_dialogue_locals(self):
        # Strip dialogue literals and local variables: no timers, writes, calls or other jumps.
        code = re.sub(r'"[^"]*"|\.@\w+\$?', '', PLAN)
        allowed = {'setarray', 'for', 'if', 'else', 'select', 'mes', 'clear', 'close', 'goto', 'getitemname',
                   'max', 'countitem', 'Zeny', 'L_CzFarmTable', 'L_CzFarmPlot'}
        self.assertFalse(set(re.findall(r'[A-Za-z_]\w*', code)) - allowed)
        self.assertNotRegex(code, r'[@#$]|Zeny\s*[+\-*/%]?=|Zeny\s*(?:\+\+|--)')
        self.assertNotRegex(PLAN, r'\.@(?:plot|k|action|rc|care|ready|status|menu)\b')
        self.assertIn('另选空地和种子确认', PLAN)


if __name__ == '__main__':
    unittest.main()
