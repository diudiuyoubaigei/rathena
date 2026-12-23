#!/usr/bin/env python3
"""Offline NPC invitation contracts; no server, configuration or player data."""
from pathlib import Path
import re
import unittest


SOURCE = (Path(__file__).resolve().parents[2] / 'npc/custom/cz/cz_arena.txt').read_text(encoding='utf-8')
SCRIPT = re.sub(r'//.*', '', SOURCE)
WINDOW = SCRIPT.split('if (.left[.@s] < 0) {', 1)[1].split('.@guest =', 1)[0]
CHECK = SCRIPT.split('L_InviteMs:')[1].split('L_Readiness:')[0]
COMMAND, REST = SCRIPT.split('OnInit:')[1].split('L_Accept:')
ACCEPT = REST.split('L_Info:')[0]
CLOCK = SCRIPT.split('OnTimer1000:')[1].split('L_Tell:')[0]
RECHECK = 'callsub(L_InviteMs, .@s, .@i, .@ticket, .@room, .@until, .@host, .@invitee)'


class ArenaInviteWindow(unittest.TestCase):
    def test_original_clock_and_rounded_seconds_for_both(self):
        self.assertEqual(SOURCE.encode('gbk').decode('gbk'), SOURCE)
        self.assertIn('.room[.@s] = cz_arena_duel(.cid[.@s + 1], 0);', CLOCK)
        self.assertRegex(CLOCK, r'\.left\[\.@s\] = -1;\s*\.until\[\.@s\] = gettimetick\(0\) \+ 20000;')
        self.assertIn('return .until[.@s] - gettimetick(0);', CHECK)
        shown, roles = WINDOW.split('if (.@i != .@s + 1)')
        self.assertIn('.@ms = ' + RECHECK + ';', shown)
        self.assertLess(shown.index('if (.@ms <= 0) { mes .@stale$; close; }'), shown.index('应邀剩余'))
        self.assertIn('"应邀剩余 " + ((.@ms + 999) / 1000) + " 秒', shown)
        self.assertNotIn('20 秒', WINDOW)
        for ms, seconds in [(-1, None), (0, None), (1, 1), (999, 1), (1000, 1), (1001, 2),
                            (7000, 7), (19001, 20), (20000, 20)]:
            self.assertEqual((ms + 999) // 1000 if ms > 0 else None, seconds)
        host, guest = roles.split('}', 1)
        for token in ('发起人', '等对方本人确认', '@czarena leave', 'close;'):
            self.assertIn(token, host)
        self.assertNotRegex(host, r'accept|select|L_Accept')
        for token in ('受邀人', '核对蓝字', '@czarena accept', '@czarena reject'):
            self.assertIn(token, guest)

    def test_same_invite_before_and_after_both_waits(self):
        opened, picked = WINDOW.split('select("再想想:确认与这位朋友切磋");')
        picked, closed = picked.split('close2;')
        self.assertIn('.@ticket = .ticket[.@s];', SCRIPT.split(WINDOW)[0])
        for local, field in [('room', 'room[.@s]'), ('until', 'until[.@s]'), ('host', 'cid[.@s]'),
                             ('invitee', 'cid[.@s + 1]')]:
            self.assertIn(f'.@{local} = .{field};', opened.split(RECHECK)[0])
        for idx, field in enumerate(('ticket[.@s]', 'room[.@s]', 'until[.@s]', 'cid[.@s]', 'cid[.@s + 1]'), 2):
            self.assertIn(f'.{field} != getarg({idx})', CHECK)
        for guard in ('.left[.@s] != -1', '.ticket[.@s] <= 0', '.room[.@s] <= 0',
                      '.cid[.@i] != getcharid(0)', '.aid[.@i] != playerattached()',
                      '.cid[.@s] == .cid[.@s + 1]', '.aid[.@s] == .aid[.@s + 1]',
                      'if (!callsub(L_PairOK, .@s)) return 0;'):
            self.assertIn(guard, CHECK)
        self.assertIn('if (' + RECHECK + ' <= 0) { mes .@stale$; close; }', picked)
        self.assertIn('if (.@pick != 2) close;', picked)
        self.assertEqual(WINDOW.count('callsub L_Accept,'), 1)
        self.assertIn('if (' + RECHECK + ' <= 0) { dispbottom "[朋友小战场] " + .@stale$; end; } '
                      'callsub L_Accept, .@s; end;', ' '.join(closed.split()))

    def test_stale_is_read_only_and_command_keeps_native_checks(self):
        self.assertIn('请用 @czarena 检查决斗房间和邀请，不会自动退房或拒绝', WINDOW)
        code = re.sub(r'"[^"]*"', '', WINDOW + CHECK)
        self.assertNotRegex(code, r'\b(?:atcommand|attachrid|cz_arena_duel|L_Clear|setarray|cleararray|initnpctimer)\b')
        self.assertNotRegex(code, r'\.\w+\$?\[[^\]]+\]\s*=(?!=)')
        self.assertIn('bindatcmd "czarena", strnpcinfo(3) + "::OnArena", 0, 100;', COMMAND)
        self.assertIn('if (charat(.@atcmd_command$, 0) != "@") end;', COMMAND)
        direct = COMMAND.split('else if (.@op$ == "accept")')[1].split('else if')[0]
        self.assertIn('if (.@i < 0 || .@i != .@s + 1 || .left[.@s] != -1)', direct)
        self.assertIn('callsub L_Accept, .@s;', direct)
        self.assertNotIn('L_InviteMs', COMMAND + ACCEPT)
        checks, _ = ACCEPT.split('if (!cz_arena_duel(.cid[.@s], .room[.@s]))')
        self.assertIn('.cid[.@s + 1] != getcharid(0) || .room[.@s] <= 0', checks)
        self.assertIn('gettimetick(0) >= .until[.@s] || !callsub(L_PairOK, .@s)', checks)


if __name__ == '__main__':
    unittest.main()
