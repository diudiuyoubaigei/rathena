#!/usr/bin/env python3
"""Offline farm watering preview: dialogue contracts and per-plot rounding."""
from itertools import product
from pathlib import Path
import re
import unittest


ROOT = Path(__file__).resolve().parents[2]
SOURCE = (ROOT / 'npc/custom/cz/cz_life.txt').read_text(encoding='utf-8')
FARM = re.sub(r'//.*', '', SOURCE.split('::cz_farm\t', 1)[1].split('\n}', 1)[0])
BEFORE, TABLE = FARM.split('L_CzFarmTable:')
DETAIL, SIZES = TABLE.split('if (.@empty) .@n = select(.@sizes$ + .@more$);')
TOTAL, EMPTY = SIZES.split('} else if (!.@empty) {')


class FarmWaterPreview(unittest.TestCase):
    def test_single_plot_even_when_full_and_total_only_for_valid_size(self):
        self.assertEqual(TABLE.encode('gbk').decode('gbk'), TABLE)
        self.assertIn('没有空地，仍可选种查表。', DETAIL)
        self.assertIn('每块随机收成 ', DETAIL)
        self.assertIn('未计浇水', DETAIL)
        self.assertIn('成熟前浇一次水，每块预计收成 " + .@wetLow + "～" + .@wetHigh', DETAIL)
        self.assertNotIn('if (', DETAIL.split('.@row = .@seed * 5;')[1])
        self.assertTrue(TOTAL.lstrip().startswith('if (.@n >= 1 && .@n <= .@empty) {'))
        self.assertIn('件，未计浇水。', TOTAL)
        self.assertIn('每块都浇一次水，预计合计 " + (.@wetLow * .@n) + "～" + (.@wetHigh * .@n)', TOTAL)
        self.assertTrue(EMPTY.lstrip().startswith('.@nav = select(.@more$);'))
        self.assertNotIn('.@wet', BEFORE + EMPTY)
        self.assertNotRegex(TABLE, r'\b(?:cz_farm_\w+|callsub|callfunc|rand|getitem|delitem|query_sql)\b|Zeny\s*[-+*/]?=')

    def test_each_crop_and_size_against_all_possible_harvests(self):
        server = (ROOT / 'src/char/cz_life.hpp').read_text(encoding='utf-8')
        self.assertRegex(server, r'if \(state\.watered\)\s*first\.amount = first\.amount \* 13 / 10;')
        terms = re.findall(r'\.@wet(Low|High) = \.@crop\[\.@row \+ (\d+)\] \* (\d+) / (\d+);', DETAIL)
        self.assertEqual([name for name, *_ in terms], ['Low', 'High'])
        crops = BEFORE.split('setarray .@crop[0],')[1].split(';')[0]
        values = list(map(int, crops.split(',')))
        self.assertEqual(len(values), 9 * 5)
        totals = {}
        for i in range(0, len(values), 5):
            row = values[i:i+5]
            item, _, _, low, high = row
            preview = [row[int(col)] * int(mul) // int(div) for _, col, mul, div in terms]
            watered = [base * 13 // 10 for base in range(low, high + 1)]
            for n in range(1, 4):
                with self.subTest(item=item, plots=n):
                    actual = [sum(plots) for plots in product(watered, repeat=n)]
                    totals[item, n] = tuple(bound * n for bound in preview)
                    self.assertEqual(totals[item, n], (min(actual), max(actual)))
        # Scaling the combined unwatered bounds instead would give 13-23 and 23-39.
        self.assertEqual(totals[512, 2], (12, 22))
        self.assertEqual(totals[515, 3], (21, 39))


if __name__ == '__main__':
    unittest.main()
