#!/usr/bin/env python3
"""Offline gather estimates: navigation, menu sizes and per-attempt arithmetic."""
import re
import unittest

from test_gather_routes import LIFE, LIST, POOLS, RECIPE, TABLE


FLOW = ' '.join(LIST.split())
NAV, BANDS = re.findall(r'select[(]"([^"]+)"[)]', LIST)
CANCEL = '0（取消）'


class GatherBatches(unittest.TestCase):
    def test_first_serving_recheck_and_exit(self):
        self.assertEqual(NAV.split(':'), ['换材料查看', '返回采集菜单（另选才开始）', '离开', '按份备料', '重查随身'])
        self.assertIn('.@mat = .@id[.@k]; .@tries = 1; while (1) { clear; '
                      'mes "[" + getitemname(.@mat) + "] 随身 " + countitem(.@mat)', FLOW)
        self.assertIn(f'callsub L_CzGatherRecipe, .@mat, .@tries; .@nav = select("{NAV}"); '
                      'if (.@nav != 4 && .@nav != 5) break; if (.@nav == 4) {', FLOW)
        self.assertEqual(LIST.count('.@tries = '), 2)
        self.assertTrue(FLOW.endswith('if (getarg(4) != gettime(DT_DAYOFYEAR)) return; } '
                                      'if (.@nav == 2) return; if (.@nav != 1) close; clear; }'))

    def test_choices_match_labels_and_zero_preserves_count(self):
        self.assertIn(f'.@band = select("{BANDS}") - 1; '
                      'if (.@band < 0 || .@band > 10) close; if (.@band) {', FLOW)
        self.assertIn('.@base = (.@band - 1) * 10;', LIST)
        self.assertIn('.@span = .@band == 10 ? 9 : 10;', LIST)
        self.assertIn(f'.@options$ = "{CANCEL}";', LIST)
        self.assertIn('for (.@i = 1; .@i <= .@span; .@i++)', LIST)
        self.assertIn('.@options$ += ":" + (.@base + .@i) + " 次";', LIST)
        self.assertIn('.@offset = select(.@options$) - 1; '
                      'if (.@offset < 0 || .@offset > .@span) close; '
                      'if (.@offset) .@tries = .@base + .@offset;', FLOW)
        cancel, *bands = BANDS.split(':')
        self.assertEqual(cancel, CANCEL)
        choices = []
        menus = [NAV, BANDS]
        for band, label in enumerate(bands, 1):
            base, span = (band - 1) * 10, 9 if band == 10 else 10
            amounts = [base + offset for offset in range(1, span + 1)]
            self.assertEqual(label, f'{amounts[0]}～{amounts[-1]}')
            choices.extend(amounts)
            menus.append(CANCEL + ''.join(f':{n} 次' for n in amounts))
        self.assertEqual(choices, list(range(1, 100)))
        self.assertEqual(LIFE.encode('gbk').decode('gbk'), LIFE)
        for enc in ('gbk', 'utf-8'):
            for menu in menus:
                self.assertLess(len(menu.encode(enc)), 255)

    def test_per_attempt_not_per_output(self):
        self.assertIn('仅按单次用量折算，不表示可批量打孔或重复交任务', RECIPE)
        self.assertIn('技能、工具和费用另计，不保证产出', RECIPE)
        self.assertIn('getarg(1) == 1 ? " 一份用料" : " 尝试 " + getarg(1) + " 次的用料"', RECIPE)
        self.assertIn('随身 / 需要，不含租赁', RECIPE)
        self.assertIn('.@qty = .@parts[.@j + 1]; .@need = max(1, .@qty * getarg(1)); '
                      '.@have = countitem(.@part);', ' '.join(RECIPE.split()))
        self.assertIn('.@qty ? "" : "（携带不耗）"', RECIPE)
        self.assertCountEqual(TABLE, POOLS[0] + POOLS[1])
        carried = set()
        for row in TABLE.values():
            self.assertEqual(len(set(row[1::2])), len(row[1::2]))
            for part, qty in zip(row[1::2], row[2::2], strict=True):
                if not qty:
                    carried.add(part)
                for tries in (1, 2, 10, 11, 90, 91, 99):
                    need = max(1, qty * tries)
                    self.assertEqual(need, qty * tries if qty else 1)
                    for have, gap in ((0, need), (need - 1, 1), (need, 0), (need + 1, 0)):
                        self.assertEqual(max(0, need - have), gap)
        self.assertEqual(carried, {7144, 11058, 7480, 7481})
        self.assertEqual(TABLE[705][2::2], [0, 200, 200])


if __name__ == '__main__':
    unittest.main()
