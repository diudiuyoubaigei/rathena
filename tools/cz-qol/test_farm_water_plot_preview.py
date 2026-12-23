#!/usr/bin/env python3
"""Offline growing-plot watering status and expected harvest range contracts."""
import json
from pathlib import Path
import re
import unittest


ROOT = Path(__file__).resolve().parents[2]
SOURCE = (ROOT / 'npc/custom/cz/cz_life.txt').read_text(encoding='utf-8')
RULES = (ROOT / 'src/common/cz_life_rules.inc').read_text(encoding='utf-8')
FARM = re.sub(r'//.*', '', SOURCE.split('::cz_farm\t', 1)[1].split('\n}', 1)[0])
ORIGINAL, PLAN = FARM.split('L_CzFarmPlan:', 1)
ENTRY, PLOTS = ORIGINAL.split('L_CzFarmPlot:', 1)
GROWING = PLOTS.split('if (@cz_plot_left[.@plot] > 0) {', 1)[1]
DISPLAY, CARE = GROWING.split('next;', 1)

GROW_MSG = 'mes "作物还在生长，还要 " + callfunc("F_CzDuration", @cz_plot_left[.@plot]) + "。";'
ADDED = DISPLAY.replace(GROW_MSG, '')
LOOKUP = ('.@crow = -1;\n'
          '\t\tfor (.@ci = 0; .@ci < .@ncrop && .@crow < 0; .@ci++)\n'
          '\t\t\tif (.@crop[.@ci * 5] == @cz_plot_crop[.@plot])\n'
          '\t\t\t\t.@crow = .@ci * 5;')
BOUNDS = ('.@clow = 0;\n'
          '\t\t.@chigh = 0;\n'
          '\t\tif (.@crow >= 0) {\n'
          '\t\t\t.@clow = .@crop[.@crow + 3];\n'
          '\t\t\t.@chigh = .@crop[.@crow + 4];\n'
          '\t\t}\n'
          '\t\tif (.@clow > 0 && .@chigh >= .@clow) {')
STATUS = 'mes "浇水状态：" + (@cz_plot_water[.@plot] ? "已浇水，不能再浇。" : "未浇水。");'
WATERED = ('mes "当前预计成熟收成 " + .@wlo + "～" + .@whi + '
           '" 件（已按每块基础收成 *13/10 向下取整，实际数量以收获时为准）。";')
RAW = ('mes "当前预计成熟收成 " + .@clow + "～" + .@chigh + '
       '" 件（未计浇水，实际数量以收获时为准）。";')
HINT = ('mes "成熟前浇一次水，每块预计变成 " + .@wlo + "～" + .@whi + '
        '" 件（每块基础收成 *13/10 向下取整）。";')
FALLBACK = 'mes "暂缺该作物资料，无法给出收成区间。";'

COLUMN = {name: int(col) for name, col in
          re.findall(r'\.@c(low|high) = \.@crop\[\.@crow \+ (\d+)\];', DISPLAY)}
WATER_TERMS = {name: (col, int(mul), int(div)) for name, col, mul, div in
               re.findall(r'\.@(wlo|whi) = \.@c(low|high) \* (\d+) / (\d+);', DISPLAY)}


def values(text, name):
    body = re.search(r'setarray \.@' + re.escape(name) + r'\[0\],\s*([^;]+);', text)[1]
    return json.loads('[' + body + ']')


CROPS = values(FARM, 'crop')
ROWS = [tuple(CROPS[i:i + 5]) for i in range(0, len(CROPS), 5)]


def lookup(item):
    """Mirror the script loop: first row whose .@crop[ci * 5] matches."""
    found = -1
    for ci, row in enumerate(ROWS):
        if found >= 0:
            break
        if row[0] == item:
            found = ci * 5
    return found


def guarded_bounds(row):
    """Mirror the script's safe row read: no .@crop[.@crow + ...] before the guard."""
    crow = lookup(row[0])
    clow = 0
    chigh = 0
    if crow >= 0:
        clow = row[COLUMN['low']]
        chigh = row[COLUMN['high']]
    return (clow, chigh) if clow > 0 and chigh >= clow else (0, 0)


def expected_messages(row, watered):
    low = row[COLUMN['low']]
    high = row[COLUMN['high']]
    wlo = low * WATER_TERMS['wlo'][1] // WATER_TERMS['wlo'][2]
    whi = high * WATER_TERMS['whi'][1] // WATER_TERMS['whi'][2]
    if watered:
        return ['浇水状态：已浇水，不能再浇。',
                f'当前预计成熟收成 {wlo}～{whi} 件（已按每块基础收成 *13/10 向下取整，实际数量以收获时为准）。']
    return ['浇水状态：未浇水。',
            f'当前预计成熟收成 {low}～{high} 件（未计浇水，实际数量以收获时为准）。',
            f'成熟前浇一次水，每块预计变成 {wlo}～{whi} 件（每块基础收成 *13/10 向下取整）。']


