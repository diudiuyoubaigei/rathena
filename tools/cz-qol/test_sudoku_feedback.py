#!/usr/bin/env python3
"""Offline Sudoku dialog contracts and visible-board checks; not a script VM."""
from itertools import combinations
from pathlib import Path
import re
import unittest


ROOT = Path(__file__).resolve().parents[2]
RAW = (ROOT / 'npc/custom/cz/cz_games.txt').read_bytes()
NPC = re.sub(r'//.*', '', RAW.decode('utf-8').split('\n}', 1)[0])
PLAY, SHOW = (' '.join(part.split()) for part in
              NPC.split('\nL_Sudoku:')[1].split('\nL_Soko:')[0].split('\nL_SdShow:'))


def feedback(board):
    seen = [0] * 5
    dup = 0
    for index, digit in enumerate(board):
        if not digit:
            continue
        r, c = divmod(index, 4)
        box = (r // 2) * 2 + c // 2
        units = (1 << r) | (1 << (4 + c)) | (1 << (8 + box))
        dup |= seen[digit] & units
        seen[digit] |= units
    parts = []
    for k, kind in enumerate('行列宫'):
        nums = '、'.join(str(i + 1) for i in range(4) if dup & (1 << (k * 4 + i)))
        if nums:
            parts.append('第' + nums + kind)
    return '重复：' + ' '.join(parts) if parts else ''


class SudokuFeedback(unittest.TestCase):
    def test_hint_only_after_board_pick_before_number_menu(self):
        # The board parser expects six lines, plus only the old optional warning.
        loop = PLAY.split('.@moves = 0; while (1) { clear; .@hint$ = callsub(L_SdShow); ')[1]
        self.assertNotIn('@sd_sol', loop + SHOW)
        self.assertEqual(re.findall(r'mes ([^;]+);', SHOW),
                         ['"[数独] 每行、每列、每个 2×2 宫都填 1～4"', '.@line$', '"－－＋－－"'])
        board, pick = loop.split('.@pick = select(.@menu$ + "不玩了") - 1; ')
        self.assertTrue(board.endswith('next; return; } mes "^FF0000有重复的数字，再检查一下。^000000"; } '))
        self.assertNotIn('.@hint$', board)
        self.assertEqual(pick, 'if (.@pick < 0 || .@pick >= 16) return; if (@sd_give[.@pick]) return; '
                         'if (.@hint$ != "") mes "^FF0000重复：" + .@hint$ + "^000000"; '
                         '.@d = select("1:2:3:4:清空"); if (.@d < 1 || .@d > 5) return; '
                         '@sd_cur[.@pick] = (.@d == 5) ? 0 : .@d; .@moves++; } return;')

    def test_each_redraw_uses_only_visible_digits_including_givens(self):
        self.assertEqual(re.findall(r'(?<!\.)@\w+', SHOW), ['@sd_cur', '@sd_give'])
        self.assertIn('.@i = .@r * 4 + .@c; .@digit = @sd_cur[.@i]; '
                      '.@line$ += (@sd_give[.@i] ? "^0000FF" + .@fw$[.@digit] + "^000000" : .@fw$[.@digit]); '
                      'if (.@c == 1) .@line$ += "｜"; if (!.@digit) continue; '
                      '.@box = (.@r / 2) * 2 + .@c / 2; '
                      '.@units = (1 << .@r) | (1 << (4 + .@c)) | (1 << (8 + .@box)); '
                      '.@dup |= .@seen[.@digit] & .@units; .@seen[.@digit] |= .@units;', SHOW)
        self.assertIn('if (!.@dup) return ""; setarray .@kind$[0], "行", "列", "宫"; ', SHOW)
        self.assertIn('if (.@dup & (1 << (.@k * 4 + .@i))) '
                      '.@nums$ += (.@nums$ == "" ? "" : "、") + (.@i + 1);', SHOW)
        self.assertTrue(SHOW.endswith('if (.@nums$ != "") .@hint$ += (.@hint$ == "" ? "" : " ") + '
                                      '"第" + .@nums$ + .@kind$[.@k]; } return .@hint$;'))

    def test_every_cell_pair_against_explicit_units(self):
        rows = [range(i, i + 4) for i in (0, 4, 8, 12)]
        cols = [range(i, 16, 4) for i in range(4)]
        boxes = [(0, 1, 4, 5), (2, 3, 6, 7), (8, 9, 12, 13), (10, 11, 14, 15)]
        for a, b in combinations(range(16), 2):
            labels = [f'第{i}{kind}' for kind, units in zip('行列宫', (rows, cols, boxes))
                      for i, unit in enumerate(units, 1) if a in unit and b in unit]
            board = [0] * 16
            for digit in range(1, 5):
                board[a] = board[b] = digit
                self.assertEqual(feedback(board), '重复：' + ' '.join(labels) if labels else '')
                board[b] = digit % 4 + 1
                self.assertEqual(feedback(board), '')

    def test_clear_correct_and_group_simultaneous_duplicates(self):
        board = [1, 0, 0, 4, 0, 4, 1, 0, 0, 0, 4, 0, 4, 0, 0, 1]  # seven givens
        self.assertEqual(feedback(board), '')
        board[1] = 1
        self.assertEqual(feedback(board), '重复：第1行 第1宫')
        board[8] = 1
        self.assertEqual(feedback(board), '重复：第1行 第1列 第1宫')
        board[1] = 0
        self.assertEqual(feedback(board), '重复：第1列')
        board[8] = 2
        self.assertEqual(feedback(board), '')
        longest = feedback([4] * 16)
        self.assertEqual(longest, '重复：第1、2、3、4行 第1、2、3、4列 第1、2、3、4宫')
        self.assertLess(len(('^FF0000' + longest + '^000000').encode('gbk')), 255)
        self.assertEqual(RAW.decode('utf-8').encode('gbk').decode('gbk').encode('utf-8'), RAW)


if __name__ == '__main__':
    unittest.main()
