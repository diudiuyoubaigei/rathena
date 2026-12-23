#!/usr/bin/env python3
"""Offline checks for Ahe's dialogue-only practice and its legal five-leg paths."""
import itertools
import re
import unittest

if __package__:
    from .test_neighbour_race import NPC, SOURCE, run, values
else:
    from test_neighbour_race import NPC, SOURCE, run, values


MENU, SOLO = NPC.split('L_Solo:', 1)
SOLO = SOLO.split('L_Race:', 1)[0]
CHOOSE, PLAY = SOLO.split('L_SoloRun:', 1)
PLAY, CHECK = PLAY.split('S_SoloCheck:', 1)
HERE = NPC.split('S_Here:', 1)[1].split('S_Tell:', 1)[0]
GUARD = 'callsub S_SoloCheck, .@aid, .@cid;'


def paths(track, bonus):
    """Offer only selectable moves. Keep the remaining power for each prefix."""
    runs = {(): (0, 2)}
    for road in track:
        following = {}
        for moves, (steps, power) in runs.items():
            following[moves + (4,)] = steps + 11, min(2, power + 1)
            if power:
                for action in (1, 2, 3):
                    gain = 10 + (bonus[road - 1] if action == road else 0)
                    following[moves + (action,)] = steps + gain, power - 1
        runs = following
    return runs


class SoloRace(unittest.TestCase):
    def test_encoding_and_main_menu(self):
        self.assertEqual(SOURCE.encode('gbk').decode('gbk'), SOURCE)
        self.assertIn('select("坐骑册和寻访路线:职业坐骑上骑或下骑:南门个人计时练习:伙伴同速赛（2～4 人）:单人赛道练习:南门口信:告辞")', MENU)
        self.assertRegex(MENU, r'case 4:[\s]+goto L_Race;[\s]+case 5:[\s]+goto L_Solo;[\s]+case 6:[\s]+'
                         r'callfunc "F_CzNbLetter", [.]@aid, [.]@cid;[\s]+end;[\s]+default: close;')
        self.assertIn('不计时、不发奖、不记成绩', CHOOSE)

    def test_routes_review_and_exit(self):
        self.assertIn('for (.@route = 1; .@route <= 5; .@route++)', CHOOSE)
        rotation = '.pattern[(.@route - 1 + .@leg) % 5]'
        self.assertIn('.road$[' + rotation + ']', CHOOSE)
        self.assertIn('.@road = ' + rotation + ';', PLAY)
        self.assertIn('select(.@menu$ + "退出练习")', CHOOSE)
        self.assertIn('if (.@route < 1 || .@route > 5) close;', CHOOSE)
        self.assertIn('.@course$[.@route]', PLAY)
        self.assertIn('"/5 段：" + .road$[.@road]', PLAY)
        self.assertEqual(PLAY.count('for (.@leg = 0; .@leg < 5; .@leg++)'), 2)
        self.assertIn('.@review$[.@leg] = sprintf(', PLAY)
        self.assertIn('.road$[.@road], .@action$[.@pick], .@gain, .@power', PLAY)
        self.assertEqual(PLAY.count('mes .@review$[.@leg];'), 2)
        self.assertIn('合计 " + .@steps', PLAY)
        self.assertRegex(PLAY, r'select\("原道重练:换条赛道:退出练习"\)\) \{\s+'
                         r'case 1: goto L_SoloRun;\s+case 2: next; goto L_SoloChoose;\s+default: close;')

    def test_energy_and_scoring(self):
        play = ' '.join(PLAY.split())
        self.assertTrue(play.startswith('.@power = 2; .@steps = 0; for ('))
        self.assertIn('if (!.@power) {', play)
        self.assertIn('.@pick = select("缓跑回气:退出练习") + 3; } else {', play)
        self.assertIn('.@pick = select("冲刺:压弯:跳跃:缓跑回气:退出练习");', play)
        self.assertIn('if (.@pick < 1 || .@pick > 4 || (.@pick != 4 && !.@power)) close; ' + GUARD, play)
        self.assertIn('.@gain = 10; if (.@pick == 4) { .@gain++; .@power = min(2, .@power + 1); '
                      '} else { .@power--; if (.@pick == .@road) .@gain += .bonus[.@road];', play)
        self.assertEqual(play.count('.@steps += .@gain;'), 1)

    def test_presence_before_play_and_after_input(self):
        self.assertIn('L_SoloChoose:\n\t' + GUARD, CHOOSE)
        self.assertIn('next; ' + GUARD + ' .@road =', ' '.join(PLAY.split()))
        commit = PLAY.split('select("冲刺', 1)[1].split('.@gain = 10;', 1)[0]
        self.assertIn(GUARD, commit)
        self.assertIn('inarray(.aid, .@a) < 0 && inarray(.cid, .@c) < 0 && callsub(S_Here, .@a, .@c, 0)', CHECK)
        self.assertTrue(CHECK.rstrip().endswith('close;'))
        for condition in ('!isloggedin(.@a, .@c)', 'isdead(.@a)', '.@map$ != "prontera"',
                          'distance(.@x,.@y,170,185) > 3', 'getvar(@cz_nb_step, .@c)'):
            self.assertIn(condition, HERE)

    def test_only_dialogue_locals_and_read_only_inputs(self):
        code = re.sub(r'"[^"]*"', '', SOLO)
        # Remove permitted local assignment targets. No other write operators are allowed.
        code = re.sub(r'\.@\w+\$?(?:\[\.@\w+\])?\s*(?:[+-]?=(?!=)|\+\+|--)', '', code)
        self.assertNotRegex(code, r'(?<![!=<>])=(?!=)|\+\+|--')
        code = re.sub(r'\.@\w+\$?', '', code)
        allowed = set('L_SoloChoose L_SoloRun S_SoloCheck S_Here .pattern .road$ .bonus .aid .cid '
                      'if else for mes next close select switch case goto default callsub getarg return '
                      'inarray min sprintf setarray'.split())
        self.assertFalse(set(re.findall(r'[a-zA-Z_.$@#][\w$]*', code)) - allowed)
        self.assertEqual(SOLO.count('setarray '), SOLO.count('setarray .@action$[1],'))

    def test_all_selectable_paths_match_race(self):
        pattern, bonus = values('pattern'), values('bonus')
        tracks = {pattern[i:] + pattern[:i] for i in range(5)}
        self.assertEqual(len(tracks), 5)
        for track in tracks:
            with self.subTest(track=track):
                scores = paths(track, bonus)
                self.assertEqual(len(scores), 295)
                self.assertEqual(scores[(4,) * 5], (55, 2))
                self.assertEqual(min(scores.values())[0], 52)
                self.assertEqual(max(scores.values())[0], 68)
                for moves in itertools.product(range(1, 5), repeat=5):
                    expected = run(track, moves, bonus)
                    self.assertEqual(scores.get(moves, (None,))[0], expected, moves)


if __name__ == '__main__':
    unittest.main()
