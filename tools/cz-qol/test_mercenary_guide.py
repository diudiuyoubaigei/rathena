#!/usr/bin/env python3
"""Actual NPC source, Renewal scrolls and skill tables; no NPC VM or character data."""
import re
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]


def read(path):
    return (ROOT / path).read_text(encoding='utf8')


GUIDE = read('npc/custom/cz/cz_companions.txt')
DESK = read('npc/other/mercenary_rent.txt').split('// Mercenary Merchant NPCs')[0]
FLOW, REPORT = GUIDE.split('OnContract:', 1)
CONFIRM = DESK.split('确认购买，付 ', 1)[1].split('!= 2) close;', 1)[1]
ITEMS = read('db/re/item_db_usable.yml')
MERC = read('db/mercenary_db.yml')


def row(table, key):
    return table.split('  - Id: ' + str(key) + '\n', 1)[1].split('\n  - Id: ', 1)[0]


class MercenaryGuide(unittest.TestCase):
    def test_guide_and_three_real_desks(self):
        (GUIDE + DESK).encode('gbk')
        self.assertIn('prontera,172,189,4', GUIDE)
        self.assertIn('我的合同与忠诚:不用了', GUIDE)
        self.assertIn('callsub S_Report, 0;', FLOW)
        self.assertIn('select("取消，留在这里:传送到招募员身边") != 2', FLOW)
        guard = FLOW.split('传送到招募员身边") != 2) close;', 1)[1].split('close2;', 1)[0]
        for check in ('.@cid != getcharid(0)', 'isdead()', 'distance(.@px, .@py, 172, 189) > 3', 'BL_NPC, "Mercenary Manager#"'):
            self.assertIn(check, guard)
        self.assertNotRegex(FLOW, r'\b(getitem|delitem|mercenary_create|mercenary_set_faith)\b|Zeny\s*=')
        for guild in ('Sword', 'Spear', 'Bow'):
            self.assertIn('Mercenary Manager#' + guild + '\t', DESK + read('npc/re/other/mercenary_rent.txt'))

    def test_self_report_and_millisecond_rounding(self):
        self.assertIn('bindatcmd "czmerc", strnpcinfo(3) + "::OnContract", 0, 100;', FLOW)
        self.assertIn('charat(.@atcmd_command$, 0) != "@"', REPORT)
        self.assertRegex(REPORT, r'if [(][.]@atcmd_numparameters[)] [{][^}]*end;\s*[}]\s*callsub S_Report, 1;')
        self.assertNotRegex(REPORT, r'getmercinfo[(][^)]*,|\b(?:attachrid|getitem|delitem|warp|mercenary_create|mercenary_set_faith|query_sql|setd|Zeny)\b')
        self.assertEqual(set(re.findall(r'getmercinfo[(]([0-9]+)[)]', REPORT)), set('02567'))
        for guild in ('SWORD', 'SPEAR', 'ARCH'):
            self.assertIn('mercenary_get_faith(' + guild + '_MERC_GUILD)', REPORT)
        self.assertIn('DIFF_TICK(td->tick, gettick())', read('src/map/mercenary.cpp'))
        self.assertIn('(max(0, getmercinfo(6)) + 999) / 1000', REPORT)
        self.assertEqual([divmod((max(0, ms) + 999) // 1000, 60) for ms in (-1, 0, 1, 59001, 60000, 60001, 1800000)],
                         [(0,0), (0,0), (0,1), (1,0), (1,0), (1,1), (30,0)])

    def test_five_actual_contracts_not_the_bear(self):
        self.assertIn('setarray .@item[0], 12182, 12172, 12162;', DESK)
        self.assertIn('.@scroll = .@item[.@type] - 10 + .@Grade;', DESK)
        self.assertIn('"Spear" ? 12172 : (.@guild$ == "Sword" ? 12162 : 12152)) + .@grade', FLOW)
        for step in ('3 阶枪兵（护卫）:2 阶剑士（挑衅）', '1 阶枪兵（解状态）:7 阶剑士（舍身回血）',
                     '.@grade = .@pick == 1 ? 3 : 2;', '.@grade = .@pick == 1 ? 1 : 7;', '.@guild$ = "Bow";'):
            self.assertIn(step, FLOW)
        for scroll, expected, skill in [(12153,6017,'MA_DOUBLE'), (12173,6027,'MER_REGAIN'), (12164,6038,'MER_PROVOKE'),
                                        (12175,6029,'ML_DEVOTION'), (12169,6043,'MER_SCAPEGOAT')]:
            self.assertIn(f'mercenary_create {expected},1800000;', row(ITEMS, scroll))
            self.assertIn('- Name: ' + skill, row(MERC, expected))
        self.assertNotIn('12630', GUIDE)
        self.assertIn('Teddy_Bear_Scroll', row(ITEMS, 12630))

    def test_costs_and_cancel_before_any_charge(self):
        for item in ('.@BaseLevel = 5 + (.@Grade * 10);', '.@ZenyCost = 7 * .@Grade * 1000;',
                     'setarray .@requires[7], 50,100,300;', '.@Grade = 10;', '.@BaseLevel = 90;',
                     '.@required = 500;', '.@spend = 400;', 'select("取消，保留金币与忠诚:'):
            self.assertIn(item, DESK)
        for token in ('mercenary_set_faith .@g, -.@spend;', 'Zeny = Zeny - .@ZenyCost;', 'getitem .@scroll, 1;'):
            self.assertEqual(DESK.count(token), 1)
            self.assertIn(token, CONFIRM)
        self.assertNotRegex(CONFIRM, r'\b(?:next|select|input|sleep|sleep2|menu)\b')
        debit = CONFIRM.index('if (.@spend) mercenary_set_faith')
        for guard in ('.@cid != getcharid(0)', 'isdead()', '.@elapsed < 0', '.@elapsed >= 60', '.@map$ != .@desk$',
                      'distance(.@x, .@y, .@dx, .@dy) > 3', '.@faith = mercenary_get_faith(.@g);',
                      'BaseLevel < .@BaseLevel', '.@faith < .@required', 'Zeny < .@ZenyCost', '!checkweight(.@scroll, 1)'):
            self.assertIn(guard, CONFIRM[:debit])
        self.assertIn('else Zeny = Zeny - .@ZenyCost;', CONFIRM[debit:])
        self.assertEqual(CONFIRM.count('getitem '), 1)

    def test_all_thirty_renewal_scroll_ids(self):
        for guild, base in zip(('Spear', 'Sword', 'Bow_'), (12182, 12172, 12162)):
            for grade in range(1, 11):
                entry = row(ITEMS, base - 10 + grade)
                self.assertIn('Type: Usable', entry)
                self.assertRegex(entry, r'mercenary_create [0-9]+,1800000;')
                self.assertIn('NoTrade: true', entry)
                self.assertIn(guild + 'Mercenary_Scroll' + str(grade), entry)


if __name__ == '__main__':
    unittest.main()
