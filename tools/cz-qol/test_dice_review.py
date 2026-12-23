#!/usr/bin/env python3
"""Offline dice source contracts and synthetic hands; not a script VM."""
from pathlib import Path
import re
import unittest


ROOT = Path(__file__).resolve().parents[2]
SOURCE = (ROOT / 'npc/custom/cz/cz_games.txt').read_text(encoding='utf-8')
NPC = re.sub(r'//.*', '', SOURCE.split('\n}', 1)[0])
DICE = ' '.join(NPC.split('\nL_Dice:')[1].split('\nL_Guess:')[0].split())
START, PLAY = DICE.split('for (.@turn = 1; .@turn <= 5; .@turn++) { ')
PLAY, REVIEW = PLAY.split('} clear; mes "[骰子比大小] 五轮复盘"; ')
LABELS = re.findall(r'"([^"]+)"', START)
ROW = re.search(r'sprintf\("([^"]+)"', PLAY)[1]


def hand(rolls, picks, best=0):
    """An iterator without a spare die catches any draw after quitting."""
    rolls = iter(rolls)
    die = next(rolls)
    rows, score = [], 0
    for turn, pick in enumerate(picks, 1):
        if not 1 <= pick <= 3:
            return None, best
        roll = next(rolls)
        points = (int(roll > die), int(roll < die), 3 * (roll == die))[pick - 1]
        rows.append(ROW % (turn, die, roll, LABELS[pick - 1], points))
        score += points
        die = roll
        if turn == 5:
            return (rows, score), max(best, score)
    return None, best


class DiceReview(unittest.TestCase):
    def test_entry_reset_and_explicit_replay_only(self):
        self.assertIn('case 7: callsub L_Fair; break;', NPC)
        self.assertIn('case 2: callsub L_Dice; break;', NPC.split('\nL_Fair:')[1].split('\nL_Race:')[0])
        self.assertEqual(START, 'setarray .@choice$[1], "更大", "更小", "相同"; while (1) { '
                         '.@score = 0; deletearray .@review$; .@die = rand(1, 6); ')
        self.assertEqual(REVIEW, 'for (.@i = 1; .@i <= 5; .@i++) mes .@review$[.@i]; '
                         'mes "本局总分 " + .@score + " 分，个人最佳 " + cz_dice_best + " 分。"; '
                         'if (select("再来一局:回趣味赛") != 1) return; } return;')
        self.assertEqual(DICE.count('rand('), 2)
        self.assertEqual(DICE.count('select('), 2)

    def test_only_valid_picks_draw_and_score_before_recording(self):
        self.assertIn('.@before = .@score; .@pick = select(.@choice$[1], .@choice$[2], .@choice$[3], "放弃本局"); '
                      'if (.@pick < 1 || .@pick > 4) return; if (.@pick == 4) return; .@roll = rand(1, 6); '
                      '.@answer = (.@roll > .@die ? 1 : (.@roll < .@die ? 2 : 3)); '
                      'if (.@pick == .@answer) .@score += (.@pick == 3 ? 3 : 1); '
                      'if (.@turn == 5 && .@score > cz_dice_best) cz_dice_best = .@score; '
                      f'.@review$[.@turn] = sprintf("{ROW}", .@turn, .@die, .@roll, .@choice$[.@pick], .@score - .@before);', PLAY)
        self.assertTrue(PLAY.endswith('.@die = .@roll; next; '))
        engine = (ROOT / 'src/map/script.cpp').read_text(encoding='utf-8')
        menu = engine.split('BUILDIN_FUNC(select)')[1].split('\n}', 1)[0]
        self.assertIn('st->state = END;', menu.split('sd->npc_menu == 0xff')[1].split('} else')[0])
        self.assertEqual(NPC.count('cz_dice_best = '), 1)
        code = re.sub(r'"[^"]*"|\.@\w+\$?', '', DICE)
        self.assertEqual(set(re.findall(r'[@#$.a-zA-Z_]\w*', code)), set(
            'setarray while deletearray rand for clear mes select if return cz_dice_best sprintf next'.split()))

    def test_misses_keep_actual_pick_and_score_delta(self):
        result, best = hand([2, 6, 4, 4, 1, 5], [1, 2, 3, 3, 2], 4)
        self.assertEqual(result, (['第1轮 2->6，猜更大，+1分', '第2轮 6->4，猜更小，+1分',
                                   '第3轮 4->4，猜相同，+3分', '第4轮 4->1，猜相同，+0分',
                                   '第5轮 1->5，猜更小，+0分'], 5))
        self.assertEqual(best, 5)
        self.assertEqual(SOURCE.encode('gbk').decode('gbk'), SOURCE)
        for row in result[0]:
            self.assertLess(len(row.encode('gbk')), 255)

    def test_abort_on_any_turn_and_fresh_hand_keep_completed_best_only(self):
        for turn in range(1, 6):
            for quit_pick in (0, 4, 5, 255):
                self.assertEqual(hand([1] * turn, [3] * (turn - 1) + [quit_pick], 2), (None, 2))
        (_, score), best = hand([6] * 6, [3] * 5)
        self.assertEqual((score, best), (15, 15))
        (rows, score), best = hand([1] * 6, [1] * 5, best)
        self.assertEqual((score, best), (0, 15))
        self.assertEqual(rows, [f'第{i}轮 1->1，猜更大，+0分' for i in range(1, 6)])


if __name__ == '__main__':
    unittest.main()
