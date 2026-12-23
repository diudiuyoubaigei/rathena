#!/usr/bin/env python3
"""Offline contracts for the board's personal hunt preview and final recheck."""
from pathlib import Path
import re
import unittest


ROOT = Path(__file__).resolve().parents[2]
SOURCE = (ROOT / 'npc/custom/cz/cz_board.txt').read_text(encoding='utf-8')
BOARD = re.sub(r'//.*', '', SOURCE)
STATUS = BOARD.split('F_CzTrailStatus\t{', 1)[1].split('\n}', 1)[0]
TRAIL = BOARD.split('L_Trail:', 1)[1].split('L_Week:', 1)[0]
VIEW, REST = TRAIL.split('select("保留:撤下并清空本单进度:交付")')
CLAIM, OFFER = REST.split('if (!cz_can_train())')
PLAN = BOARD.split('S_Plan:', 1)[1].split('S_Week:', 1)[0]


class TrainingPayoutPreview(unittest.TestCase):
    def test_one_read_only_preview_per_view(self):
        self.assertEqual(SOURCE.encode('gbk').decode('gbk'), SOURCE)
        self.assertEqual(BOARD.count('callfunc("F_CzTrailStatus")'), 3)  # board, hunt and @czorders
        self.assertIn('mes callfunc("F_CzTrailStatus");', VIEW)
        self.assertIn('if (cz_trail_job) mes callfunc("F_CzTrailStatus", 1);', PLAN)
        self.assertIn('if (!getarg(0, 0))', STATUS)
        self.assertIn('if (!cz_trail_job) return "未接取。";', STATUS)
        self.assertNotRegex(STATUS + VIEW, r'Next\w+Exp|BaseLevel|\b(?:getexp2?|select|query_sql|callsub|set\w*)\b')
        writes = re.findall(r'([.@#$]*\w+\$?)\s*(?:[-+*/|&]?=(?!=)|\+\+|--)', STATUS + VIEW)
        self.assertTrue(writes and all(name.startswith('.@') for name in writes), writes)
        self.assertNotRegex(STATUS, r'\b(?:attachrid|detachrid|callfunc|getitem\w*|delitem\w*|doevent|atcommand)\b')
        self.assertRegex(PLAN, r'if \(!cz_trail_job\) \{\s*\.@route = cz_exp_routes\(\);\s*'
                         r'\.@offer = [^;]*NextBaseExp[^;]*NextJobExp[^;]*;\s*\}')

    def test_no_payout_promise_on_changed_job_or_unknown_state(self):
        steps = ['.@changed = cz_trail_job != Class + 1;', '.@bad = cz_trail_hits < 0 || cz_trail_hits > 12;',
                 '旧单不能交付', '进度异常', 'if (cz_trail_hits < 12)', '(12 - cz_trail_hits)',
                 'Hp <= 0 ? "，复活后再交付', 'cz_trail_base < 0 || cz_trail_exp < 0 || (!cz_trail_base && !cz_trail_exp)',
                 '接单定额异常，无法试算', '已锁经验：基础 " + cz_trail_base + "，职业 " + cz_trail_exp',
                 'if (.@changed || .@bad) return .@text$;', '.@route = cz_exp_routes();',
                 'if (.@route < 0 || .@route > 7) return', '等级上限未知，无法试算', '按当前上限试算']
        self.assertEqual(steps, sorted(steps, key=STATUS.index))
        self.assertNotIn('可领取', STATUS)

    def test_incomplete_dead_and_zero_value_have_distinct_advice(self):
        self.assertIn('if (.@changed && !.@bad) .@text$ += "旧单剩余 " + (12 - cz_trail_hits)', STATUS)
        self.assertIn('Hp <= 0 ? "，请先复活。" : (cz_can_train() ? "。" : "，暂不计数。")', STATUS)
        self.assertIn('.@where$ = Hp <= 0 ? "请先复活。"', PLAN)
        self.assertIn('接单定额异常，无法试算，请勿交付。', STATUS)
        self.assertRegex(STATUS, r'if \(cz_trail_hits < 12\) \.@text\$ \+= "尚不能交付。";\s*'
                         r'else if \(Hp > 0 && [^;]+\)\s*\.@text\$ \+= "按此交付只结单，不发经验。";')

    def test_route_bits_match_the_map_server(self):
        script = (ROOT / 'src/map/script.cpp').read_text(encoding='utf-8')
        binding = script.split('BUILDIN_FUNC(cz_exp_routes)', 1)[1].split('\n}', 1)[0]
        self.assertIn('script_pushint(st, (pc_is_maxbaselv(sd) ? 0 : 1) | (pc_is_maxjoblv(sd) ? 0 : 2) | '
                      '(pc_is_trait_job(sd->class_) ? 4 : 0));', ' '.join(binding.split()))

    def test_locked_tracks_and_fresh_grants_use_the_same_cap_bits(self):
        preview = re.findall(r'\.@(base|job)\$ = \(\.@route & (\d)\) \? "" \+ (cz_trail_\w+) : "0（满级）";', STATUS)
        grant = re.findall(r'\.@[bj] = \(\.@route & (\d)\) \? (cz_trail_\w+) : 0;', CLAIM)
        self.assertEqual(preview, [('base', '1', 'cz_trail_base'), ('job', '2', 'cz_trail_exp')])
        self.assertEqual(grant, [(bit, key) for _, bit, key in preview])
        zero = re.findall(r'!\(\(\.@route & (\d)\) && (cz_trail_\w+)\)', STATUS)
        self.assertEqual(zero, grant)
        for base, job in [(127, 31), (0, 31), (127, 0)]:
            locked = {'cz_trail_base': base, 'cz_trail_exp': job}
            for mask in range(8):  # bit 4 is unrelated to the hunt payout
                payout = tuple(locked[key] if mask & int(bit) else 0 for bit, key in grant)
                self.assertEqual(payout, [(0, 0), (base, 0), (0, job), (base, job)][mask % 4])
                self.assertEqual(all(not (mask & int(bit) and locked[key]) for bit, key in zero), not any(payout))
        self.assertIn('两项均为 0 时只结单', VIEW)

    def test_only_explicit_actions_on_the_previewed_order(self):
        snapshot, seen = VIEW.split('mes callfunc("F_CzTrailStatus");')
        self.assertIn('next;', seen)
        fields = [('Class', '.@class')] + [('cz_trail_' + key, '.@trail_' + key)
                                           for key in ('job', 'hits', 'base', 'exp')]
        for key, local in fields:
            self.assertIn(f'{local} = {key};', snapshot)
        stale = ' || '.join(f'{key} != {local}' for key, local in fields)
        before_delivery = CLAIM.split('if (.@choice == 3) {', 1)[0]
        self.assertEqual(' '.join(before_delivery.split()),
                         '; if (.@choice == 1) close; if (.@choice != 2 && .@choice != 3) goto L_Refresh; '
                         f'if ({stale}) goto L_Refresh;')

    def test_recheck_then_clear_once_and_grant_only_on_delivery(self):
        steps = ['if (.@choice == 1) close;', 'if (.@choice == 3) {',
                 'if (cz_trail_job != Class + 1 || cz_trail_hits != 12 || Hp <= 0) goto L_Refresh;',
                 'if (cz_trail_base < 0 || cz_trail_exp < 0 || (!cz_trail_base && !cz_trail_exp)) goto L_Refresh;',
                 '.@route = cz_exp_routes();', 'if (.@route < 0 || .@route > 7) goto L_Refresh;',
                 '.@b =', '.@j =', 'cz_trail_job = 0;', 'cz_trail_hits = 0;',
                 'cz_trail_base = 0;', 'cz_trail_exp = 0;', 'if (.@choice == 2)', '已撤下。',
                 'if (.@b > 0 || .@j > 0) getexp2 .@b, .@j;', '结算值']
        self.assertEqual(steps, sorted(steps, key=CLAIM.index))
        self.assertEqual(CLAIM.count('cz_exp_routes()'), 1)
        self.assertRegex(CLAIM, r'}\s*cz_trail_job = 0;\s*cz_trail_hits = 0;\s*cz_trail_base = 0;\s*cz_trail_exp = 0;\s*'
                         r'if \(\.@choice == 2\) \{\s*mes "已撤下。";\s*close;\s*}\s*if \(\.@b > 0')
        self.assertIn('((.@b || .@j) ? "。" : "。本次只结单，不发经验。")', CLAIM)
        self.assertEqual(TRAIL.count('getexp2'), 1)
        self.assertNotRegex(CLAIM, r'Next\w+Exp|cz_can_train|\b(?:next|select|sleep2?)\b')
        self.assertIn('cz_trail_base = .@b;\n\tcz_trail_exp = .@j;\n\tcz_trail_hits = 0;\n\tcz_trail_job = Class + 1;', OFFER)


if __name__ == '__main__':
    unittest.main()
