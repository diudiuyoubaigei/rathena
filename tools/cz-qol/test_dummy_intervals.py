#!/usr/bin/env python3
"""Offline personal-dummy display contracts and examples; no server or script VM."""
from pathlib import Path
import unittest

NPC = (Path(__file__).resolve().parents[2] / 'npc/custom/cz/cz_adventure.txt').read_text(encoding='utf8')
TRIAL = NPC.split('L_Trial:', 1)[1].split('L_Status:', 1)[0]
REPORT = TRIAL.split('S_TrialReport:', 1)[1].split('S_TrialLine:', 1)[0]
CUMULATIVE, PARTS = REPORT.split('if (.@mode || !.@trial_closed) return;')


def rows(totals, closed, kind=1, records=(0,) * 9):
    """Model with leading zeroes: (start, end, damage, DPS, optional signed gaps)."""
    a, b, c = records[(kind - 1) * 3:kind * 3]
    base = (0, a, b, c)
    previous = start = 0
    result = []
    for i, end in enumerate((10, 30, 60)[:closed]):
        damage = totals[i] - previous
        avg = damage // (end - start)
        gaps = None
        if 0 < a <= b <= c:
            other = base[i + 1] - base[i]
            gaps = (damage - other, avg - other // (end - start))
        result.append((start, end, damage, avg, gaps))
        previous, start = totals[i], end
    return result


class DummyIntervals(unittest.TestCase):
    def test_single_snapshot_admin_only(self):
        self.assertEqual(REPORT.count('cz_dummy_result('), 1)
        self.assertIn('.@trial_kind < 1 || .@trial_kind > 3 || .@trial_closed < 0 || .@trial_closed > 3', CUMULATIVE)
        self.assertIn('.@trial_damage[0] <= 0 || .@trial_damage[1] < .@trial_damage[0] || .@trial_damage[2] < .@trial_damage[1]', CUMULATIVE)
        self.assertIn('setarray .@sec[0], 10, 30, 60;', CUMULATIVE)
        self.assertNotRegex(REPORT, r'\b(select|next|sleep2?|addtimer|setunitdata|attachrid)\b|copyarray @|cleararray @')
        self.assertNotRegex(PARTS, r'@cz_|dispbottom|announce|callsub|sprintf')
        for text in ('分段只算段内新增实伤', '停手也继续计时', '含起点、不含终点', '整段停手就是 0', '较同段基准'):
            self.assertIn(text, TRIAL)
        self.assertEqual(TRIAL.encode('gbk').decode('gbk'), TRIAL)

    def test_closed_segment_math_and_signed_display(self):
        code = ' '.join(PARTS.split())
        self.assertIn('.@start = 0; .@previous = 0; for (.@i = 0; .@i < .@trial_closed; .@i++) { '
                      '.@duration = .@sec[.@i] - .@start; .@part = .@trial_damage[.@i] - .@previous; '
                      '.@avg = .@part / .@duration;', code)
        self.assertIn('.@start + "～" + .@sec[.@i] + " 秒：新增实伤 " + callfunc("F_InsertComma", .@part) '
                      '+ "，平均 DPS " + callfunc("F_InsertComma", .@avg);', code)
        self.assertIn('if (.@compare) { .@base_part = .@ref[.@i + 1] - .@ref[.@i]; '
                      '.@gap = .@part - .@base_part; .@dps_gap = .@avg - .@base_part / .@duration;', code)
        for v in ('.@gap', '.@dps_gap'):
            self.assertIn(f'({v} >= 0 ? "+" : "") + {v}', code)
        self.assertIn('} mes .@msg$; .@start = .@sec[.@i]; .@previous = .@trial_damage[.@i]; }', code)

    def test_sealed_only_idle_and_rounding(self):
        records = (1, 2, 3, 19, 39, 39, 100, 110, 120)
        for closed in range(4):
            self.assertEqual(rows((20, 39, 39), closed, 2, records), [
                (0, 10, 20, 2, (1, 1)), (10, 30, 19, 0, (-1, -1)), (30, 60, 0, 0, (0, 0))][:closed])
        self.assertEqual(rows((10, 10, 999), 2)[-1], (10, 30, 0, 0, None))
        for bad in ((0, 40, 70), (-1, 2, 3), (30, 29, 60), (10, 30, 0)):
            self.assertEqual(rows((1, 21, 51), 3, 3, records[:6] + bad)[-1], (30, 60, 30, 1, None))

    def test_large_deltas_and_next_run(self):
        n = 135_000_000_000
        records = (5, 5, n + 5) + (0,) * 6
        self.assertEqual(rows((5, n + 5, n + 5), 3, 1, records)[1:], [
            (10, 30, n, n // 20, (n, n // 20)), (30, 60, 0, 0, (-n, -n // 30))])
        self.assertEqual(rows((8, 8, 8), 1, 2, records), [(0, 10, 8, 0, None)])


if __name__ == '__main__':
    unittest.main()
