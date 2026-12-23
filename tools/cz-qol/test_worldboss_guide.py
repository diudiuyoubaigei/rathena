#!/usr/bin/env python3
"""World-boss NPC source contracts. Does not launch a VM, game server or database."""
from pathlib import Path
import re
import unittest

ROOT = Path(__file__).resolve().parents[2]


def read(name):
    return (ROOT / name).read_text(encoding='utf8')


NPC = read('npc/custom/cz/cz_adventure.txt').split('script\tcz_worldboss\t', 1)[1].split('\n}', 1)[0]
QUERY, RUN = NPC.split('OnClock2030:', 1)
SPAWN, TEMP = RUN.split('OnTimer600000:', 1)
TIMEOUT, DEATH = TEMP.split('OnBossDead:', 1)
SCRIPT = read('src/map/script.cpp')
PARTY = read('src/map/party.cpp')


class BossGuide(unittest.TestCase):
    def test_only_attached_command_without_target(self):
        NPC.encode('gbk')
        for command, label in [('czboss', 'OnNews'), ('czbossmark', 'OnMark')]:
            self.assertIn(f'bindatcmd "{command}", strnpcinfo(3) + "::{label}", 0, 100;', QUERY)
        self.assertRegex(QUERY, r'OnMark:\s+[.]@mark = 1;\s+OnNews:')
        self.assertIn('if (!playerattached() || charat(.@atcmd_command$, 0) != "@") end;', QUERY)
        self.assertRegex(QUERY, r'if [(][.]@atcmd_numparameters[)] [{][^}]*end;\s*[}]\s*[.]@now =')
        self.assertNotRegex(QUERY, r'\b(?:attachrid|setunitdata|query_sql|getitem|delitem|warp|unitwalk|killmonster|monster|announce|sleep|setd|Zeny)\b')
        self.assertNotRegex(QUERY, r'(?m)^\s*[.][a-z_]+[$]?\s*=[^=]')
        self.assertIn('cz_boss_credit(getcharid(3), .gid)', QUERY)

    def test_one_live_position_not_the_spawn_or_user_input(self):
        guards = ['!unitexists(.gid)', 'getunittype(.gid) != BL_MOB', 'getunitdata .gid, .@d;',
                  '.@d[UMOB_HP] <= 0', '.@d[UMOB_MAXHP] <= 0', '.@d[UMOB_CLASS] != .boss_look',
                  '.@d[UMOB_MAPID] != mapname2id(.map$)', 'getmapxy(.@here$, .@x, .@y, BL_PC) != 0',
                  '.@here$ != .map$', '暂不核对贡献', 'end;\n\t}', 'if (.@mark) {',
                  'viewpoint 0, .@d[UMOB_X], .@d[UMOB_Y], 219, 0xFF9933;', 'cz_boss_credit(']
        start = 0
        for guard in guards:
            start = QUERY.index(guard, start) + len(guard)
        self.assertEqual(QUERY.count('viewpoint'), 1)
        self.assertIn('.boss_look = .@d[UMOB_CLASS];', SPAWN)
        self.assertIn('.@now >= .until', QUERY)
        self.assertIn('.@dx = .@d[UMOB_X] - .@x;', QUERY)
        self.assertIn('.@dy = .@d[UMOB_Y] - .@y;', QUERY)
        self.assertIn('就在脚下', QUERY)
        packet = read('src/map/clif.cpp').split('void clif_viewpoint(', 1)[1].split('\n}', 1)[0]
        self.assertIn('packet.id = id;', packet)
        self.assertIn('&sd, SELF', packet)
        self.assertIn('script_charid2sd(7, sd)', SCRIPT.split('BUILDIN_FUNC(viewpoint)', 1)[1].split('\n}', 1)[0])

    def test_time_health_and_ephemeral_result(self):
        self.assertIn('OnSat1500:\nOnSun1500:', SPAWN)
        self.assertIn('.until = gettimetick(2) + 3600;', SPAWN)
        self.assertEqual(SPAWN.count('.@d[UMOB_MAXHP] * 3;'), 2)
        self.assertIn('.left = 6;', SPAWN)
        self.assertIn('((.until - .@now + 59) / 60)', QUERY)
        self.assertIn('(.@d[UMOB_HP] * 100 + .@d[UMOB_MAXHP] - 1) / .@d[UMOB_MAXHP]', QUERY)
        self.assertEqual([(t+59)//60 for t in (1,60,61,3600)], [1,1,2,60])
        self.assertEqual([min(100,(hp*100+maxhp-1)//maxhp) for hp,maxhp in [(1,3000000),(1,3),(500,1000),(1000,1000)]], [1,34,50,100])
        self.assertIn('if (.last_battle$ != "") dispbottom .last_battle$;', QUERY.split('L_NoBoss:')[1])
        self.assertLess(TIMEOUT.index('.gid = 0;'), TIMEOUT.index('killmonster'))
        self.assertIn('撤退', TIMEOUT.split('.last_battle$ =')[1])
        self.assertIn('现场有贡献者', DEATH.split('.last_battle$ =')[1])
        self.assertNotIn('getitem', TIMEOUT)

    def test_contribution_is_not_a_payout_or_a_chain(self):
        direct = PARTY.split('static void cz_invasion_hit(', 1)[1].split('\n}', 1)[0]
        support = PARTY.split('void party_record_support(', 1)[1].split('\n}', 1)[0]
        predicate = SCRIPT.split('BUILDIN_FUNC(cz_boss_credit)', 1)[1].split('\n}', 1)[0]
        self.assertIn('"cz_worldboss::OnBossDead"', direct)
        for check in ('sd == ally', 'witness.direct > 0', 'DIFF_TICK(now, witness.direct) <= 30000', 'map_id2md(witness.gid) != nullptr'):
            self.assertIn(check, support)
        self.assertNotIn('witness.support', support)
        for check in ('event.gid == gid', 'event.map == sd->m', 'session_isActive(sd->fd)', 'DIFF_TICK(now, last) <= 3600000'):
            self.assertIn(check, predicate)
        self.assertIn('if (killedgid != .gid) end;', DEATH)
        self.assertLess(DEATH.index('.gid = 0;'), DEATH.index('getmapunits('))
        self.assertIn('if (!cz_boss_credit(.@aid[.@i], .@round)) continue;', DEATH)
        self.assertEqual(re.findall(r'getitem (\d+), (\d+), [.]@aid\[\.@i\];', DEATH), [('603','1'),('12210','1')])


if __name__ == '__main__':
    unittest.main()
