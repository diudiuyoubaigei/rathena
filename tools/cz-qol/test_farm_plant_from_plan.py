#!/usr/bin/env python3
"""Offline farm dialogue contracts and menu boundaries; no NPC VM or server."""
from pathlib import Path
import re
import unittest


ROOT = Path(__file__).resolve().parents[2]
SOURCE = (ROOT / 'npc/custom/cz/cz_life.txt').read_text(encoding='utf-8')
FARM = re.sub(r'//.*', '', SOURCE.split('::cz_farm\t', 1)[1].split('\n}', 1)[0])
ENTRY, PLOTS = FARM.split('L_CzFarmPlot:')
PLOTS, PLAN = PLOTS.split('L_CzFarmPlan:')
REFRESH = 'callsub S_CzFarmStatus, .@aid, .@cid;'
CONFIRM = 'if (select("不种了:确认扣费，只种这一块") != 2) close;'
CARRY, MANUAL = PLOTS.split('.@plot = select("1 号地:2 号地:3 号地:走了");')
ASK, CHECK = CARRY.split(CONFIRM)
START = '.@rc = cz_farm_start(.@plot, .@k + 1);'


class PlantFromPlan(unittest.TestCase):
    def test_only_explicit_fourth_choice_after_estimate_carries_the_item(self):
        self.assertEqual(FARM.encode('gbk').decode('gbk'), FARM)
        self.assertIn('.@more$ = "换种查看:返回逐块操作:离开";', PLAN)
        self.assertIn('if (.@empty) .@n = select(.@sizes$ + .@more$);', PLAN)
        self.assertRegex(PLAN, r'if \(\.@n >= 1 && \.@n <= \.@empty\) \{[^}]*'
                         r'\.@nav = select\(\.@more\$ \+ ":带入" \+ getitemname\(\.@crop\[\.@row\]\) \+ "，选一块空地"\);\s*'
                         r'if \(\.@nav == 4\) \{\s*\.@carry = \.@crop\[\.@row\];\s*'
                         r'if \(\.@carry <= 0\) close;\s*clear;\s*goto L_CzFarmPlot;\s*\}\s*'
                         r'\} else if \(!\.@empty\) \{\s*\.@nav = select\(\.@more\$\);')
        self.assertEqual(FARM.count('.@carry = '), 1)
        self.assertTrue(CARRY.lstrip().startswith('if (.@carry) {'))
        self.assertNotRegex(PLOTS, r'\.@(?:n|total)\b')

    def test_refresh_identity_and_refusals_stop_dialogue(self):
        status, opening = ENTRY.split('L_CzFarmOpen:')
        self.assertIn('.@aid = playerattached();', opening)
        self.assertIn('.@cid = getcharid(0);', opening)
        self.assertLess(opening.index(REFRESH), opening.index('select('))
        self.assertRegex(status, r'S_CzFarmStatus:\s*if \(playerattached\(\) != getarg\(0\) \|\| '
                         r'!isloggedin\(getarg\(0\), getarg\(1\)\)\) end;')
        self.assertRegex(status, r'\.@status = cz_farm_status\(0\);\s*if \(\.@status <= 0\) \{'
                         r'[^}]*\.@status == -3[^}]*close;\s*\}\s*return;')
        self.assertRegex(PLOTS, r'L_CzFarmStale:\s*mes "[^"\n]*未扣款。";\s*close;\s*$')

    def test_sparse_empty_plot_menu_and_cancel(self):
        before, menu, preview = ASK.split(REFRESH)
        self.assertIn('.@k = .@seed;', before)
        self.assertIn('.@k < 0 || .@k >= .@ncrop || .@row != .@k * 5', before)
        self.assertIn('.@carry != .@crop[.@row] || .@price <= 0 || .@hours <= 0', before)
        self.assertRegex(menu, r'for \(\.@i = 1; \.@i <= 3; \.@i\+\+\) \{\s*'
                         r'if \(@cz_plot_crop\[\.@i\] \|\| @cz_plot_due\[\.@i\]\) continue;\s*'
                         r'\.@lots\[\.@free\] = \.@i;\s*\.@free\+\+;\s*\.@lots\$ \+= \.@i \+ " 号地:";')
        self.assertRegex(menu, r'if \(!\.@free\) \{[^}]*close;\s*\}[^}]*'
                         r'\.@pick = select\(\.@lots\$ \+ "不种了"\) - 1;\s*'
                         r'if \(\.@pick < 0 \|\| \.@pick >= \.@free\) close;\s*'
                         r'\.@plot = \.@lots\[\.@pick\];\s*if \(\.@plot < 1 \|\| \.@plot > 3\) close;')
        self.assertIn('if (@cz_plot_crop[.@plot] || @cz_plot_due[.@plot]) goto L_CzFarmStale;', preview)
        for mask in range(8):
            lots = [i for i in range(1, 4) if mask & (1 << (i - 1))]
            menu = ''.join(f'{i} 号地:' for i in lots) + '不种了'
            self.assertLess(len(menu.encode('gbk')), 255)
            for choice, label in enumerate(menu.split(':'), 1):
                pick = choice - 1
                self.assertEqual(lots[pick] if pick < len(lots) else None,
                                 None if label == '不种了' else int(label[0]))

    def test_cancel_first_and_revalidate_before_only_single_start(self):
        for token in ('.@price = .@crop[.@row + 1];', '.@hours = .@crop[.@row + 2];',
                      '.@wallet = Zeny;', '只种 " + .@plot', 'getitemname(.@carry) + "种子，" + .@hours',
                      '单块种子费 " + .@price', '当前余额 " + .@wallet'):
            self.assertIn(token, ASK)
        self.assertRegex(ASK, r'if \(\.@wallet < \.@price\) \{[^}]*close;\s*\}\s*$')
        self.assertTrue(CHECK.lstrip().startswith(REFRESH))
        for guard in ('@cz_plot_crop[.@plot]', '@cz_plot_due[.@plot]', 'Zeny != .@wallet', 'Zeny < .@price',
                      '.@k != .@seed', '.@crop[.@k * 5] != .@carry', '.@crop[.@k * 5 + 1] != .@price',
                      '.@crop[.@k * 5 + 2] != .@hours'):
            self.assertIn(guard, CHECK)
        self.assertTrue(CHECK.rstrip().endswith('goto L_CzFarmStale;\n\t} else {'))
        self.assertEqual(FARM.count('cz_farm_start('), 1)
        original, result = MANUAL.split(START)
        self.assertRegex(original, r'if \(!@cz_plot_crop\[\.@plot\]\) \{\s*if \(!\.@carry\) \{[^}]*'
                         r'\.@k = select\(\.@menu\$ \+ "不种了"\) - 1;\s*if \(\.@k >= \.@ncrop\) close;[\s\S]*\}\s*$')
        self.assertEqual(re.findall(r'case (-?\d+):', result), ['1', '-2', '-3', '-4'])
        self.assertNotRegex(FARM, r'Zeny\s*(?:[+*/%-]?=(?!=)|\+\+|--)|\b(?:setd|query_sql|getitem|delitem)\b')


if __name__ == '__main__':
    unittest.main()
