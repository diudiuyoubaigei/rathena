#!/usr/bin/env python3
"""Offline contracts for the existing waiting-room BG; no players or server."""
from itertools import product
from pathlib import Path
import re
import unittest


ROOT = Path(__file__).resolve().parents[2]
SOURCE = (ROOT / 'npc/custom/battleground/bg_pvp.txt').read_text(encoding='utf-8')
CONTROL, DESK = re.sub(r'//.*', '', SOURCE).split('prontera,152,178,5\t', 1)
START, HELPERS = CONTROL.split('S_Roster:')
EVENTS, CLOCK = HELPERS.split('OnTimer500:')
PLAY, CLEANUP = CLOCK.split('L_Abort:')


class FriendBattleground(unittest.TestCase):
    def test_entrances_and_manual_rooms(self):
        self.assertEqual(SOURCE.encode('gbk').decode('gbk'), SOURCE)
        self.assertIn('script\t红队接待员::Red Team#bg_pvp\t733,{', DESK)
        self.assertIn('prontera,154,178,5\tduplicate(Red Team#bg_pvp)\t蓝队接待员::Blue Team#bg_pvp\t734', DESK)
        self.assertIn('guild_vs3\tmapflag\tbattleground\t2', DESK)
        self.assertIn('.minplayer2start = 2;', START)
        self.assertIn('.eventlasting = 20*60;', START)
        for color, name in (('红', 'Red'), ('蓝', 'Blue')):
            self.assertIn(f'getwaitingroomstate(0, "{name} Team#bg_pvp")', DESK)
            self.assertIn(f'waitingroom "{color}队候场", .@n + 1, "bg_pvp#control::OnStart", .@n;', DESK)
        for text in ('点我只看规则', '离开', '3/3', '@czbgexit', '20 分钟', '平局无奖', '.red_score', '.blue_score', '.until'):
            self.assertIn(text, DESK)
        self.assertNotRegex(DESK, r'\b(?:bg_join|warp|getitem|bg_leave|waitingroom2bg)\b')

    def test_locked_start_and_rollback(self):
        self.assertIn('if (.phase || getwaitingroomstate', START)
        self.assertEqual(START.count('npcname$) != .minplayer2start'), 2)
        self.assertLess(START.index('.phase = 1;'), START.index('waitingroom2bg('))
        self.assertIn('getbattleflag("feature.bgqueue")', START)
        self.assertIn('getwaitingroomusers getarg(0);', HELPERS)
        self.assertIn('inarray(.aid, .@a) >= 0', HELPERS)
        self.assertIn('.red <= 0 || .blue <= 0 || .red == .blue', START)
        for team, x in (('red', 13), ('blue', 86)):
            self.assertIn(f'bg_get_data(.{team}, 0) != .minplayer2start', START)
            self.assertIn(f'bg_getareausers(.{team}, "guild_vs3", {x},50,{x},50) != .minplayer2start', START)
            self.assertIn(f'bg_destroy .{team};', CLEANUP)
            self.assertIn(f'donpcevent .{team}npcname$ + "::OnStart";', CLEANUP)
        self.assertLess(START.rindex('bg_get_data('), START.index('bg_warp '))
        self.assertLess(START.rindex('bg_warp '), START.index('bg_getareausers('))
        self.assertLess(START.rindex('goto L_Abort;'), START.index('.phase = 2;'))
        self.assertNotIn('getitem ', CLEANUP)
        self.assertLess(CLEANUP.index('bg_destroy .blue;'), CLEANUP.index('callsub S_Return'))
        self.assertLess(CLEANUP.index('deletearray .out;'), CLEANUP.index('.phase = 0;'))

    def test_identity_and_non_reentrant_scoring(self):
        labels = re.findall(r'^(\w+):', CONTROL, re.M)
        self.assertIn("OnTimer500", labels)
        self.assertEqual(len(labels), len(set(labels)))
        for label in re.findall(r'(?:goto |callsub[ (]|bg_pvp#control::)(\w+)', CONTROL):
            self.assertIn(label, labels)
        self.assertNotRegex(CONTROL, r'\b(?:sleep2?|awake|mapwarp|areawarp|attachrid|bg_join|bg_desert)\b|\$@arenamembers')
        for guard in ('isloggedin(.aid[.@i], .@c)', 'getvar(@cz_bg_round, .@c) == .round',
                      'strcharinfo(3, .@c) == "guild_vs3"', 'getcharid(4, strcharinfo(0, .@c)) == .@team',
                      'getcharid(4) || @cz_bg_round != .round', '!isdead() || getcharid(4) != .@team',
                      '.@atcmd_command$ != "@czbgexit" || .@atcmd_numparameters', '.aid[.@i] != getcharid(3)'):
            self.assertIn(guard, EVENTS)
        self.assertNotRegex(EVENTS, r'\b(?:bg_leave|warp|getitem|recovery)\b|_score[+-]')
        self.assertIn('if (.phase != 2) end;', PLAY)
        self.assertIn('if (.out[.@i] || isdead(.aid[.@i]))', PLAY)
        self.assertIn('bg_leave .cid[.@i];', PLAY)
        self.assertIn('recovery 0, .cid[.@i], 4;', PLAY)
        self.assertIn('stopnpctimer;', CLEANUP)
        self.assertIn('strcharinfo(3, .@c) != "guild_vs3" || getcharid(4, strcharinfo(0, .@c))', CLEANUP)
        self.assertIn('warp "prontera", (.@i < .minplayer2start ? 152 : 154), 178, .@c;', CLEANUP)

    def test_only_current_survivors_win(self):
        self.assertIn('setarray .rewarditem[0], 501, 10;', START)
        self.assertEqual(SOURCE.count('getitem '), 1)
        self.assertIn('.red_score && .blue_score && gettimetick(0) < .until', PLAY)
        self.assertIn('.red_score == .blue_score', PLAY)
        payout = PLAY.split('.phase = 3;')[1].split('goto L_Reset;')[0]
        for token in ('.red_score > .blue_score ? .red : .blue', '.out[.@i] ||', '!= .@winner',
                      '!callsub(S_Here, .@i)', '!isdead(.aid[.@i])', 'getitem .rewarditem[0], .rewarditem[1], .aid[.@i];'):
            self.assertIn(token, payout)
        # Independent four-seat model: duplicate or out-of-order eliminations never re-add a seat.
        for events in product(range(-1, 4), repeat=4):
            out = [False] * 4
            for seat in events:
                if seat != -1:
                    out[seat] = True
            red, blue = out[:2].count(False), out[2:].count(False)
            for timeout in (False, True):
                ended = timeout or not (red and blue)
                winners = {i for i in range(4) if ended and red != blue and not out[i] and (i < 2) == (red > blue)}
                self.assertFalse(winners.intersection(events))
                self.assertEqual(len(winners), max(red, blue) if ended and red != blue else 0)


if __name__ == '__main__':
    unittest.main()