class FarmWaterPlotPreview(unittest.TestCase):
    def test_growth_branch_copy_gbk_and_display_before_menu(self):
        self.assertEqual(FARM.encode('gbk').decode('gbk'), FARM)
        self.assertEqual(DISPLAY.encode('gbk').decode('gbk'), DISPLAY)
        for token in (GROW_MSG, LOOKUP, STATUS, BOUNDS, WATERED, RAW, HINT, FALLBACK):
            self.assertIn(token, DISPLAY)
        positions = [DISPLAY.index(token) for token in
                     (GROW_MSG, LOOKUP, STATUS, BOUNDS, WATERED, RAW, HINT, FALLBACK)]
        self.assertEqual(positions, sorted(positions))
        self.assertNotIn('固定收成', DISPLAY)
        self.assertNotIn('select(', ADDED)
        self.assertNotIn('cz_farm_', ADDED)
        self.assertNotIn('确认浇水', FARM)
        self.assertNotRegex(ADDED, r'\b(?:callfunc|callsub|select|getitem|delitem|setd|query_sql|rand|getd)\b')
        self.assertNotRegex(ADDED, r'@cz_plot_\w+\s*\[[^\]]*\]\s*(?:[+\-*/%]?=|\+\+|--)')
        code = re.sub(r'"[^"]*"|\.@\w+\$?', '', ADDED)
        allowed = {'mes', 'for', 'if', 'else', 'cz_plot_crop', 'cz_plot_water'}
        self.assertFalse(set(re.findall(r'[A-Za-z_]\w*', code)) - allowed)

    def test_crop_lookup_and_bound_guard_are_safe(self):
        self.assertIn(LOOKUP, DISPLAY)
        self.assertIn(BOUNDS, DISPLAY)
        self.assertEqual(COLUMN, {'low': 3, 'high': 4})
        self.assertEqual(WATER_TERMS, {'wlo': ('low', 13, 10), 'whi': ('high', 13, 10)})
        self.assertEqual(len(ROWS), 9)
        generated = RULES.split('Crop crops[] = {')[1].split('};')[0]
        self.assertEqual(CROPS, list(map(int, re.findall(r'\d+', generated))))
        items = [row[0] for row in ROWS]
        self.assertEqual(len(set(items)), 9)
        for index, row in enumerate(ROWS):
            with self.subTest(item=row[0]):
                self.assertEqual(lookup(row[0]), index * 5)
                self.assertEqual(guarded_bounds(row), (row[COLUMN['low']], row[COLUMN['high']]))
        for missing in (0, 1, 9999, max(items) + 1):
            with self.subTest(missing=missing):
                self.assertEqual(lookup(missing), -1)
                self.assertEqual(guarded_bounds((missing, 0, 1, 10, 20)), (0, 0))
        for bad in ((9999, 0, 1, 0, 10), (9999, 0, 1, -1, 10), (9999, 0, 1, 10, 9)):
            with self.subTest(bad=bad):
                self.assertEqual(guarded_bounds(bad), (0, 0))
        self.assertLess(DISPLAY.index('if (.@crow >= 0) {'), DISPLAY.index('.@crop[.@crow + 3]'))

    def test_nine_crops_unwatered_and_watered_preview_bounds(self):
        server = (ROOT / 'src/char/cz_life.hpp').read_text(encoding='utf-8')
        self.assertRegex(server, r'if \(state\.watered\)\s*first\.amount = first\.amount \* 13 / 10;')
        self.assertEqual(WATER_TERMS, {'wlo': ('low', 13, 10), 'whi': ('high', 13, 10)})
        self.assertEqual(len(ROWS), 9)
        by_item = {}
        for row in ROWS:
            item, _, _, low, high = row
            with self.subTest(item=item):
                self.assertNotIn(item, by_item)
                by_item[item] = row
                self.assertGreater(low, 0)
                self.assertGreater(high, low)
                possible = [base * 13 // 10 for base in range(low, high + 1)]
                wlo = low * WATER_TERMS['wlo'][1] // WATER_TERMS['wlo'][2]
                whi = high * WATER_TERMS['whi'][1] // WATER_TERMS['whi'][2]
                self.assertEqual((wlo, whi), (min(possible), max(possible)))
                self.assertEqual((wlo, whi), (low * 13 // 10, high * 13 // 10))
                self.assertLess(wlo, whi)
                for watered in (False, True):
                    with self.subTest(item=item, watered=watered):
                        msgs = expected_messages(row, watered)
                        status, *amounts = msgs
                        self.assertEqual(status, '浇水状态：已浇水，不能再浇。' if watered else '浇水状态：未浇水。')
                        if watered:
                            self.assertEqual(amounts, [f'当前预计成熟收成 {wlo}～{whi} 件'
                                                       '（已按每块基础收成 *13/10 向下取整，实际数量以收获时为准）。'])
                            self.assertNotIn('成熟前浇一次水', ''.join(msgs))
                        else:
                            self.assertEqual(amounts[0], f'当前预计成熟收成 {low}～{high} 件'
                                                         '（未计浇水，实际数量以收获时为准）。')
                            self.assertEqual(amounts[1], f'成熟前浇一次水，每块预计变成 {wlo}～{whi} 件'
                                                         '（每块基础收成 *13/10 向下取整）。')
                        for message in msgs:
                            for amount in re.findall(r'\d+(?:～\d+)? 件', message):
                                self.assertIn('～', amount)
                            self.assertNotRegex(message, r'固定收成|会得到 \d+')
        # Concrete examples across the crop table.
        self.assertEqual(expected_messages(by_item[515], False)[1:],
                         ['当前预计成熟收成 6～10 件（未计浇水，实际数量以收获时为准）。',
                          '成熟前浇一次水，每块预计变成 7～13 件（每块基础收成 *13/10 向下取整）。'])
        self.assertEqual(expected_messages(by_item[515], True)[1],
                         '当前预计成熟收成 7～13 件（已按每块基础收成 *13/10 向下取整，实际数量以收获时为准）。')
        self.assertEqual(expected_messages(by_item[535], True)[1],
                         '当前预计成熟收成 6～11 件（已按每块基础收成 *13/10 向下取整，实际数量以收获时为准）。')
        self.assertEqual(expected_messages(by_item[514], True)[1],
                         '当前预计成熟收成 5～10 件（已按每块基础收成 *13/10 向下取整，实际数量以收获时为准）。')
        self.assertEqual(expected_messages(by_item[582], True)[1],
                         '当前预计成熟收成 5～9 件（已按每块基础收成 *13/10 向下取整，实际数量以收获时为准）。')

    def test_missing_crop_row_degrades_without_speculation(self):
        self.assertIn(FALLBACK, DISPLAY)
        self.assertEqual(FALLBACK, 'mes "暂缺该作物资料，无法给出收成区间。";')
        for watered in (False, True):
            with self.subTest(watered=watered):
                status = '浇水状态：已浇水，不能再浇。' if watered else '浇水状态：未浇水。'
                msgs = [status, '暂缺该作物资料，无法给出收成区间。']
                for message in msgs:
                    self.assertNotIn('～', message)
                    self.assertNotRegex(message, r'\d|预计|变成|固定收成')
        self.assertIn(STATUS, DISPLAY)
        self.assertLess(DISPLAY.index(STATUS), DISPLAY.index(FALLBACK))
        self.assertNotIn('getitemname', ADDED)

    def test_care_flow_confirmation_once_free_and_menu_preserved(self):
        self.assertIn('if (@cz_plot_left[.@plot] > 0) {', PLOTS)
        self.assertIn(GROW_MSG, DISPLAY)
        self.assertLess(DISPLAY.index(GROW_MSG), DISPLAY.index(STATUS))
        self.assertTrue(CARE.lstrip().startswith('.@care = 0;'))
        water_menu = ('\t\t.@care = 0;\n'
                      '\t\tif (@cz_plot_water[.@plot]) {\n'
                      '\t\t\tif (select("铲掉:返回") != 1) goto L_CzFarmPlot;\n'
                      '\t\t\t.@care = 2;\n'
                      '\t\t} else {\n'
                      '\t\t\t.@care = select("浇水:铲掉:返回");\n'
                      '\t\t\tif (.@care == 3) goto L_CzFarmPlot;\n'
                      '\t\t}')
        self.assertIn(water_menu, CARE)
        uproot_confirm = ('\t\tif (.@care == 2) {\n'
                          '\t\t\tmes "真的要铲掉吗？种子钱不退哦。";\n'
                          '\t\t\tnext;\n'
                          '\t\t\tif (select("确认铲除:保留作物") != 1) close;\n'
                          '\t\t}')
        self.assertIn(uproot_confirm, CARE)
        self.assertIn('\t\tif (.@care) {\n'
                      '\t\t\t.@rc = cz_farm_care(.@plot, .@care == 1 ? 1 : 2);', CARE)
        self.assertEqual(FARM.count('cz_farm_care('), 1)
        self.assertEqual(FARM.count('cz_farm_start('), 1)
        self.assertEqual(FARM.count('cz_farm_claim('), 1)
        self.assertEqual(re.findall(r'\bcz_farm_(\w+)\(', FARM),
                         ['status', 'harvest', 'start', 'care', 'claim'])
        self.assertEqual(FARM.count('select("浇水:铲掉:返回")'), 1)
        self.assertEqual(FARM.count('select("铲掉:返回")'), 1)
        self.assertEqual(FARM.count('select("确认铲除:保留作物")'), 1)
        self.assertEqual(CARE.count('select('), 3)
        self.assertNotIn('Zeny', GROWING)
        self.assertNotIn('cz_farm_start', GROWING)
        self.assertEqual(GROWING.count('cz_farm_care('), 1)
        self.assertNotRegex(FARM, r'Zeny\s*(?:[+\-*/%]?=(?!=)|\+\+|--)')
        self.assertNotRegex(FARM, r'\b(?:setd|query_sql|getitem|delitem|input|rand|getd)\b')


if __name__ == '__main__':
    unittest.main()
