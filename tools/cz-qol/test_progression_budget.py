#!/usr/bin/env python3
"""Local Renewal tables + synthetic intervals only. Run with python3 -B."""
import io
import unittest
from contextlib import redirect_stdout

import progression_budget as pb


class BudgetTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.curves = pb.load_curves()

    def setUp(self):
        self.sample = pb.example(self.curves)
        self.row = self.sample['segments'][0]
        self.sample['segments'] = [self.row]

    def result(self):
        return pb.calibrate(self.curves, self.sample)

    def test_exp_is_departure_level_not_cap_sentinel(self):
        base, job = self.curves['base']['Novice'], self.curves['job']['Novice']
        self.assertEqual(pb.cost(base, 1, 2), 548)
        self.assertEqual(pb.cost(base, 98, 99), 1252761)
        self.assertEqual(pb.cost(job, 9, 10), 340)
        self.assertEqual(pb.cost(job, 10, 10), 0)
        for limits in [(0, 99), (1, 100), (2, 1)]:
            with self.assertRaises(ValueError):
                pb.cost(base, *limits)

    def test_regular_full_points_and_unknown_intervals(self):
        path = pb.stages(self.curves, 'regular')
        self.assertEqual(list(path), list(pb.WINDOWS))
        self.assertEqual([pb.cost(self.curves['base'][b.name], b.start, b.end) for b, _ in path.values()],
                         [14305769, 17336113, 403434352, 3765148597, 11677726926])
        for key, levels, total in [('rebirth', [10, 50, 50], 6863281), ('trans', [10, 50, 70], 16914065)]:
            jobs = path[key].jobs
            self.assertEqual([job.end for job in jobs], levels)
            self.assertEqual(sum(self.curves['job'][job.name][-1] for job in jobs), total)
        self.assertEqual(self.curves['job']['Rune_Knight_T'][-1], 8433833457)
        self.assertIsNone(path['to145'].jobs[0].end)
        self.assertIsNone(path['to175'].jobs[0].end)
        self.assertIsNone(path['fourth'].jobs[0].start)
        with redirect_stdout(io.StringIO()) as out:
            pb.budgets(self.curves)
        self.assertIn('待采样', out.getvalue())
        self.assertIn('>20', out.getvalue())
        self.assertIn('首次成功使用', out.getvalue())
        self.assertNotIn('next', out.getvalue())

    def test_expanded_do_not_inherit_rebirth_or_summoner_job70(self):
        for route in set(pb.ROUTES) - {'regular'}:
            path = pb.stages(self.curves, route)
            self.assertNotIn('trans', path)
            self.assertEqual(path['fourth'].jobs[0].end, 60 if route == 'summoner' else 70)
        self.assertEqual(self.curves['job']['Star_Gladiator'][-1], 11198800)
        self.assertEqual(self.curves['job']['Soul_Linker'][-1], 5610400)
        for route in ('gun', 'kagerou', 'oboro'):
            self.assertEqual(pb.stages(self.curves, route)['pre99'].jobs[-1].end, 70)
        sn = pb.stages(self.curves, 'super')
        self.assertEqual(sn['novice45'].base.end, 45)
        self.assertEqual(sn['pre99'].jobs[-1].end, 99)
        self.assertEqual(self.curves['job']['Summoner'][-1], 591034159)
        self.assertEqual(self.curves['base']['Summoner'][-1], 16232365646)
        self.assertIsNone(pb.stages(self.curves, 'summoner')['to145'].jobs[0].start)

    def test_combat_only_current_coefficient_and_gates(self):
        self.row['base']['current'] = 2
        report = self.result()
        self.assertIn('合成', report['source'])
        self.assertEqual(report['total_6_9h'], '未齐')
        seg = report['segments']['rebirth']
        self.assertEqual(seg['target_combat_min'], 40)
        self.assertAlmostEqual(seg['base']['per_combat_min'], (14305769 - 100) / 50)
        self.assertEqual(seg['base']['next'], 2.5)
        self.assertEqual(seg['job']['raw'], 0.75)
        self.assertEqual(seg['job']['next'], 1)
        self.assertEqual(seg['lag_min'], 25)
        self.assertNotIn('lag_20min', seg)
        self.assertNotIn('first_skill_15min', seg)

    def test_round_clamps_and_total_floor(self):
        self.row.pop('gates_min')
        self.row.update(combat_min=200, noncombat_min=0)
        self.row['base'].update(current=2, active_min=200)
        self.row['job'].update(current=3, active_min=10)
        seg = self.result()['segments']['rebirth']
        self.assertEqual((seg['base']['correction'], seg['base']['next']), (3, 6))
        self.assertEqual((seg['job']['correction'], seg['job']['next']), (0.5, 1.5))
        self.assertFalse(seg['in_window'])

    def test_no_target_no_eligible_or_missing_line_no_recommendation(self):
        self.row.pop('target_min')
        self.row.pop('job')
        seg = self.result()['segments']['rebirth']
        self.assertNotIn('job', seg)
        self.assertIn('per_combat_min', seg['base'])
        self.assertNotIn('next', seg['base'])
        self.row['target_min'] = 60
        self.row['base'].update(eligible=0, fixed=14305769)
        self.assertNotIn('next', self.result()['segments']['rebirth']['base'])
        self.sample['segments'] = []
        with self.assertRaises(ValueError):
            self.result()

    def test_observed_job_breakpoints_and_partial_levels(self):
        # Synthetic endpoints, not assumptions about Job at B145/B175.
        rows = [{'stage': 'to145', 'combat_min': 80, 'noncombat_min': 10, 'target_min': 90,
                 'job': {'levels': [1, 2], 'carry': [0, 25], 'eligible': 12800, 'fixed': 25, 'current': 1},
                 'base': {'levels': [99, 145], 'carry': [0, 100], 'eligible': 403434452, 'fixed': 0, 'current': 2}},
                {'stage': 'to175', 'combat_min': 90, 'noncombat_min': 0, 'target_min': 100,
                 'job': {'levels': [2, 3], 'carry': [25, 0], 'eligible': 16359, 'fixed': 0, 'current': 2}}]
        self.sample['segments'] = rows
        result = self.result()['segments']
        self.assertEqual(result['to145']['job']['need'], 12825)
        self.assertEqual(result['to145']['base']['need'], 403434352)
        self.assertAlmostEqual(result['to145']['base']['next'], 2 * 403434352 / 403434452)
        self.assertAlmostEqual(result['to175']['job']['next'], 1.8)
        rows[1]['job'].update(carry=[0, 0], eligible=16384)
        with self.assertRaisesRegex(ValueError, '不连续'):
            self.result()

    def test_missing_segment_cannot_hide_reversed_progress(self):
        self.sample['segments'] = [
            {'stage': 'to145', 'combat_min': 75, 'noncombat_min': 5,
             'job': {'levels': [1, 2], 'eligible': 12800, 'fixed': 0, 'current': 1}},
            {'stage': 'fourth', 'combat_min': 110, 'noncombat_min': 0, 'target_min': 120,
             'job': {'levels': [1, 70], 'eligible': 8433833457, 'fixed': 0, 'current': 1}},
        ]
        with self.assertRaisesRegex(ValueError, '进度倒退'):
            self.result()

    def test_target_level_excludes_overflow_and_other_exp(self):
        need = 403434352 - 250
        base = {'levels': [99, 145], 'carry': [250, 125], 'fixed': 10000,
                'eligible': need + 125 - 10000, 'current': 2}
        self.sample['segments'] = [{'stage': 'to145', 'combat_min': 75, 'noncombat_min': 10,
                                    'target_min': 80, 'base': base}]
        result = self.result()['segments']['to145']['base']
        self.assertEqual(result['need'], need)
        self.assertAlmostEqual(result['next'], 2 * (need - 10000) / (base['eligible'] / 75) / 70)
        base.update(fixed=need, eligible=125)
        self.assertNotIn('next', self.result()['segments']['to145']['base'])

    def test_fourth_active_success_only(self):
        row = {'stage': 'fourth', 'combat_min': 110, 'noncombat_min': 30, 'fourth_completed': True}
        self.sample['segments'] = [row]
        self.assertEqual(self.result()['segments']['fourth']['first_skill_15min'], '未记录')
        for minutes in (0, 15, 15.1):
            row['first_fourth_active_success_min'] = minutes
            report = self.result()
            seg = report['segments']['fourth']
            self.assertIs(seg['first_skill_15min'], minutes <= 15)
            self.assertEqual(seg['first_fourth_active_success_min'], minutes)
            self.assertEqual(seg['elapsed_min'], 140)
            self.assertNotIn('total_min', report)
            self.assertNotIn('cumulative_min', seg)
        for completed in (False, 1, 'yes'):
            with self.subTest(completed=completed), self.assertRaises(ValueError):
                row['fourth_completed'] = completed
                self.result()
        row.pop('fourth_completed')
        with self.assertRaises(ValueError):
            self.result()

    def test_old_learning_attempts_and_nonterminal_evidence_rejected(self):
        for stage in ('rebirth', 'fourth'):
            row = {'stage': stage, 'combat_min': 50, 'noncombat_min': 10}
            if stage == 'fourth':
                row['fourth_completed'] = True
            for field in ('first_skill_min', 'first_fourth_active_attempt_min'):
                with self.subTest(stage=stage, field=field), self.assertRaises(ValueError):
                    self.sample['segments'] = [dict(row, **{field: 12})]
                    self.result()
        for field, value in [('fourth_completed', True), ('first_fourth_active_success_min', 12),
                             ('extra_grind_min', 21)]:
            with self.subTest(field=field), self.assertRaises(ValueError):
                self.sample['segments'] = [dict(self.row, **{field: value})]
                self.result()

    def test_only_pure_final_grind_over_twenty(self):
        row = {'stage': 'fourth', 'combat_min': 110, 'noncombat_min': 30, 'fourth_completed': True,
               'gates_min': [90, 130]}
        self.sample['segments'] = [row]
        self.assertEqual(self.result()['segments']['fourth']['lag_20min'], '未记录')
        for gates, grind, expected in [([90, 110], 20, '正常'), ([90, 130], 20, '正常'),
                                       ([90, 130], 20.1, 'Job 滞后'), ([110.1, 90], 20.1, 'Base 滞后'),
                                       ([110, 110], 0, '正常')]:
            with self.subTest(gates=gates, grind=grind):
                row.update(gates_min=gates, extra_grind_min=grind)
                seg = self.result()['segments']['fourth']
                self.assertEqual(seg['lag_min'], round(abs(gates[0] - gates[1]), 1))
                self.assertEqual(seg['extra_grind_min'], grind)
                self.assertEqual(seg['lag_20min'], expected)

    def test_impossible_grind_or_invalid_minutes_rejected(self):
        row = {'stage': 'fourth', 'combat_min': 110, 'noncombat_min': 30, 'fourth_completed': True}
        for field in ('extra_grind_min', 'first_fourth_active_success_min'):
            for value in (True, -1, float('inf')):
                with self.subTest(field=field, value=value), self.assertRaises(ValueError):
                    self.sample['segments'] = [dict(row, gates_min=[90, 130], **{field: value})]
                    self.result()
        base = {'levels': [175, 200], 'eligible': 11677726926, 'fixed': 0, 'current': 1, 'active_min': 105}
        job = {'levels': [1, 70], 'eligible': 8433833457, 'fixed': 0, 'current': 1, 'active_min': 110}
        for change in [{}, {'gates_min': [90, 110]}, {'gates_min': [0, 130], 'combat_min': 20,
                       'noncombat_min': 120}, {'gates_min': [105, 130], 'base': base},
                       {'gates_min': [105, 130], 'base': base, 'job': job}]:
            with self.subTest(change=change), self.assertRaises(ValueError):
                self.sample['segments'] = [dict(row, extra_grind_min=20.1, **change)]
                self.result()

    def test_twenty_minute_gap_cannot_hide_more_grind(self):
        self.sample['segments'] = [{'stage': 'fourth', 'combat_min': 110, 'noncombat_min': 30,
                                    'fourth_completed': True, 'gates_min': [40, 60],
                                    'extra_grind_min': 20.0000000001}]
        with self.assertRaises(ValueError):
            self.result()

    def test_job_already_capped_at_stage_start(self):
        for route, cap in (('regular', 70), ('summoner', 60)):
            with self.subTest(route=route):
                job = {'levels': [cap, cap], 'eligible': 0, 'fixed': 0, 'current': 1, 'active_min': 0}
                row = {'stage': 'fourth', 'combat_min': 110, 'noncombat_min': 30, 'job': job,
                       'fourth_completed': True, 'gates_min': [110, 0], 'extra_grind_min': 25}
                self.sample.update(route=route, segments=[row])
                self.assertEqual(self.result()['segments']['fourth']['lag_20min'], 'Base 滞后')
                row.update(gates_min=[65, 115])
                job['active_min'] = 110
                with self.assertRaises(ValueError):
                    self.result()

    def test_total_requires_all_stages_and_actual_fourth_not_only_gates(self):
        for total in (359, 360, 540, 541):
            rows = [{'stage': key, 'combat_min': total - 310 if i == 4 else 75,
                     'noncombat_min': 10 if i == 4 else 0} for i, key in enumerate(pb.WINDOWS)]
            self.sample['segments'] = rows
            rows[-1].update(gates_min=[30, 40])
            for flags in ({}, {'fourth_completed': False}):
                rows[-1].update(flags)
                report = self.result()
                self.assertNotIn('total_min', report)
                self.assertEqual(report['total_6_9h'], '未齐')
                self.assertEqual(report['segments']['fourth']['first_skill_15min'], '未记录')
            rows[-1].update(fourth_completed=True, first_fourth_active_success_min=15)
            report = self.result()
            self.assertEqual(report['total_min'], total)
            self.assertEqual(report['total_6_9h'], 360 <= total <= 540)
            self.assertEqual([s['cumulative_min'] for s in report['segments'].values()],
                             [75, 150, 225, 300, total])
            del rows[2]
            report = self.result()
            self.assertNotIn('total_min', report)
            self.assertNotIn('cumulative_min', report['segments']['fourth'])

    def test_example_and_expanded_full_paths(self):
        report = pb.calibrate(self.curves, pb.example(self.curves))
        self.assertIn('合成示例', report['source'])
        self.assertEqual(report['total_min'], 455)
        self.assertIs(report['segments']['fourth']['first_skill_15min'], True)
        for route in set(pb.ROUTES) - {'regular'}:
            with self.subTest(route=route):
                rows = [{'stage': key, 'combat_min': 85, 'noncombat_min': 5}
                        for key in pb.stages(self.curves, route)]
                rows[-1].update(fourth_completed=True, first_fourth_active_success_min=15.1,
                                gates_min=[80, 50], extra_grind_min=20.1)
                report = pb.calibrate(self.curves, {'source': 'synthetic', 'route': route, 'segments': rows})
                self.assertEqual(report['total_min'], 90 * len(rows))
                self.assertEqual(report['total_6_9h'], '未指定目标')
                self.assertNotIn('in_window', report['segments']['fourth'])
                self.assertIs(report['segments']['fourth']['first_skill_15min'], False)
                self.assertEqual(report['segments']['fourth']['lag_20min'], 'Base 滞后')

    def test_invalid_input_fails_closed(self):
        for field, value in [('eligible', 1), ('eligible', True), ('fixed', -1), ('levels', [1, 98]),
                             ('current', 0.9), ('current', float('inf')), ('carry', [0, 1]), ('active_min', 51)]:
            with self.subTest(field=field, value=value), self.assertRaises(ValueError):
                self.row['base'] = dict(pb.example(self.curves)['segments'][0]['base'], **{field: value})
                self.result()
        for change in [{'target_min': 80}, {'noncombat_min': 50}, {'gates_min': [0, 0]},
                       {'combat_min': float('nan')}, {'stage': 'pre99'}, {'name': 'unexpected'}]:
            with self.subTest(change=change), self.assertRaises(ValueError):
                self.sample = pb.example(self.curves)
                self.sample['segments'][0].update(change)
                self.result()
        self.sample = pb.example(self.curves)
        self.sample['segments'].append(self.sample['segments'][0])
        with self.assertRaisesRegex(ValueError, '重复'):
            self.result()


if __name__ == '__main__':
    unittest.main()
