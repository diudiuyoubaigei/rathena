#!/usr/bin/env python3
"""Offline source contracts and boundary cases for the weekly seal preview."""
from pathlib import Path
import re
import unittest


SOURCE = (Path(__file__).resolve().parents[2] / 'npc/custom/cz/cz_board.txt').read_text(encoding='utf-8')
BOARD = re.sub(r'//.*', '', SOURCE)
WEEK = BOARD.split('L_Week:')[1].split('L_Season:')[0]
VIEW, CLAIM = WEEK.split('if (select("盖章:稍后") != 1) close;')
CHECK, PAY = CLAIM.split('cz_board_seal = .@week;')


class WeekSealPreview(unittest.TestCase):
    def test_ready_only_and_read_only_until_confirmed_and_rechecked(self):
        self.assertEqual(SOURCE.encode('gbk').decode('gbk'), SOURCE)
        self.assertEqual(WEEK.count('select('), 1)
        steps = ['.@ready = callsub(S_Week, .@week, 1);', 'if (!.@ready) close;',
                 '.@seen_route = cz_exp_routes();', '.@seen_route < 0 || .@seen_route > 7) goto L_Refresh;',
                 '.@seen_b =', '.@seen_j =', 'jobname(.@class)', '预计基础经验', '预计职业经验', 'next;']
        self.assertEqual(steps, sorted(steps, key=VIEW.index))
        writes = re.findall(r'([.@#$]*\w+\$?)\s*(?:[-+*/|&]?=(?!=)|\+\+|--)', VIEW + CHECK)
        self.assertTrue(writes and all(name.startswith('.@') for name in writes), writes)
        self.assertNotRegex(VIEW + CHECK, r'\b(?:getexp2?|set\w*|query_sql|attachrid|detachrid|atcommand|'
                            r'getitem\w*|delitem\w*|doevent|sleep2?|Zeny)\b')
        self.assertIn('L_Refresh:\n\tmes "条件或进度有变，请重新查看委托板。";\n\tclose;', BOARD)

    def test_both_quotes_use_fourth_job_and_independent_caps_no_minimum(self):
        for part, prefix in [(VIEW, 'seen_'), (CHECK, '')]:
            self.assertEqual(part.count('cz_exp_routes()'), 1)
            lines = re.findall(r'\.@' + prefix + r'([bj]) = \(\(\.@' + prefix +
                               r'route & (\d)\) == \2\) \? Next(Base|Job)Exp / (\d+) : 0;', part)
            self.assertEqual(lines, [('b', '5', 'Base', '50'), ('j', '6', 'Job', '50')])
            for route in range(8):
                for base, job in [(0, 0), (49, 50), (50, 49), (99, 101), (10**12, 987654321)]:
                    needs = {'Base': base, 'Job': job}
                    actual = tuple(needs[key] // int(div) if route & int(bits) == int(bits) else 0
                                   for _, bits, key, div in lines)
                    self.assertEqual(actual, (base // 50 if route in (5, 7) else 0,
                                              job // 50 if route in (6, 7) else 0))

    def test_zero_reasons_are_per_track_after_fourth_job(self):
        self.assertIn('if (!(.@seen_route & 4)) mes "未四转，预计基础经验 0，职业经验 0。";', VIEW)
        for label, field, bit in [('基础', 'b', 1), ('职业', 'j', 2)]:
            self.assertIn(f'mes "预计{label}经验 +" + .@seen_{field} + (!(.@seen_route & {bit}) ? '
                          f'"（已满级）" : (.@seen_{field} ? "" : "（向下取整为 0）"));', VIEW)
        self.assertIn('if (!.@seen_b && !.@seen_j) mes "本次只盖章，不发经验。";', VIEW)

    def test_fresh_character_levels_week_and_complete_footprints_required(self):
        for key, name in [('getcharid(0)', 'cid'), ('Class', 'class'), ('BaseLevel', 'blv'),
                          ('JobLevel', 'jlv'), ('cz_board_mask', 'mask')]:
            self.assertIn(f'.@{name} = {key};', VIEW)
        self.assertIn('.@cid <= 0 || .@mask < 0 || .@mask > 7 ||', VIEW)
        self.assertIn('if (.@week != callfunc("F_CzWeekStart") || cz_board_week != .@week || '
                      'cz_board_seal >= .@week || Hp <= 0) goto L_Refresh;', CHECK)
        self.assertIn('if (getcharid(0) != .@cid || Class != .@class || BaseLevel != .@blv || '
                      'JobLevel != .@jlv) goto L_Refresh;', CHECK)
        self.assertIn('if (cz_board_mask != .@mask || !(cz_board_mask & 2) || !(cz_board_mask & 5)) '
                      'goto L_Refresh;', CHECK)
        required = [int(n) for n in re.findall(r'!\(cz_board_mask & (\d)\)', CHECK)]
        self.assertEqual([m for m in range(8) if all(m & bits for bits in required)], [3, 6, 7])

    def test_recompute_before_single_seal_even_when_both_zero(self):
        steps = ['.@route = cz_exp_routes();',
                 'if (.@route < 0 || .@route > 7 || .@route != .@seen_route) goto L_Refresh;',
                 '.@b =', '.@j =', 'if (.@b != .@seen_b || .@j != .@seen_j) goto L_Refresh;']
        self.assertEqual(steps, sorted(steps, key=CHECK.index))
        self.assertEqual(CHECK.count('if ('), 5)
        self.assertNotRegex(CHECK, r'\b(?:select|next|close|end|return)\b')
        self.assertRegex(PAY, r'^\s*cz_board_weeks\+\+;\s*if \(\.@b > 0 \|\| \.@j > 0\) getexp2 \.@b, \.@j;'
                         r'\s*mes "本周盖章完成！基础经验 \+" \+ \.@b \+ "，职业经验 \+" \+ \.@j \+ "。";\s*close;\s*$')


if __name__ == '__main__':
    unittest.main()
