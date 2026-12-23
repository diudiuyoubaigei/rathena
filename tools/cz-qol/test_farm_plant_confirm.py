#!/usr/bin/env python3
"""Offline farm sowing preview/confirmation contracts; no NPC VM or live data."""
import json
from pathlib import Path
import re
import unittest


ROOT = Path(__file__).resolve().parents[2]
SOURCE = (ROOT / 'npc/custom/cz/cz_life.txt').read_text(encoding='utf-8')
RULES = (ROOT / 'src/common/cz_life_rules.inc').read_text(encoding='utf-8')
FARM = re.sub(r'//.*', '', SOURCE.split('::cz_farm\t', 1)[1].split('\n}', 1)[0])
ORIGINAL, PLAN = FARM.split('L_CzFarmPlan:')
ENTRY, PLOTS = ORIGINAL.split('L_CzFarmPlot:')
REFRESH = 'callsub S_CzFarmStatus, .@aid, .@cid;'
CONFIRM = 'if (select("不种了:确认扣费，只种这一块") != 2) close;'
START = '.@rc = cz_farm_start(.@plot, .@k + 1);'
PLOT_SELECT = '.@plot = select("1 号地:2 号地:3 号地:走了");'
CARRY, MANUAL = PLOTS.split(PLOT_SELECT)
MANUAL_PLANT = MANUAL.split('if (!@cz_plot_crop[.@plot]) {', 1)[1].split(START, 1)[0]
SEED_BLOCK = MANUAL_PLANT.split('if (.@k >= .@ncrop) close;', 1)


def values(text, name):
    body = re.search(r'setarray \.@' + re.escape(name) + r'\[0\],\s*([^;]+);', text)[1]
    return json.loads('[' + body + ']')


