#!/usr/bin/env python3
"""Offline world-boss attendance contracts; no script VM, server or accounts."""
import re
import unittest

if __package__:
    from .test_worldboss_guide import DEATH, NPC, QUERY, SCRIPT, SPAWN, TIMEOUT, read
else:
    from test_worldboss_guide import DEATH, NPC, QUERY, SCRIPT, SPAWN, TIMEOUT, read


def builtin(name):
    return SCRIPT.split(f'BUILDIN_FUNC({name})', 1)[1].split('\n}', 1)[0]


class BossPersonal(unittest.TestCase):
    def test_session_target_is_character_not_account_or_killer(self):
        self.assertIn('name, bl->id,', builtin('getunits'))
        self.assertIn('sd->id = account_id;', read('src/map/pc.cpp'))
        convert = builtin('convertpcinfo')
        self.assertLess(convert.index('map_id2sd(id)'), convert.index('map_charid2sd(id)'))
        self.assertIn('case CPC_CHAR: script_pushint(st, sd->status.char_id);', ' '.join(convert.split()))
        self.assertIn('sd->status.char_id != script_getnum(st,3)', builtin('isloggedin'))
        self.assertIn('BUILDIN_DEF2(setr,"set","rv?")', SCRIPT)
        self.assertIn('script_charid2sd(pos,sd)', builtin('setr'))
        self.assertIn("case '@': pc_setregstr( sd, num, value );", ' '.join(SCRIPT.split()))
        self.assertNotRegex(DEATH, r'\b(?:attachrid|detachrid|getcharid|getvar|sleep2?|addtimer|donpcevent)\b')

    def test_sample_once_then_publish_after_rewards(self):
        code = ' '.join(re.sub(r'//.*', '', DEATH).split())
        loop = 'for (.@i = 0; .@i < .@n; .@i++) {'
        start, payout, report = code.split(loop)
        self.assertIn('if (!.gid || !playerattached()) end; if (killedgid != .gid) end; '
                      'stopnpctimer; .@round = .gid; .gid = 0; .@n = getmapunits(BL_PC, .map$, .@aid);', start)
        self.assertEqual(payout.split('}')[0].strip(),
                         '.@cid[.@i] = convertpcinfo(.@aid[.@i], CPC_CHAR); '
                         'if (!cz_boss_credit(.@aid[.@i], .@round)) continue; .@counted[.@i] = 1; '
                         'getitem 603, 1, .@aid[.@i]; getitem 12210, 1, .@aid[.@i]; .@people++;')
        self.assertIn('announce ', payout)
        self.assertEqual(DEATH.count('cz_boss_credit('), 1)
        self.assertEqual(report.strip(), 'if (!.@cid[.@i] || !isloggedin(.@aid[.@i], .@cid[.@i])) continue; '
                         'set @cz_boss_last$, .@result$ + (.@counted[.@i] ? "已计入" : "未计入"), .@cid[.@i]; } end;')
        self.assertEqual(DEATH.count('@cz_boss_last$'), 1)
        self.assertNotIn('@cz_boss_last$', SPAWN + TIMEOUT)

    def test_private_recall_is_not_a_receipt_or_live_credit(self):
        before, view = QUERY.split('if (!.@mark) {')
        view, live = view.split('\n\t}', 1)
        self.assertIn('!playerattached() || charat(.@atcmd_command$, 0) != "@"', before)
        self.assertIn('if (.@atcmd_numparameters)', before)
        self.assertIn('if (!.gid || .@now >= .until', live)
        self.assertNotIn('@cz_boss_last$', before + live)
        self.assertIn('if (@cz_boss_last$ == "") dispbottom', view)
        self.assertIn('else dispbottom', view)
        for hint in ('本次登录暂无可核实', '最近的击退现场', '撤退不更新', '计入贡献不代表奖励到账'):
            self.assertIn(hint, view)
        self.assertNotRegex(view, r'[,]|已领|已发放|\b(?:set|getvar|announce|mapannounce|callsub)\b')
        self.assertIn('.@stamp$ = gettimestr("%m-%d %H:%M", 16) + " 场次 " + .@round;', DEATH)
        self.assertIn('.last_battle$ = "[上场 " + .@stamp$', DEATH)
        self.assertIn('.@result$ = .@stamp$ + " " + .name$ + " · " + .@field$ + "（" + .map$ + "），本人贡献";', DEATH)
        self.assertEqual(NPC.encode('gbk').decode('gbk'), NPC)


if __name__ == '__main__':
    unittest.main()
