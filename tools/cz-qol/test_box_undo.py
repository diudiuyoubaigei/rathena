#!/usr/bin/env python3
"""Source contracts and independent replays of the three NPC maps, not a script VM."""
import json
import re
import unittest

if __package__:
    from .test_game_hall import SOURCE, array, function, section, solve
else:
    from test_game_hall import SOURCE, array, function, section, solve


PLAY = section('L_Soko')
MENU = '上:下:左:右:重来:不玩了'
ROWS = [json.loads('[' + row + ']') for row in re.findall(
    r'setarray [.]@row[$]\[0\], ([^;]+);', function('F_CzSokoLoad'))]
DIRECTIONS = list(zip(array(PLAY, '.@dx', 1), array(PLAY, '.@dy', 1)))


class Round:
    def __init__(self, rows):
        cells = ''.join(rows)
        self.width = len(rows[0])
        self.floor = {i for i, ch in enumerate(cells) if ch != '#'}
        self.goals = {i for i, ch in enumerate(cells) if ch in '.*'}
        self.boxes = {i for i, ch in enumerate(cells) if ch in '$*'}
        self.player = cells.index('@')
        self.history = []
        self.steps = 0

    def state(self):
        return self.player, frozenset(self.boxes)

    def move(self, choice):
        if self.boxes == self.goals:
            return
        undo = choice == 7
        if undo:
            if not self.history:
                return
            choice = self.history.pop()
        dx, dy = DIRECTIONS[abs(choice) - 1]
        delta = dy * self.width + dx
        dest = self.player + delta
        if undo:
            if choice < 0:
                self.boxes.remove(dest)
                self.boxes.add(self.player)
            self.player -= delta
            return
        if dest not in self.floor:
            return
        if dest in self.boxes:
            beyond = dest + delta
            if beyond not in self.floor or beyond in self.boxes:
                return
            self.boxes.remove(dest)
            self.boxes.add(beyond)
            choice = -choice
        self.history = (self.history + [choice])[-32:]
        self.player = dest
        self.steps += 1


class BoxUndo(unittest.TestCase):
    def test_guarded_protocol_restart_and_no_side_effects(self):
        self.assertEqual(SOURCE.encode('gbk').decode('gbk'), SOURCE)
        self.assertIn('while (1) { if (!.@steps) deletearray .@undo; .@depth = getarraysize(.@undo); '
                      'clear; callsub L_SokoShow; mes "已走 " + .@steps + " 步。把所有箱子（□）推到目标（○）上。" '
                      '+ (.@depth ? "可退 " + .@depth + " 步，步数不减。" : ""); '
                      f'if (.@depth) {{ .@m = select("{MENU}:退一步"); if (.@m == 7) {{', PLAY)
        self.assertIn(f'continue; }} }} else .@m = select("{MENU}"); if (.@m < 1 || .@m > 5) return; '
                      'if (.@m == 5) { callfunc "F_CzSokoLoad", .@lv; .@steps = 0; continue; }', PLAY)
        self.assertEqual(re.findall(r'[.]@steps(?: [+-]?= [^;]+|[+][+]|--);', PLAY),
                         ['.@steps = 0;', '.@steps = 0;', '.@steps++;'])
        before, won = PLAY.split('if (.@done) { ')
        self.assertTrue(won.endswith('cz_soko_wins++; if (!cz_soko_best[.@lv] || .@steps < cz_soko_best[.@lv]) '
                                     'cz_soko_best[.@lv] = .@steps; callsub L_Win; next; return; } } return;'))
        self.assertNotIn('select(', won)
        code = re.sub(r'"[^"]*"|[.]@\w+', '', before)
        self.assertEqual(set(re.findall(r'[@#$.a-zA-Z_]\w*', code)), set('''select if return callfunc setarray while
            deletearray getarraysize clear callsub L_SokoShow mes else continue for
            @sk_px @sk_py @sk_w @sk_h @sk_box @sk_wall @sk_goal'''.split()))

    def test_only_successful_moves_enter_the_signed_stack(self):
        undo = PLAY.split('if (.@m == 7) { ')[1].split(' } } else .@m')[0]
        self.assertEqual(undo, '.@last = .@undo[.@depth - 1]; deletearray .@undo[.@depth - 1]; '
                         'if (.@last < 0) { .@last = -.@last; .@n = @sk_py * @sk_w + @sk_px; '
                         '@sk_box[.@n + .@dy[.@last] * @sk_w + .@dx[.@last]] = 0; @sk_box[.@n] = 1; } '
                         '@sk_px -= .@dx[.@last]; @sk_py -= .@dy[.@last]; continue;')
        self.assertIn('if (@sk_wall[.@n]) continue; if (@sk_box[.@n]) {', PLAY)
        self.assertIn('if (@sk_wall[.@b] || @sk_box[.@b]) continue; @sk_box[.@n] = 0; @sk_box[.@b] = 1; '
                      '.@move = -.@m; } else .@move = .@m; if (.@depth == 32) deletearray .@undo[0], 1; '
                      '.@undo[getarraysize(.@undo)] = .@move; @sk_px = .@nx; @sk_py = .@ny; '
                      '.@steps++; .@done = 1;', PLAY)

    def test_every_nonfinal_solution_step_reverses_without_changing_score(self):
        self.assertEqual(len(ROWS), 3)
        for rows in ROWS:
            game = Round(rows)
            path = solve(game.floor, *game.state(), game.goals, game.width)
            for i, direction in enumerate(path):
                before = game.state()
                game.move(direction + 1)
                after = game.state()
                game.move(7)
                self.assertEqual(game.steps, i * 2 + 1)
                if i == len(path) - 1:
                    self.assertEqual(game.boxes, game.goals)
                    self.assertEqual(game.state(), after)
                else:
                    self.assertEqual(game.state(), before)
                    game.move(direction + 1)
                    self.assertEqual(game.state(), after)

    def test_oldest_evicted_blocked_push_ignored_and_no_redo(self):
        game = Round(ROWS[0])
        game.move(1)
        expected = game.state()
        for m in [3, 3] + [4, 3] * 15 + [4]:  # second push hits the wall
            game.move(m)
        self.assertEqual((game.steps, len(game.history)), (33, 32))
        for _ in range(33):
            game.move(7)
        self.assertEqual((game.state(), game.steps, game.history), (expected, 33, []))
        game.move(2)
        game.move(7)
        self.assertEqual((game.state(), game.steps, game.history), (expected, 34, []))

    def test_player_covers_goal_then_undo_restores_the_parked_crate(self):
        game = Round(ROWS[1])
        for m in (1, 1, 2, 4, 4, 4, 1, 1, 3, 3):  # blocked push above first target
            game.move(m)
        parked = game.state()
        game.move(3)
        self.assertIn(game.player, game.goals)
        game.move(7)
        self.assertEqual((game.state(), game.steps), (parked, 10))


if __name__ == '__main__':
    unittest.main()