class FarmPlantConfirm(unittest.TestCase):
    def test_branch_contract_single_start_and_gbk_roundtrip(self):
        self.assertEqual(FARM.encode('gbk').decode('gbk'), FARM)
        self.assertIn('prontera,164,185,4\tscript\t农场管理员::cz_farm', SOURCE)
        self.assertTrue(CARRY.lstrip().startswith('if (.@carry) {'))
        self.assertEqual(FARM.count('.@carry = '), 1)
        self.assertEqual(FARM.count('cz_farm_start('), 1)
        self.assertEqual(FARM.count(START), 1)
        self.assertEqual(re.findall(r'cz_farm_start\(([^)]*)\)', FARM), ['.@plot, .@k + 1'])
        self.assertEqual(re.findall(r'\bcz_farm_(\w+)\(', FARM), ['status', 'harvest', 'start', 'care', 'claim'])
        self.assertEqual(PLOTS.count(PLOT_SELECT), 1)
        self.assertEqual(FARM.count(CONFIRM), 2)
        self.assertEqual(CARRY.count(CONFIRM), 1)
        self.assertEqual(SEED_BLOCK[1].count(CONFIRM), 1)

    def test_carry_path_keeps_original_validation_and_gets_balance_preview(self):
        carry_before = CARRY.split(CONFIRM)[0]
        carry_check = CARRY.split(CONFIRM)[1]
        before, menu, preview = carry_before.split(REFRESH)
        for token in ('.@k = .@seed;', '.@k < 0 || .@k >= .@ncrop || .@row != .@k * 5',
                      '.@price = .@crop[.@row + 1];', '.@hours = .@crop[.@row + 2];',
                      '.@carry != .@crop[.@row] || .@price <= 0 || .@hours <= 0'):
            self.assertIn(token, before)
        self.assertRegex(menu, r'for \(\.@i = 1; \.@i <= 3; \.@i\+\+\) \{\s*'
                              r'if \(@cz_plot_crop\[\.@i\] \|\| @cz_plot_due\[\.@i\]\) continue;\s*'
                              r'\.@lots\[\.@free\] = \.@i;\s*\.@free\+\+;\s*\.@lots\$ \+= \.@i \+ " 号地:";')
        self.assertIn('if (!.@free) {', menu)
        self.assertIn('现在没有空地，未播种、未扣款。', menu)
        self.assertIn('if (@cz_plot_crop[.@plot] || @cz_plot_due[.@plot]) goto L_CzFarmStale;', preview)
        for token in ('.@wallet = Zeny;', '只种 " + .@plot', 'getitemname(.@carry) + "种子，" + .@hours',
                      '单块种子费 " + .@price', '当前余额 " + .@wallet',
                      'if (.@wallet >= .@price)', '办理后余款 " + (.@wallet - .@price)',
                      '办理后缺口 " + (.@price - .@wallet)'):
            self.assertIn(token, preview)
        self.assertRegex(preview, r'if \(\.@wallet < \.@price\) \{[^}]*种子钱不够，未播种、未扣款。[^}]*close;\s*\}\s*$')
        self.assertTrue(carry_check.lstrip().startswith(REFRESH))
        for guard in ('@cz_plot_crop[.@plot]', '@cz_plot_due[.@plot]', 'Zeny != .@wallet', 'Zeny < .@price',
                      '.@k != .@seed', '.@crop[.@k * 5] != .@carry', '.@crop[.@k * 5 + 1] != .@price',
                      '.@crop[.@k * 5 + 2] != .@hours'):
            self.assertIn(guard, carry_check)
        self.assertTrue(carry_check.rstrip().endswith('goto L_CzFarmStale;\n\t} else {'))

    def test_manual_plant_shows_identical_preview_before_confirmation(self):
        self.assertEqual(len(SEED_BLOCK), 2)
        seed_tail = SEED_BLOCK[1]
        before, after = seed_tail.split(CONFIRM)
        tokens = [
            '.@price = .@crop[.@k * 5 + 1];',
            '.@hours = .@crop[.@k * 5 + 2];',
            '.@cropid = .@crop[.@k * 5];',
            'if (.@cropid <= 0 || .@price <= 0 || .@hours <= 0) goto L_CzFarmStale;',
            'clear;',
            REFRESH,
            'if (@cz_plot_crop[.@plot] || @cz_plot_due[.@plot]) goto L_CzFarmStale;',
            '.@wallet = Zeny;',
            'mes "[农场管理员] 只种 " + .@plot + " 号地。";',
            'mes getitemname(.@cropid) + "种子，" + .@hours + " 小时成熟。";',
            'mes "单块种子费 " + .@price + " Zeny，当前余额 " + .@wallet + " Zeny。";',
            'if (.@wallet >= .@price)',
            'mes "办理后余款 " + (.@wallet - .@price) + " Zeny。";',
            'else',
            'mes "办理后缺口 " + (.@price - .@wallet) + " Zeny。";',
            'if (.@wallet < .@price) {',
            'mes "种子钱不够，未播种、未扣款。";',
            'close;',
        ]
        positions = [before.index(token) for token in tokens]
        self.assertEqual(positions, sorted(positions))
        self.assertTrue(before.rstrip().endswith('}'))
        self.assertNotIn('cz_farm_start(', before)
        self.assertNotIn('cz_farm_start(', after)
        self.assertEqual(before.count(REFRESH), 1)
        self.assertTrue(after.lstrip().startswith(REFRESH))
        self.assertLess(PLOTS.rfind(CONFIRM), PLOTS.index(START))
        self.assertIn('不种了:', CONFIRM)
        self.assertIn('!= 2) close;', CONFIRM)

    def test_manual_post_confirm_revalidates_person_plot_crop_price_hours_zeny_status(self):
        status = ENTRY.split('L_CzFarmOpen:')[0]
        self.assertRegex(status, r'S_CzFarmStatus:\s*if \(playerattached\(\) != getarg\(0\) \|\| '
                                 r'!isloggedin\(getarg\(0\), getarg\(1\)\)\) end;')
        self.assertRegex(status, r'\.@status = cz_farm_status\(0\);\s*if \(\.@status <= 0\) \{'
                                 r'[^}]*\.@status == -3[^}]*close;\s*\}\s*return;')
        after = SEED_BLOCK[1].split(CONFIRM)[1]
        self.assertEqual(after.count(REFRESH), 1)
        guards = ['@cz_plot_crop[.@plot]', '@cz_plot_due[.@plot]', 'Zeny != .@wallet', 'Zeny < .@price',
                  '.@k < 0', '.@k >= .@ncrop', '.@crop[.@k * 5] != .@cropid',
                  '.@crop[.@k * 5 + 1] != .@price', '.@crop[.@k * 5 + 2] != .@hours', 'goto L_CzFarmStale;']
        positions = [after.index(token) for token in guards]
        self.assertEqual(positions, sorted(positions))
        self.assertRegex(PLOTS, r'L_CzFarmStale:\s*mes "[^"\n]*未扣款。";\s*close;\s*$')
        self.assertEqual(re.findall(r'case (-?\d+):', PLOTS), ['1', '-2', '-3', '-4'])

    def test_crop_table_unchanged_and_balance_or_gap_covers_wallet_boundaries(self):
        crops = values(ENTRY, 'crop')
        generated = RULES.split('Crop crops[] = {')[1].split('};')[0]
        self.assertEqual(crops, list(map(int, re.findall(r'\d+', generated))))
        self.assertEqual(len(crops), 9 * 5)
        self.assertEqual(FARM.count('办理后余款'), 2)
        self.assertEqual(FARM.count('办理后缺口'), 2)
        self.assertEqual(FARM.count('(.@wallet - .@price)'), 2)
        self.assertEqual(FARM.count('(.@price - .@wallet)'), 2)
        for row in range(0, len(crops), 5):
            item, price, hours, _, _ = crops[row:row + 5]
            self.assertGreater(item, 0)
            self.assertGreater(price, 0)
            self.assertGreater(hours, 0)
            for wallet, expected in ((0, (False, price)), (price - 1, (False, 1)),
                                     (price, (True, 0)), (price + 1, (True, 1))):
                enough = wallet >= price
                shown = wallet - price if enough else price - wallet
                self.assertEqual((enough, shown), expected)
                self.assertEqual(shown, abs(wallet - price))

    def test_plan_and_nonempty_flows_keep_their_limits(self):
        for token in ('没有空地，仍可选种查表。', 'if (.@empty) .@n = select(.@sizes$ + .@more$);',
                      '.@n >= 1 && .@n <= .@empty', '.@carry = .@crop[.@row];',
                      '带入" + getitemname(.@crop[.@row]) + "，选一块空地'):
            self.assertIn(token, PLAN)
        self.assertNotRegex(PLOTS, r'\.@(?:n|total)\b')
        self.assertNotRegex(PLAN, r'\bcz_farm_start\(|\bgetitem\b|\bdelitem\b|Zeny\s*[-+*/]?=')
        for token in ('if (@cz_plot_left[.@plot] > 0) {', 'cz_farm_care(.@plot, .@care == 1 ? 1 : 2);',
                      'cz_farm_claim(.@plot);', 'if (.@plot == 4) close;',
                      'if (@cz_plot_crop[.@plot] || @cz_plot_due[.@plot]) goto L_CzFarmStale;'):
            self.assertIn(token, PLOTS)
        self.assertEqual(FARM.count('cz_farm_start('), 1)
        self.assertLess(PLOTS.index(START), PLOTS.index('if (@cz_plot_left[.@plot] > 0) {'))

    def test_no_new_writes_grants_or_menu_shortcuts(self):
        self.assertNotRegex(FARM, r'Zeny\s*(?:[+*/%-]?=(?!=)|\+\+|--)')
        self.assertNotRegex(FARM, r'\b(?:setd|query_sql|getitem|delitem|input|rand|getd)\b')
        self.assertIn('for (.@i = 0; .@i < .@ncrop; .@i++)', MANUAL_PLANT)
        self.assertIn('.@k = select(.@menu$ + "不种了") - 1;', MANUAL_PLANT)
        self.assertIn('if (.@k >= .@ncrop) close;', MANUAL_PLANT)
        self.assertIn('.@menu$ += getitemname(.@crop[.@i * 5]) + "（" + .@crop[.@i * 5 + 1] + " Zeny，" + .@crop[.@i * 5 + 2] + " 小时）:";', MANUAL_PLANT)
        self.assertIn('if (!@cz_plot_crop[.@plot]) {', MANUAL)
        self.assertIn('if (!.@carry) {', MANUAL_PLANT)
        self.assertIn('if (.@cropid <= 0 || .@price <= 0 || .@hours <= 0) goto L_CzFarmStale;', MANUAL_PLANT)
        self.assertNotIn('cz_farm_start(', MANUAL.split(START, 1)[0])


if __name__ == '__main__':
    unittest.main()
