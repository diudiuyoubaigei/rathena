#!/usr/bin/env python3
"""Offline memory dialog contracts and synthetic hands; not a script VM."""
from itertools import combinations
from pathlib import Path
import re
import unittest


ROOT = Path(__file__).resolve().parents[2]
RAW = (ROOT / 'npc/custom/cz/cz_games.txt').read_bytes()
NPC = re.sub(r'//.*', '', RAW.decode('utf-8').split('\n}', 1)[0])
MEM, SHOW = (re.sub(r'[ \t\n]+', ' ', part).strip() for part in
             NPC.split('\nL_Memory:')[1].split('\nL_Sudoku:')[0].split('\nL_MemShow:'))
PLAY, RECAP = MEM.rsplit('} clear; ', 1)
STATS, PAIR = re.findall(r'mes sprintf\("([^"]+)"', RECAP)
DECK = '※◆★●▲◎▲◎●★※◆'
PAIRS = [(0, 10), (1, 11), (2, 9), (3, 8), (4, 6), (5, 7)]


def hand(picks, best=0):
    done = set()
    for used, (a, b) in enumerate(picks, 1):
        if not (0 <= a < 12 and 0 <= b < 12) or a == b or {a, b} & done:
            return None
        if DECK[a] == DECK[b]:
            done.update((a, b))
        if len(done) == 12 or used == 14:
            if len(done) == 12 and (not best or used < best):
                best = used
            rows = [PAIR % (DECK[i], i + 1, j + 1) for i, j in combinations(range(12), 2)
                    if i not in done and j not in done and DECK[i] == DECK[j]]
            return STATS % (used, len(done) // 2, len(rows)), best, rows


class MemoryRecap(unittest.TestCase):
    def test_original_board_and_menus_do_not_reveal_answers(self):
        symbols = 'setarray .@sym$[0], "★", "●", "◆", "▲", "◎", "※";'
        self.assertTrue(PLAY.startswith(symbols) and SHOW.startswith(symbols))
        self.assertIn('if (@mm_done[.@i] || .@i == getarg(0) || .@i == getarg(1)) '
                      '.@line$ += .@sym$[@mm_card[.@i]] + "　"; else .@line$ += "■　";', SHOW)
        self.assertEqual(re.findall(r'mes ([^;]+);', SHOW), ['"[翻牌记忆] 找出 6 对相同的图案"',
                         '.@nums$', '.@line$', '"（Ａ、Ｂ、Ｃ 是第 10、11、12 张）"'])
        self.assertEqual(re.findall(r'callsub L_MemShow, ([^;]+);', PLAY), ['-1, -1', '.@a, -1', '.@a, .@b'])
        self.assertEqual(re.findall(r'\.@menu\$ \+= ([^;]+);', PLAY), [
            '(@mm_done[.@i]' + extra + ' ? "" : "第" + (.@i + 1) + "张") + ":"' for extra in ('', ' || .@i == .@a')])
        self.assertEqual(re.findall(r'mes ([^;]+);', PLAY), ['"还能翻 " + .@turns + " 次。"', '"^0000FF配对成功！^000000"',
                         '"不一样，记住它们的位置。"', '"^0000FF全部配对，你赢了！^000000"'])

    def test_completion_only_after_next_and_after_record_update(self):
        self.assertEqual(PLAY.count('break;'), 1)
        self.assertEqual(PLAY.count('callsub L_Win;'), 1)
        self.assertTrue(PLAY.endswith('cz_mem_wins++; if (!cz_mem_best || .@used < cz_mem_best) '
                                      'cz_mem_best = .@used; callsub L_Win; next; break; } next; '))
        self.assertEqual(RECAP, 'mes "[翻牌记忆复盘] " + (.@left ? "次数用完了，下次加油！" : "全部配对！"); '
                         f'mes sprintf("{STATS}", .@used, 6 - .@left / 2, .@left / 2); '
                         'mes "个人最少轮数：" + (cz_mem_best ? cz_mem_best + " 轮" : "暂无纪录"); '
                         'if (.@left && !.@turns) { mes "余牌（A/B/C 对应第10/11/12张）："; '
                         'for (.@i = 0; .@i < 12; .@i++) { if (@mm_done[.@i]) continue; '
                         'for (.@j = .@i + 1; .@j < 12; .@j++) if (!@mm_done[.@j] && @mm_card[.@i] == @mm_card[.@j]) '
                         f'mes sprintf("{PAIR}", .@sym$[@mm_card[.@i]], .@i + 1, .@j + 1); '
                         '} } next; return;')
        self.assertEqual(RAW.decode('utf-8').encode('gbk').decode('gbk').encode('utf-8'), RAW)

    def test_win_on_first_possible_or_final_round_and_keep_better_record(self):
        for misses, best, expected in [(0, 0, 6), (2, 12, 8), (8, 7, 7), (8, 0, 14)]:
            self.assertEqual(hand([(0, 1)] * misses + PAIRS, best),
                             (f'本局用了 {6 + misses} 轮，已配 6 对，未配 0 对。', expected, []))

    def test_losses_in_first_card_order_including_last_turn_match(self):
        rows = ['※：第1张和第11张', '◆：第2张和第12张', '★：第3张和第10张',
                '●：第4张和第9张', '▲：第5张和第7张', '◎：第6张和第8张']
        for mask in range(63):
            matches = [pair for i, pair in enumerate(PAIRS) if mask & (1 << i)]
            missing = [row for i, row in enumerate(rows) if not mask & (1 << i)]
            best = 9 if mask else 0
            self.assertEqual(hand([(0, 1)] * (14 - len(matches)) + matches, best),
                             (f'本局用了 14 轮，已配 {len(matches)} 对，未配 {len(missing)} 对。', best, missing))

    def test_exit_or_invalid_pick_never_gets_recap(self):
        for pair in [(12, 1), (1, 12), (1, 1), (0, 1), (1, 10), (-1, 1), (1, 254)]:
            self.assertIsNone(hand([PAIRS[0]] + [(1, 2)] * 12 + [pair]))


if __name__ == '__main__':
    unittest.main()
