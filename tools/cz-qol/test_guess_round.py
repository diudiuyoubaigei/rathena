#!/usr/bin/env python3
"""Offline seven-guess source contracts and synthetic rounds; not a script VM."""
from collections import defaultdict
from pathlib import Path
import re
import unittest


ROOT = Path(__file__).resolve().parents[2]
SOURCE = (ROOT / 'npc/custom/cz/cz_games.txt').read_text(encoding='utf-8')
NPC = re.sub(r'//.*', '', SOURCE.split('\n}', 1)[0])
FAIR = ' '.join(NPC.split('\nL_Fair:')[1].split('\nL_Race:')[0].split())
GUESS = ' '.join(NPC.split('\nL_Guess:')[1].split('\nL_Win:')[0].split())
START, PLAY = GUESS.split('while (.@tries < 7) { ')
PLAY, RESULT = PLAY.split('} clear; mes "[七次猜数] "')


def round_state(answer, inputs, best=0):
    """Only accepted guesses consume a turn. No input left models a pending dialog."""
    low, high = 1, 100
    history = []
    for raw in inputs:
        guess = max(0, min(raw, 100))
        if raw != guess or (guess and not low <= guess <= high):
            continue
        if not guess:
            return 'quit', history, (low, high), best
        if guess == answer:
            history.append((guess, '猜中'))
            return 'hit', history, (low, high), min(best or 7, len(history))
        if guess < answer:
            low = guess + 1
            history.append((guess, '偏小'))
        else:
            high = guess - 1
            history.append((guess, '偏大'))
        if len(history) == 7:
            return 'spent', history, (low, high), best
    return 'waiting', history, (low, high), best


class GuessRound(unittest.TestCase):
    def test_original_entry_and_explicit_replay(self):
        self.assertIn('case 7: callsub L_Fair; break;', NPC)
        self.assertIn('switch (select("波利赛（同场预测／退出）:骰子比大小:七次猜数:离开")) { '
                      'case 1: callsub L_Race; break; case 2: callsub L_Dice; break; '
                      'case 3: callsub L_Guess; break; case 4: return;', FAIR)
        self.assertEqual(START, 'while (1) { .@answer = rand(1, 100); .@low = 1; .@high = 100; '
                         '.@tries = 0; .@guess = 0; .@history$ = ""; ')
        self.assertEqual(RESULT, ' + (.@guess == .@answer ? "猜中了！" : "次数用完。"); '
                         'mes "答案是 " + .@answer + "，本局共猜 " + .@tries + " 次。"; '
                         'mes "本局对照：" + .@history$; if (select("再来一局:回趣味赛") != 1) return; } return;')
        self.assertEqual(GUESS.count('rand('), 1)
        self.assertEqual(GUESS.count('select('), 1)
        self.assertEqual(GUESS.count('while ('), 2)

    def test_public_screen_numeric_gate_and_only_score_write(self):
        display, accepted = PLAY.split('.@tries++; ')
        self.assertEqual(display, 'clear; mes "[七次猜数] 还可猜 " + (7 - .@tries) + " 次。"; '
                         'if (.@tries) mes "已猜：" + .@history$; '
                         'mes "候选 " + .@low + "～" + .@high + "，输入整数，0 退出。"; '
                         'if (input(.@guess, 0, 100) != 0 || (.@guess && (.@guess < .@low || .@guess > .@high))) { '
                         'mes "超出范围，不扣次数。"; next; continue; } if (!.@guess) return; ')
        self.assertIn('if (.@guess == .@answer) { if (!cz_guess_best || .@tries < cz_guess_best) '
                      'cz_guess_best = .@tries; .@history$ += .@guess + "猜中"; break; }', accepted)
        self.assertIn('if (.@guess < .@answer) .@low = .@guess + 1; else .@high = .@guess - 1; '
                      '.@history$ += .@guess + (.@guess < .@answer ? "偏小 " : "偏大 ");', accepted)
        self.assertEqual(accepted.count('.@answer'), 3)
        self.assertEqual(NPC.count('cz_guess_best = '), 1)
        self.assertEqual(GUESS.count('input('), 1)
        # Only dialog-local state and the personal best. No rewards, extra prompts,
        # recursive restarts, timeout overrides or bypasses of the loop guard.
        code = re.sub(r'"[^"]*"|\.@\w+\$?', '', GUESS)
        self.assertEqual(set(re.findall(r'[@#$.a-zA-Z_]\w*', code)), set(
            'while rand if else clear mes input next continue return break cz_guess_best select'.split()))

    def test_candidates_exactly_match_indistinguishable_answers(self):
        probes = [50, 25, 75, 12, 37, 62, 87, 1, 100]
        for n in range(len(probes) + 1):
            possible = defaultdict(list)
            for answer in range(1, 101):
                state, history, bounds, best = round_state(answer, probes[:n])
                if state == 'waiting':
                    self.assertEqual(best, 0)
                    possible[tuple(history)].append((answer, bounds))
            for group in possible.values():
                answers = [answer for answer, _ in group]
                for _, (low, high) in group:
                    self.assertEqual(answers, list(range(low, high + 1)))

    def test_clamps_repeats_quit_and_single_candidate_require_real_input(self):
        invalid = [-1, 101, 2147483647, 99, 99, 1, 42]
        self.assertEqual(round_state(100, invalid), ('waiting', [(99, '偏小')], (100, 100), 0))
        self.assertEqual(round_state(100, invalid + [0, 100], 5), ('quit', [(99, '偏小')], (100, 100), 5))
        self.assertEqual(round_state(100, invalid + [100], 5),
                         ('hit', [(99, '偏小'), (100, '猜中')], (100, 100), 2))
        self.assertEqual(round_state(1, [1], 2), ('hit', [(1, '猜中')], (1, 100), 1))

    def test_seventh_hit_or_loss_no_eighth_probe(self):
        guesses = [100, 1, 80, 20, 70, 30, 60, 50]
        state, history, bounds, best = round_state(50, guesses, 4)
        self.assertEqual((state, len(history), history[-1], bounds, best), ('spent', 7, (60, '偏大'), (31, 59), 4))
        for old, expected in [(0, 7), (7, 7), (2, 2)]:
            state, history, _, best = round_state(60, guesses, old)
            self.assertEqual((state, len(history), history[-1], best), ('hit', 7, (60, '猜中'), expected))

    def test_gbk_and_engine_dialog_boundaries(self):
        self.assertEqual(SOURCE.encode('gbk').decode('gbk'), SOURCE)
        for line in ['本局对照：' + '100偏大 ' * 7, '再来一局:回趣味赛']:
            self.assertLess(len(line.encode('gbk')), 255)
        engine = (ROOT / 'src/map/script.cpp').read_text(encoding='utf-8')
        number = engine.split('BUILDIN_FUNC(input)')[1].split('\n}', 1)[0]
        self.assertIn('cap_value(amount,min,max)', number)
        self.assertIn('amount > max ? 1 : amount < min ? -1 : 0', number)
        menu = engine.split('BUILDIN_FUNC(select)')[1].split('\n}', 1)[0]
        self.assertIn('st->state = END;', menu.split('sd->npc_menu == 0xff')[1].split('} else')[0])
        for wait in (number, menu):  # Each back edge requires a new player response.
            self.assertIn('st->state = RERUNLINE;', wait)


if __name__ == '__main__':
    unittest.main()
