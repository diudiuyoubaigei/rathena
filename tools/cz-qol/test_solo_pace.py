#!/usr/bin/env python3
"""Offline solo pace contracts and RacePractice scenarios, not a live NPC VM."""
import re
import unittest

if __package__:
    from .test_neighbour_race import run, values
    from .test_solo_race import CHOOSE, GUARD, PLAY, SOLO
else:
    from test_neighbour_race import run, values
    from test_solo_race import CHOOSE, GUARD, PLAY, SOLO


RIDE, FINISH = ' '.join(PLAY.split()).split('} next; ' + GUARD, 1)
SLOT = '.@slot = (.@route - 1) * 5 + .@leg;'


def attempt(records, route, moves):
    """Replay legal prefixes with the existing race oracle. A split is (total, move, gain)."""
    pattern, bonus = values('pattern'), values('bonus')
    track = pattern[route - 1:] + pattern[:route - 1]
    old = records.get(route, ())
    splits, total = [], 0
    for leg, move in enumerate(moves, 1):
        before = total
        total = run(track[:leg], moves[:leg], bonus)
        if total is None:
            raise ValueError('unavailable move')
        splits.append((total, move, total - before))
    gaps = [current[0] - best[0] for current, best in zip(splits, old)]
    if len(splits) == 5 and (not old or total > old[-1][0]):
        records[route] = tuple(splits)
    return old, gaps


class SoloPace(unittest.TestCase):
    def test_same_rotation_and_cumulative_comparison(self):
        self.assertIn('退出练习即清空', CHOOSE)
        self.assertIn('if (.@best[.@route]) mes "轮换 " + .@route + " 最佳 " + .@best[.@route]', CHOOSE)
        self.assertIn('追赶最佳：目标 " + .@best[.@route]', RIDE)
        self.assertIn('先跑完五段', RIDE)
        self.assertIn('.@split[.@leg] = .@steps; .@move$[.@leg] = .@action$[.@pick] + " +" + .@gain + " 格"; '
                      'if (.@best[.@route]) { ' + SLOT + ' .@delta = .@steps - .@best_split[.@slot];', RIDE)
        self.assertLess(RIDE.index('.@steps += .@gain;'), RIDE.index('.@split[.@leg] ='))
        self.assertIn('if (.@delta > 0) .@gap$ = "领先 " + .@delta + " 格"; '
                      'else if (.@delta < 0) .@gap$ = "落后 " + (0 - .@delta) + " 格"; '
                      'else .@gap$ = "持平";', RIDE)
        self.assertIn('.@review$[.@leg] += "。累计：本次 " + .@steps + " 格，最佳 " + .@best_split[.@slot] '
                      '+ " 格，" + .@gap$;', RIDE)

    def test_guarded_finish_shows_old_run_before_strict_replacement(self):
        self.assertTrue(RIDE.endswith('mes .@review$[.@leg]; '))
        self.assertIn('.@improved = .@steps > .@best[.@route];', FINISH)
        self.assertIn('if (!.@best[.@route]) mes "首次完赛', FINISH)
        self.assertIn('else if (.@improved) mes "超越最佳', FINISH)
        self.assertIn('else if (.@steps == .@best[.@route]) mes "追平最佳', FINISH)
        self.assertIn('else mes "未超越最佳', FINISH)
        self.assertIn('for (.@leg = 0; .@leg < 5; .@leg++) { ' + SLOT + ' mes .@review$[.@leg]; '
                      'if (.@best[.@route]) mes "原最佳：" + .@best_move$[.@slot]; '
                      'if (.@improved) { .@best_split[.@slot] = .@split[.@leg]; '
                      '.@best_move$[.@slot] = .@move$[.@leg]; } } '
                      'if (.@improved) .@best[.@route] = .@steps; switch (select(', FINISH)
        writes = re.findall(r'\.@(best\w*\$?|improved)(?:\[[^\]]+\])?\s*(?:[+-]?=(?!=)|\+\+|--)', SOLO)
        self.assertEqual(writes, ['improved', 'best_split', 'best_move$', 'best'])

    def test_chase_tie_then_overtake_as_a_whole_run(self):
        records = {}
        first = (1, 2, 4, 4, 1)
        self.assertEqual(attempt(records, 1, first), ((), []))
        original = records[1]
        self.assertEqual([row[0] for row in original], [15, 28, 39, 50, 65])
        self.assertEqual(attempt(records, 1, (1, 4, 3, 4, 4)), (original, [0, -2, 3, 3, -1]))
        self.assertEqual(attempt(records, 1, (1, 4, 4, 2, 1)), (original, [0, -2, -2, 0, 0]))
        self.assertEqual(attempt(records, 1, (1, 4, 3, 4, 1)), (original, [0, -2, 3, 3, 3]))
        self.assertEqual(original[1:3], ((28, 2, 13), (39, 4, 11)))
        new, gaps = attempt(records, 1, first)
        self.assertEqual(new[1:3], ((26, 4, 11), (42, 3, 16)))
        self.assertEqual((new[-1][0], gaps), (68, [0, 2, -3, -3, -3]))

    def test_five_rotations_partial_runs_and_reopening(self):
        records = {}
        for route, move in enumerate((4, 2, 3, 3, 1), 1):
            self.assertEqual(attempt(records, route, (move, 4, 4, 4, 4)), ((), []))
        scores = [55, 57, 60, 54, 59]
        self.assertEqual([records[i][-1][0] for i in range(1, 6)], scores)
        attempt(records, 1, (1, 2, 4, 4))
        with self.assertRaises(ValueError):
            attempt(records, 1, (1, 2, 3))
        for route in (3, 1, 4, 5, 2):
            old, gaps = attempt(records, route, (4,))
            self.assertEqual((old[-1][0], gaps), (scores[route - 1], [55 - scores[route - 1]]))
        reopened = {}
        self.assertEqual(attempt(reopened, 1, (1, 2, 4, 4)), ((), []))
        self.assertEqual(reopened, {})


if __name__ == '__main__':
    unittest.main()
