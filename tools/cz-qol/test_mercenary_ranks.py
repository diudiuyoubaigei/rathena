#!/usr/bin/env python3
"""Offline rank previews vs. the actual hiring desk; no NPC VM or player data."""
import re
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
SOURCE = (ROOT / 'npc/custom/cz/cz_companions.txt').read_text(encoding='utf-8')
DESK = (ROOT / 'npc/other/mercenary_rent.txt').read_text(encoding='utf-8').split('// Mercenary Merchant NPCs')[0]
FLOW = re.sub(r'//.*', '', SOURCE.split('OnInit:')[0])
ENTRY, BROWSE = FLOW.split('L_Guild:')
GUILD, RANK = BROWSE.split('L_Rank:')
DETAIL, ROUTE = RANK.split('if (getmapxy(')


def array(source, name, start=0):
    values = source.split(f'setarray .@{name}[{start}],', 1)[1].split(';', 1)[0]
    return [v.strip() for v in values.split(',')]


class MercenaryRanks(unittest.TestCase):
    def test_append_only_and_menu_budget(self):
        self.assertEqual(SOURCE.encode('gbk').decode('gbk'), SOURCE)
        menus = re.findall(r'select\("([^"\n]+)"\)', FLOW)
        picker = 'select(.@menu$ + "重查:返回全部阶级")'
        self.assertEqual(FLOW.count(picker), 1)
        self.assertEqual(len(menus), FLOW.replace(picker, '').count('select('))
        self.assertEqual(menus[0], '承伤（护卫或挑衅）:输出（弓手二连矢）:治疗与救护（解状态或舍身）:我的合同与忠诚:不用了:按公会查全部阶级')
        for menu in menus:
            for enc in ('gbk', 'utf-8'):
                self.assertLess(len(menu.encode(enc)), 255)
        self.assertRegex(ENTRY, r'case 4:[^}]+callsub S_Report, 0;[^}]+close;\s*case 6:\s*\.@browse = 1;\s*break;\s*default:\s*close;')
        self.assertEqual(ENTRY.count('.@browse'), 1)

    def test_guild_faith_and_scroll_mapping_match_manager(self):
        labels = [s.strip('"') + '公会' for s in array(DESK, 'label$')]
        self.assertEqual(re.search(r'select\("([^"]+)"\)', GUILD)[1].split(':'), labels + ['离开'])
        self.assertIn('if (.@pick < 1 || .@pick > 3) close;', GUILD)
        a, b, c = array(DESK, 'name$')
        self.assertIn(f'.@guild$ = .@pick == 1 ? {a} : (.@pick == 2 ? {b} : {c});', GUILD)
        for var, fields in [('label$', array(DESK, 'label$')), ('g', array(DESK, 'guild'))]:
            x, y, z = fields
            self.assertIn(f'.@{var} = .@guild$ == {a} ? {x} : (.@guild$ == {b} ? {y} : {z});', GUILD)
        self.assertIn('.@scroll = .@item[.@type] - 10 + .@Grade;', DESK)
        x, y, z = [int(item) - 10 for item in array(DESK, 'item')]
        self.assertIn(f'.@id = (.@guild$ == {a} ? {x} : (.@guild$ == {b} ? {y} : {z})) + .@grade;', DETAIL)

    def test_all_ten_ranks_including_lower_level_for_exchange(self):
        options = re.search(r'\.@grade = select\("([^"]+)"\);', DETAIL)[1].split(':')
        self.assertEqual(options, [f'{i} 阶' for i in range(1, 10)] + ['10 阶（忠诚兑换）', '换公会', '离开', '按当前条件挑阶级'])
        self.assertIn('if (.@grade == 11) goto L_Guild;', DETAIL)
        self.assertIn('if (.@grade < 1 || .@grade > 10) close;', DETAIL)
        normal, exchange = DESK.split('case 4:', 1)
        self.assertIn('.@BaseLevel = 5 + (.@Grade * 10);', normal)
        self.assertIn('.@ZenyCost = 7 * .@Grade * 1000;', normal)
        for token in ('.@Grade = 10;', '.@BaseLevel = 90;', '.@required = 500;', '.@spend = 400;'):
            self.assertIn(token, exchange)
        self.assertEqual(array(GUILD, 'requires', 7), array(normal, 'requires', 7) + ['500'])
        self.assertIn('.@required = .@requires[.@grade];', DETAIL)
        self.assertIn('.@level = .@grade == 10 ? 90 : 5 + 10 * .@grade;', DETAIL)
        self.assertIn('.@price = .@grade == 10 ? 0 : 7000 * .@grade;', DETAIL)
        self.assertRegex(DETAIL, r'if \(\.@grade == 10\)\s*mes "兑换扣 400 忠诚，不收金币。";\s*else\s*mes [^;]+不扣忠诚。')
        self.assertRegex(ROUTE, r'if \(\.@grade == 10\)\s*mes "选「十阶忠诚兑换」[^;]+;\s*else\s*mes "选「购买合同卷轴」[^;]+\.@grade')

    def test_fresh_self_only_preview_and_back_without_travel(self):
        preview = DETAIL.split('if (.@grade < 1 || .@grade > 10) close;')[1]
        for part in ('.@faith = mercenary_get_faith(.@g);', 'BaseLevel + " / " + .@level',
                     '.@faith + (.@required ? " / " + .@required', 'countitem(.@id)', 'getmercinfo(0)',
                     'checkweight(.@id, 1)', '(.@level - BaseLevel)', '(.@required - .@faith)', '(.@price - Zeny)'):
            self.assertIn(part, preview)
        self.assertIn('if (.@browse) { .@pick = select("返回换阶比较:请带路（再确认）:离开"); clear; '
                      'if (.@pick == 1) goto L_Rank; if (.@pick != 2) close; }', ' '.join(preview.split()))
        self.assertNotRegex(FLOW, r'\b(?:attachrid|query_sql|setd|getitem|delitem|mercenary_create|mercenary_set_faith|atcommand|donpcevent)\b|Zeny\s*[-+*/]?=')

    def test_only_original_confirmed_guarded_warp(self):
        confirm, guard = ROUTE.split('if (select("取消，留在这里:传送到招募员身边") != 2) close;')
        target = 'BL_NPC, "Mercenary Manager#" + .@guild$) != 0'
        self.assertIn(target, confirm)
        for check in ('.@cid != getcharid(0)', 'isdead()', 'getmapxy(.@here$, .@px, .@py, BL_PC)',
                      '.@here$ != "prontera"', 'distance(.@px, .@py, 172, 189) > 3', target):
            self.assertIn(check, guard.split('close2;')[0])
        self.assertNotRegex(guard, r'\b(?:next|select|input|sleep2?|menu)\b')
        self.assertTrue(' '.join(guard.split()).endswith('close; } close2; warp .@map$, .@x, .@y - 1; end;'))
        self.assertEqual(FLOW.count('warp '), 1)


if __name__ == '__main__':
    unittest.main()
