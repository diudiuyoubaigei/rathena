#!/usr/bin/env python3
"""Offline red/blue result contracts; no server, player data or NPC VM."""
from pathlib import Path
import re
import unittest


ROOT = Path(__file__).resolve().parents[2]
SOURCE = (ROOT / 'npc/custom/battleground/bg_pvp.txt').read_text(encoding='utf-8')
CONTROL, DESK = re.sub(r'//.*', '', SOURCE).split('prontera,152,178,5\t', 1)
START, EVENTS = CONTROL.split('S_Roster:')
EVENTS, CLOCK = EVENTS.split('OnTimer500:')
CLOCK, RESET = CLOCK.split('L_Abort:')
RESET, REPORT = RESET.split('S_Report:')
MENU = DESK.split('OnStart:')[0]


class RedBlueResults(unittest.TestCase):
    def test_manual_private_lookup_and_back(self):
        self.assertEqual(SOURCE.encode('gbk').decode('gbk'), SOURCE)
        rules, view = MENU.split('if (select("关闭对话:查看我的上场战报") == 1) close;')
        self.assertIn('L_Rules:', rules)
        self.assertIn('每人自行打开对应的头顶聊天室', rules.split('L_Rules:')[1])
        self.assertNotIn('@cz_bg_report', rules)
        self.assertIn('if (@cz_bg_report$ == "")', view)
        self.assertIn('else mes "上场队伍：" + @cz_bg_report$;', view)
        for hint in ('结束后再查本场', '未正式开始不覆盖战报', '本角色本次登录', '离线不补记'):
            self.assertIn(hint, view)
        self.assertRegex(view, r'if \(select\("返回报名说明:关闭对话"\) == 1\) \{\s*clear;\s*goto L_Rules;')
        self.assertNotRegex(view, r'\b(?:getvar|set|callsub|donpcevent|waitingroom|announce|mapannounce|dispbottom|npctalk)\b')
        self.assertNotRegex(view, r'@cz_bg_report\$\s*=(?!=)')

    def test_only_real_start_and_final_decision(self):
        marker = 'for (.@i = 0; .@i < 4; .@i++) set @cz_bg_report_round, .round, .cid[.@i];'
        self.assertLess(START.rindex('goto L_Abort;'), START.index('.phase = 2;'))
        self.assertLess(START.index('.phase = 2;'), START.index(marker))
        self.assertLess(START.index(marker), START.index('initnpctimer;'))
        self.assertEqual(CONTROL.count('callsub S_Report,'), 3)
        self.assertIn('if (.phase == 2) callsub S_Report, -1;', RESET.split('L_Reset:')[0])
        self.assertLess(CLOCK.index('gettimetick(0) < .until'), CLOCK.index('.phase = 3;'))
        decision = CLOCK.split('.phase = 3;')[1].split('getitem ')[0]
        draw, win = decision.split('} else {')
        self.assertIn('if (.red_score == .blue_score)', draw)
        self.assertIn('callsub S_Report, 0;', draw)
        self.assertLess(win.index('.@winner = .red_score > .blue_score ? .red : .blue;'),
                        win.index('callsub S_Report, .@winner;'))
        self.assertLess(win.index('callsub S_Report, .@winner;'), win.index('if (.out[.@i]'))

    def test_session_tokens_survive_early_return_but_not_relogin(self):
        self.assertIn('set @cz_bg_round, 0, .@c;', RESET)
        self.assertNotIn('@cz_bg_report_round', RESET + EVENTS + CLOCK)
        self.assertEqual(CONTROL.count('set @cz_bg_report$,'), 1)
        guards = ('for (.@i = 0; .@i < 4; .@i++) {', '.@c = .cid[.@i];',
                  'if (!.@c || !isloggedin(.aid[.@i], .@c)) continue;',
                  'if (getvar(@cz_bg_report_round, .@c) != .round) continue;',
                  'set @cz_bg_report$, .@text$, .@c;', 'set @cz_bg_report_round, 0, .@c;')
        positions = [REPORT.index(part) for part in guards]
        self.assertEqual(positions, sorted(positions))
        self.assertEqual(REPORT.count('continue;'), 2)
        self.assertNotRegex(REPORT, r'\b(?:S_Here|isdead|getcharid|attachrid|getitem|warp|mapannounce|npctalk|sleep2?)\b')
        # Synthetic replay: seat 0 returned early, 1 changed character, 2 relogged,
        # 3 already has another round. A bystander with a matching token isn't a seat.
        seats = [(1, 11), (2, 22), (3, 33), (4, 44)]
        online = {1: (11, 7), 2: (23, 7), 3: (33, 0), 4: (44, 8), 5: (55, 7)}
        targets = [cid for aid, cid in seats if online.get(aid) == (cid, 7)]
        self.assertEqual(targets, [11])

    def test_team_result_and_personal_elimination_are_separate(self):
        self.assertIn('.@team = .@i < .minplayer2start ? .red : .blue;', REPORT)
        self.assertIn('.@winner = getarg(0);', REPORT)
        self.assertIn('.@winner < 0 ? "本场取消" : "平局"', REPORT)
        self.assertIn('if (.@winner > 0) .@result$ = .@team == .@winner ? "胜利" : "失败";', REPORT)
        self.assertIn('(.@team == .red ? "红队" : "蓝队") + "，" + .@result$', REPORT)
        for cause in ('开赛后战场队列关闭', 'if (.red_score && .blue_score) .@why$ = "超时";',
                      'else if (!.@winner) .@why$ = "双方同时出局";', '.red_score ? "蓝队全员出局" : "红队全员出局"'):
            self.assertIn(cause, REPORT)
        death, leave = EVENTS.split('OnExit:')
        self.assertIn('goto L_Out;', death)
        self.assertNotIn('.@voluntary', death)
        self.assertIn('.@voluntary = 1;', leave.split('L_Out:')[0])
        self.assertLess(leave.index('!callsub(S_Here, .@i)'), leave.index('.out_reason$'))
        self.assertIn('if (!.out[.@i]) .out_reason$[.@i] = .@voluntary ? "主动退赛" : "阵亡出局";', leave)
        self.assertIn('if (!.out[.@i]) .out_reason$[.@i] = "阵亡出局";', CLOCK)
        self.assertIn('if (.out[.@i]) .@text$ += "本人："', REPORT)
        self.assertIn('.out_reason$[.@i] == "" ? "离场出局" : .out_reason$[.@i]', REPORT)
        self.assertIn('deletearray .out_reason$;', RESET)


if __name__ == '__main__':
    unittest.main()
