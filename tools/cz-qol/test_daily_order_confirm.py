#!/usr/bin/env python3
"""Offline script contracts for the board's active daily order. No NPC VM or player data."""
from pathlib import Path
import re
import unittest


SOURCE = (Path(__file__).resolve().parents[2] / 'npc/custom/cz/cz_board.txt').read_text(encoding='utf-8')
BOARD = re.sub(r'//.*', '', SOURCE)
DAILY = BOARD.split('mes "[每日三选一]";', 1)[1].split('L_Trail:')[0]
OFFER, ACTIVE = DAILY.split('\n\t}\n', 2)[1:]
VIEW, MENU = ACTIVE.split('.@choice = select("保留任务:放弃并清空本单进度:交付");')
BEFORE, PREVIEWS = MENU.split('if (.@choice == 3) {')
DELIVER, REST = PREVIEWS.split('} else {')
DROP, AFTER = REST.split('\n\t}', 1)
CHECK, REST = AFTER.split('if (.@choice == 2) {')
RESET, CLAIM = REST.split('}', 1)
FINAL, PAY = CLAIM.split('#cz_board_paid = .@day;')


class DailyOrderConfirm(unittest.TestCase):
    def test_current_order_and_original_limits(self):
        self.assertEqual(SOURCE.encode('gbk').decode('gbk'), SOURCE)
        self.assertIn('if (#cz_board_paid >= .@day)', DAILY)
        self.assertIn('setarray .@need[1], 12, 3, 1;', OFFER)
        for key, value in [('cid', 'getcharid(0)'), ('aid', 'getcharid(3)'),
                           ('paid', '#cz_board_paid'), ('hits', 'cz_day_hits')]:
            self.assertIn(f'.@{key} = {value};', VIEW)
        self.assertIn('if (.@cid <= 0 || .@aid <= 0 || .@kind < 1 || .@kind > 3 || '
                      '.@kind != callfunc("F_CzDayKind", .@day)) goto L_Refresh;', VIEW)
        self.assertIn('if (.@hits < 0 || .@hits > .@need[.@kind]) goto L_Refresh;', VIEW)
        self.assertIn('mes callfunc("F_CzOrderStatus");\n\tnext;', VIEW)

    def test_only_explicit_actions_on_a_fresh_single_order(self):
        self.assertTrue(BEFORE.strip().startswith('if (.@choice == 1) close;\n\t'
                        'if (.@choice != 2 && .@choice != 3) goto L_Refresh;'))
        guards = ('if (.@day != gettime(DT_YYYYMMDD) || #cz_board_paid >= .@day || '
                  '.@kind != callfunc("F_CzDayKind", .@day)) goto L_Refresh; '
                  'if (getcharid(0) != .@cid || getcharid(3) != .@aid || Hp <= 0 || '
                  '#cz_board_paid != .@paid || cz_day_hits != .@hits) goto L_Refresh; '
                  'if ((cz_day_hunt == .@day) + (cz_day_life == .@day) + (cz_day_instance == .@day) != 1) goto L_Refresh;')
        self.assertIn(guards, ' '.join(BEFORE.split()))
        self.assertEqual(guards, ' '.join(CHECK.split()))
        self.assertIn('mes "条件或进度有变，请重新查看委托板。";\n\tclose;', BOARD)

    def test_both_dialogs_show_progress_and_default_to_keep(self):
        self.assertIn('.@task$ = .@kind == 1 ? "狩猎" : (.@kind == 2 ? "生活" : "副本");', BEFORE)
        self.assertIn('.@order$ = .@task$ + " " + .@hits + "/" + .@need[.@kind];', BEFORE)
        self.assertEqual(ACTIVE.count('select('), 3)
        for branch, action in [(DROP, '放弃'), (DELIVER, '交付')]:
            self.assertIn('+ .@order$', branch)
            self.assertTrue(branch.strip().endswith(f'if (select("保留任务:确认{action}本单") != 2) close;'))
        self.assertIn('放弃将清空本单全部进度，无法恢复。', DROP)
        self.assertEqual(' '.join(RESET.split()), 'callfunc "F_CzDayReset"; mes "已撤下，可重新选择。"; close;')

    def test_missing_work_stops_before_delivery_preview(self):
        self.assertTrue(' '.join(DELIVER.split()).startswith('if (cz_day_hits < .@need[.@kind]) { '
                        'mes "还差 " + (.@need[.@kind] - cz_day_hits) + " 次。"; close; }'))
        steps = ['.@saved_week = cz_board_week;', '.@mask = cz_board_mask;',
                 'if (.@week != callfunc("F_CzWeekStart") || .@mask < 0 || .@mask > 7) goto L_Refresh;',
                 '.@recorded = .@saved_week == .@week && (.@mask & (1 << (.@kind - 1)));',
                 '已完成：', '恢复生命和魔力', '本周足迹：', '.@recorded ?', '确认交付本单']
        self.assertEqual(steps, sorted(steps, key=DELIVER.index))
        self.assertEqual(' '.join(FINAL.split()),
                         'if (.@choice != 3 || cz_day_hits != .@need[.@kind] || .@week != callfunc("F_CzWeekStart")) '
                         'goto L_Refresh; if (cz_board_week != .@saved_week || cz_board_mask != .@mask) goto L_Refresh;')

    def test_no_write_before_confirmation_or_new_reward(self):
        preview = VIEW + BEFORE + DELIVER + DROP + CHECK + FINAL
        writes = re.findall(r'([.@#$]*\w+\$?)\s*(?:[-+*/|&]?=(?!=)|\+\+|--)', preview)
        self.assertTrue(writes and all(key.startswith('.@') for key in writes), writes)
        self.assertNotIn('F_CzDayReset', preview)
        self.assertNotRegex(ACTIVE, r'\b(?:getexp2?|getitem\w*|delitem\w*|Zeny|query_sql|set\w*|attachrid|'
                            r'detachrid|callsub|atcommand|doevent|sleep2?)\b')
        self.assertEqual(BOARD.count('#cz_board_paid = .@day;'), 1)
        self.assertEqual(ACTIVE.count('callfunc "F_CzDayReset";'), 2)
        self.assertEqual(ACTIVE.count('percentheal'), 1)
        self.assertTrue(' '.join(PAY.split()).startswith('callfunc "F_CzDayReset"; if (cz_board_week != .@week) { '
                        'cz_board_week = .@week; cz_board_mask = 0; } cz_board_mask |= 1 << (.@kind - 1); '
                        'cz_board_count++; percentheal 100,100;'))
        self.assertIn('if (getd("$@cz_holiday_" + .index[.@i]) && !cz_season_stamp[.@i]) {\n'
                      '\t\t\tcz_season_stamp[.@i] = .@day;', PAY)


if __name__ == '__main__':
    unittest.main()
