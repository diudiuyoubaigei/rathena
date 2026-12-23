#!/usr/bin/env python3
"""Offline checks for a finisher's five real splits and same-rotation practice."""
import itertools
import re
import unittest

if __package__:
    from .test_neighbour_race import CLOCK, JOIN, NPC, PLAY, SOURCE, run, values
else:
    from test_neighbour_race import CLOCK, JOIN, NPC, PLAY, SOURCE, run, values


MENU, REVIEW = NPC.split('L_RaceReview:', 1)
REVIEW, SOLO = REVIEW.split('L_Solo:', 1)
SOLO = SOLO.split('L_Race:', 1)[0]
TICK, SCORES = CLOCK.split('S_Scores:', 1)
SCORES, DROP = SCORES.split('S_Drop:', 1)
DROP, RESET = DROP.split('S_Reset:', 1)


class RaceReview(unittest.TestCase):
    def test_optional_entry_outside_timed_play(self):
        self.assertIn('if (.@i >= 0) goto L_Pace;', MENU)
        self.assertIn('if (.leg || .n >= 4)', JOIN)
        self.assertIn('if (select("上场五段复盘:告辞") == 1) goto L_RaceReview;', JOIN)
        self.assertIn('.@entry = select("带伙伴报名:取消:上场五段复盘"); '
                      'if (.@entry == 3) goto L_RaceReview; if (.@entry != 1) close; '
                      '.@now = gettimetick(0);', ' '.join(JOIN.split()))
        self.assertEqual(re.findall(r'select\("([^"]+)"\)', PLAY), [
            '继续等待:退出本场', '缓跑回气:稍后再选:退出本场',
            '冲刺（直道加 5）:压弯（急弯加 3）:跳跃（木栏加 6）:缓跑回气:稍后再选:退出本场'])
        self.assertNotRegex(PLAY, r'recap|L_RaceReview|\bnext;')
        self.assertNotRegex(CLOCK, r'\b(?:mes|select|next|input|prompt|close2?)\b')

    def test_capture_real_deltas_before_clearing_moves(self):
        tick = ' '.join(TICK.split())
        self.assertIn('.@road = .track[.leg]; for (.@i = 0; .@i < 4; .@i++) { '
                      'if (!.cid[.@i]) continue; .@act = .move[.@i]; '
                      '.@before = .steps[.@i]; .@power = .power[.@i]; .steps[.@i] += 10;', tick)
        self.assertIn('if (.@act == .@road) .steps[.@i] += .bonus[.@road]; } '
                      '.recap$[.@i] += sprintf(', tick)
        self.assertIn('.leg, .road$[.@road], .race_act$[.@act], .@power, .power[.@i], '
                      '.steps[.@i] - .@before, .steps[.@i]); .move[.@i] = 0; } callsub S_Scores;', tick)
        self.assertIn('!.move[.@i] && .miss[.@i]', tick[:tick.index('.@act = .move')])
        self.assertIn('deletearray .recap$;', RESET)
        self.assertNotIn('recap', DROP)

    def test_only_publish_at_finish_to_the_matching_character(self):
        self.assertIn('.track[.@j + 1] = .pattern[(.heat - 1 + .@j) % 5];', JOIN)
        self.assertIn('.@c = .cid[.@i]; if (!.@c) continue;', ' '.join(SCORES.split()))
        self.assertRegex(SCORES, r'if \(\.leg < 5\) \{[^}]*continue;\s*\}')
        publish = 'set @cz_nb_recap$, ((.heat - 1) % 5 + 1) + .recap$[.@i], .@c;'
        self.assertIn('set cz_nb_last$, .@place$, .@c; ' + publish +
                      ' if (.steps[.@i] > getvar(cz_nb_pbest, .@c))', ' '.join(SCORES.split()))
        self.assertLess(SCORES.index('if (.leg < 5)'), SCORES.index(publish))
        self.assertEqual(NPC.count('set @cz_nb_recap$'), 1)
        self.assertNotIn('@cz_nb_recap$', TICK + DROP + RESET + SOLO)
        self.assertNotRegex(NPC, r'(?<!@)cz_nb_recap\$|@cz_nb_recap\$\s*=(?!=)')

    def test_no_guessing_and_reuse_guarded_solo_loop(self):
        view, empty = REVIEW.split('L_NoReview:', 1)
        self.assertIn('if (@cz_nb_recap$ == "") goto L_NoReview;', view)
        self.assertIn('explode .@recap$, @cz_nb_recap$, ":";', view)
        self.assertIn('.@last_route = atoi(.@recap$[0]);', view)
        self.assertIn('if (.@last_route < 1 || .@last_route > 5 || getarraysize(.@recap$) != 6) '
                      'goto L_NoReview;', view)
        self.assertIn('if (.@recap$[.@j] == "") goto L_NoReview;', view)
        self.assertIn('for (.@j = 1; .@j <= 5; .@j++) mes .@recap$[.@j];', ' '.join(view.split()))
        self.assertIn('select("原道单人练习:返回报名页:告辞")) { case 1: goto L_Solo; '
                      'case 2: next; goto L_Race;', ' '.join(view.split()))
        self.assertIn('goto L_Race;', empty)
        self.assertNotIn('L_Solo', empty)
        self.assertNotRegex(REVIEW, r'\.heat|\.track|\.steps|\.pattern|\.bonus|\b(?:set|getvar|attachrid|'
                            r'callfunc|callsub|getitem|delitem|Zeny|warp|addtimer|initnpctimer)\b')
        self.assertIn('if (.@last_route) { .@route = .@last_route; goto L_SoloRun; } L_SoloChoose:',
                      ' '.join(SOLO.split()))
        self.assertLess(SOLO.index('.@menu$ +='), SOLO.index('if (.@last_route)'))
        self.assertIn('next; callsub S_SoloCheck, .@aid, .@cid; '
                      '.@road = .pattern[(.@route - 1 + .@leg) % 5];', ' '.join(SOLO.split()))

    def test_gbk_splits_for_every_legal_finish(self):
        self.assertEqual(SOURCE.encode('gbk').decode('gbk'), SOURCE)
        fmt = re.search(r'\.recap\$\[\.@i\] \+= sprintf\("([^"]+)"', TICK).group(1)
        roads = ('', '直道', '急弯', '木栏')
        actions = ('漏选', '冲刺', '压弯', '跳跃', '缓跑回气')
        self.assertIn('setarray .road$[1], "' + '", "'.join(roads[1:]) + '";', NPC)
        self.assertIn('setarray .race_act$[0], "' + '", "'.join(actions) + '";', NPC)
        pattern, bonus = values('pattern'), values('bonus')
        for route in range(1, 6):
            track = pattern[route - 1:] + pattern[:route - 1]
            finishes = 0
            for moves in itertools.product(range(5), repeat=5):
                if run(track, moves, bonus) is None:
                    continue
                finishes += 1
                record = str(route)
                power, steps = 2, 0
                for leg, action in enumerate(moves, 1):
                    before, old = power, steps
                    power = min(2, power + 1) if action == 4 else power - bool(action)
                    steps = run(track[:leg], moves[:leg], bonus)
                    road, move = roads[track[leg - 1]], actions[action]
                    record += fmt % (leg, road, move, before, power, steps - old, steps)
                    self.assertEqual(record.split(':')[leg], f'{leg}. {road} {move} 气力{before}->{power} '
                                     f'+{steps - old}格 累计{steps}格')
                encoded = record.encode('gbk')
                self.assertLess(len(encoded), 255)
                self.assertEqual(len(encoded.split(b':')), 6)
                self.assertEqual(encoded.decode('gbk'), record)
            self.assertEqual(finishes, 1138)


if __name__ == '__main__':
    unittest.main()
