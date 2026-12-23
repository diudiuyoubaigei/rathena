#!/usr/bin/env python3
"""Offline game hall source contracts and independent board checks; no script VM."""
from collections import Counter, deque
from itertools import combinations, product
import json
from pathlib import Path
import re
import unittest


ROOT = Path(__file__).resolve().parents[2]
SOURCE = (ROOT / 'npc/custom/cz/cz_games.txt').read_text(encoding='utf-8')
SCRIPT = re.sub(r'//.*', '', SOURCE)
NPC = SCRIPT.split('\n}', 1)[0]  # Not the separate battle royale NPC.
MENU, REST = NPC.split('\nL_Fair:')
FAIR = REST.split('\nL_Win:')[0]


def section(name):
    body = NPC.split('\n' + name + ':', 1)[1]
    return ' '.join(re.split(r'\n\w+:', body, maxsplit=1)[0].split())


def function(name):
    # Do not normalize whitespace here: spaces inside Sokoban rows are floor.
    return SCRIPT.split('function\tscript\t' + name + '\t{', 1)[1].split('\n}', 1)[0]


def array(body, name, start=0):
    values = body.split(f'setarray {name}[{start}],', 1)[1].split(';', 1)[0]
    return json.loads('[' + values + ']')


def visible_slots(menu):
    # menu_countoptions counts empty slots towards the index, not the client choice.
    return [i for i, label in enumerate(menu.split(':'), 1) if label]


def solve(floor, player, boxes, goals, width):
    """Shortest walk, including pushes. Directions are zero-based menu positions."""
    queue = deque([(player, boxes, ())])
    seen = {(player, boxes)}
    while queue:
        pos, crates, path = queue.popleft()
        if crates == goals:
            return path
        for direction, step in enumerate((-width, width, -1, 1)):
            dest = pos + step
            if dest not in floor:
                continue
            moved = crates
            if dest in crates:
                beyond = dest + step
                if beyond not in floor or beyond in crates:
                    continue
                moved = (crates - {dest}) | {beyond}
            if (dest, moved) not in seen:
                seen.add((dest, moved))
                queue.append((dest, moved, path + (direction,)))
    return None


class GameHall(unittest.TestCase):
    def test_sparse_menu_and_dispatch(self):
        self.assertEqual(SOURCE.encode('gbk').decode('gbk'), SOURCE)
        choices = MENU.split('switch (select(')[1].split('\n')[0]
        prefix, opened, closed, sep, admin, hidden, tail = re.findall(r'"([^"]*)"', choices)
        self.assertEqual(prefix, '扫雷:翻牌记忆:数独:推箱子:')
        self.assertIn('getgroupid() >= 99 ?', choices)
        self.assertEqual((opened, closed, sep, admin, hidden), ('报名大逃杀', '大逃杀说明', ':', '（管理员）立即开放大逃杀报名', ''))
        self.assertIn('$@cz_br_open ?', choices)
        self.assertEqual(tail, ':主城趣味赛（免费）:不玩了:个人棋盘成绩册')
        for br in (opened, closed):
            self.assertEqual(visible_slots(prefix + br + sep + hidden + tail), [1, 2, 3, 4, 5, 7, 8, 9])
            self.assertEqual(visible_slots(prefix + br + sep + admin + tail), list(range(1, 10)))
        for slot, game in enumerate(('Mine', 'Memory', 'Sudoku', 'Soko'), 1):
            self.assertIn(f'case {slot}: callsub L_{game}; break;', MENU)
        self.assertIn('case 6: if (getgroupid() < 99) close;', ' '.join(MENU.split()))
        self.assertIn('case 7: callsub L_Fair; break;', MENU)
        self.assertIn('case 8: close; case 9: callsub L_BoardBook; break;', ' '.join(MENU.split()))

    def test_board_book_replays_original_games_and_has_no_history_fallback(self):
        book = section('L_BoardBook')
        display, replay = book.split('switch (select("再战扫雷:再战翻牌记忆:再战数独:再战推箱子:离开")) { ')
        self.assertTrue(display.startswith('while (1) { clear; mes "[个人棋盘成绩册]";'))
        self.assertEqual(replay, 'case 1: callsub L_Mine; break; case 2: callsub L_Memory; break; '
                         'case 3: callsub L_Sudoku; break; case 4: callsub L_Soko; break; case 5: return; } } return;')
        for label, key in [('扫雷', 'mine'), ('翻牌记忆', 'mem'), ('数独', 'sudoku'), ('推箱子', 'soko')]:
            self.assertIn(f'mes "{label} " + cz_{key}_wins + " 胜', display)
            if key != 'soko':
                self.assertRegex(display, rf'\(cz_{key}_best \? "[^"]+" \+ cz_{key}_best \+ "[^"]+" : "暂无纪录"\)')
        self.assertIn('for (.@lv = 1; .@lv <= 3; .@lv++) mes "第 " + .@lv + " 关：" + '
                      '(cz_soko_best[.@lv] ? cz_soko_best[.@lv] + " 步" : "暂无纪录");', display)
        # Only the level loop may write; no use of the daily reward counter or another character.
        code = re.sub(r'"[^"]*"', '', display).replace('for (.@lv = 1; .@lv <= 3; .@lv++)', '')
        self.assertNotRegex(code, r'=|\+\+|--|cz_game_|getvar|callfunc|callsub|setd|#|\$')

    def test_board_scores_only_on_completion_before_reward_checks(self):
        for game, key, won, metric in [('Mine', 'mine', '.@cnt >= 21', '.@picks'),
                                       ('Memory', 'mem', '!.@left', '.@used'),
                                       ('Sudoku', 'sudoku', 'callfunc("F_CzSdValid")', '.@moves'),
                                       ('Soko', 'soko', '.@done', '.@steps')]:
            with self.subTest(game=game):
                body = section('L_' + game)
                victory = body.split(f'if ({won}) {{', 1)[1].split('}', 1)[0]
                best = f'cz_{key}_best' + ('[.@lv]' if key == 'soko' else '')
                if key == 'mem':
                    self.assertEqual(body.count('.@used = '), 1)
                    self.assertIn('.@used = 14 - .@turns; .@left = 0; for (.@i = 0; .@i < 12; .@i++) '
                                  '.@left += !@mm_done[.@i]; if (!.@left) {', body)
                finish = 'break;' if key == 'mem' else 'return;'
                self.assertIn(f'cz_{key}_wins++; if (!{best} || {metric} < {best}) '
                              f'{best} = {metric}; callsub L_Win; next; {finish}', victory)
                # All other paths (including losses, restarts, exits and L_Win) are score-free.
                self.assertEqual(SCRIPT.count(f'cz_{key}_wins++;'), 1)
                self.assertEqual(SCRIPT.count(f'{best} = '), 1)
                self.assertEqual(body.count(f'cz_{key}_wins'), 1)
                # Memory also reads the updated record twice on its separate recap page.
                self.assertEqual(body.count(f'cz_{key}_best'), 5 if key == 'mem' else 3)
        mine, sudoku = section('L_Mine'), section('L_Sudoku')
        self.assertTrue(mine.startswith('.@picks = 0;'))
        self.assertIn('.@qn++; } } } .@picks++; .@cnt = 0;', mine)  # once per pick, not per opened tile
        self.assertEqual(mine.count('.@picks++;'), 1)
        self.assertIn('.@moves = 0; while (1)', sudoku)
        self.assertIn('@sd_cur[.@pick] = (.@d == 5) ? 0 : .@d; .@moves++; }', sudoku)
        self.assertEqual(sudoku.count('.@moves++;'), 1)
        self.assertIn('@sk_py = .@ny; .@steps++; .@done = 1;', section('L_Soko'))

    def test_board_protocol_titles_and_level_picker(self):
        for show, title in [('MineShow', '[扫雷] 5×5，4 颗雷'), ('MemShow', '[翻牌记忆] 找出 6 对相同的图案'),
                            ('SdShow', '[数独] 每行、每列、每个 2×2 宫都填 1～4'), ('SokoShow', '[推箱子]')]:
            self.assertIn(f'mes "{title}";', section('L_' + show))
            self.assertEqual(SOURCE.count(f'mes "{title}";'), 1)
        self.assertTrue(section('L_Soko').startswith('.@lv = select("第一关:第二关:第三关:不玩了");'))

    def test_hidden_cells_keep_indices_and_are_rejected_after_select(self):
        for game, size, pick, flag in [('Mine', 25, 'pick', '@ms_open'), ('Memory', 12, 'a', '@mm_done'),
                                       ('Memory', 12, 'b', '@mm_done'), ('Sudoku', 16, 'pick', '@sd_give')]:
            with self.subTest(game=game, pick=pick):
                build = section('L_' + game).split('.@menu$ = ""; ')[2 if pick == 'b' else 1]
                hide = ' || .@i == .@a' if pick == 'b' else ''
                repeat = ' || .@b == .@a' if pick == 'b' else ''
                self.assertTrue(build.startswith(f'for (.@i = 0; .@i < {size}; .@i++)'))
                entry = build.split('.@menu$ += ', 1)[1].split(';', 1)[0]
                self.assertTrue(entry.startswith(f'({flag}[.@i]{hide} ? "" : '), entry)
                self.assertTrue(entry.endswith(') + ":"'), entry)
                var = '.@' + pick
                self.assertIn(f'{var} = select(.@menu$ + "不玩了") - 1; '
                              f'if ({var} < 0 || {var} >= {size}{repeat}) return; '
                              f'if ({flag}[{var}]) return;', build)
                # Leading, consecutive and trailing gaps, including the first card on pick B.
                blocked = {0, 1, 4, size - 1} | ({3} if pick == 'b' else set())
                menu = ''.join(('' if i in blocked else str(i)) + ':' for i in range(size)) + '不玩了'
                indices = [slot - 1 for slot in visible_slots(menu)]
                self.assertEqual(indices, sorted(set(range(size)) - blocked) + [size])

    def test_first_mine_pick_and_zero_expansion(self):
        mine = section('L_Mine')
        self.assertIn('cleararray @ms_mine[0], 0, 25; cleararray @ms_open[0], 0, 25; .@first = 1; while (1)', mine)
        self.assertIn('if (@ms_open[.@pick]) return; if (.@first) { .@first = 0; .@placed = 0;', mine)
        count, size = map(int, re.search(r'while \(\.@placed < (\d+)\) \{ \.@c = rand\((\d+)\);', mine).groups())
        self.assertEqual((size, count), (25, 4))
        self.assertIn('if (.@c == .@pick || @ms_mine[.@c]) continue; @ms_mine[.@c] = 1; .@placed++; } } '
                      'if (@ms_mine[.@pick]) {', mine)
        self.assertIn('next; return; } deletearray .@q; .@q[0] = .@pick;', mine)
        self.assertIn('if (callfunc("F_CzMineCount", .@c)) continue;', mine)
        self.assertIn('if (@ms_open[.@n] || @ms_mine[.@n]) continue; @ms_open[.@n] = 1; .@q[.@qn] = .@n;', mine)
        self.assertIn('(.@dr || .@dc) && .@r >= 0 && .@r <= 4 && .@col >= 0 && .@col <= 4', function('F_CzMineCount'))
        self.assertIn(f'.@cnt += @ms_open[.@i]; if (.@cnt >= {size - count}) {{', mine)
        near = {i: {j for j in range(size) if i != j and abs(i // 5 - j // 5) <= 1
                    and abs(i % 5 - j % 5) <= 1} for i in range(size)}
        for first in range(size):
            mines = set()
            for candidate in (first, 0, 0, 4, 20, 24, 12):  # force first-pick and duplicate retries
                if candidate != first:
                    mines.add(candidate)
                if len(mines) == count:
                    break
            self.assertEqual(len(mines), count)
            opened, todo = set(), [first]
            while todo:
                cell = todo.pop()
                opened.add(cell)
                if not near[cell] & mines:
                    todo.extend(near[cell] - opened)
            self.assertTrue(opened.isdisjoint(mines))
            if first == 1:
                self.assertEqual(opened, {1})
            if first == 12:
                self.assertEqual(len(opened), size - count)

    def test_memory_pairs_and_turns(self):
        memory = section('L_Memory')
        symbols = array(section('L_MemShow'), '.@sym$')
        self.assertEqual(len(set(symbols)), 6)
        self.assertIn('cleararray @mm_done[0], 0, 12;', memory)
        size, copies = map(int, re.search(r'\.@i < (\d+); \.@i\+\+\) @mm_card\[\.@i\] = \.@i / (\d+);', memory).groups())
        deck = [symbols[i // copies] for i in range(size)]
        self.assertEqual(Counter(deck), {symbol: 2 for symbol in symbols})
        self.assertIn('for (.@i = 11; .@i > 0; .@i--) { .@j = rand(.@i + 1); .@t = @mm_card[.@i]; '
                      '@mm_card[.@i] = @mm_card[.@j]; @mm_card[.@j] = .@t;', memory)
        turns = int(re.search(r'\.@turns = (\d+); while \(\.@turns > 0\)', memory)[1])
        matches = [(a, b) for a, b in combinations(range(size), 2) if deck[a] == deck[b]]
        self.assertEqual((len(matches), turns - len(matches)), (6, 8))
        self.assertEqual(memory.count('.@turns--;'), 1)
        self.assertIn('if (@mm_done[.@b]) return; .@turns--; clear; callsub L_MemShow, .@a, .@b; '
                      'if (@mm_card[.@a] == @mm_card[.@b]) { @mm_done[.@a] = 1; @mm_done[.@b] = 1;', memory)
        self.assertEqual(re.findall(r'@mm_done\[([^\]]+)\] = ', memory), ['.@a', '.@b'])
        self.assertIn('.@left += !@mm_done[.@i]; if (!.@left) {', memory)

    def test_sudoku_seed_holes_and_any_valid_completion(self):
        sudoku = section('L_Sudoku')
        seed = array(sudoku, '@sd_sol')
        self.assertEqual(len(seed), 16)
        self.assertIn('cleararray @sd_give[0], 1, 16; .@holes = 0; while (.@holes < 9) { .@c = rand(16); '
                      'if (!@sd_give[.@c]) continue; @sd_give[.@c] = 0; .@holes++;', sudoku)
        self.assertIn('if (@sd_give[.@i]) @sd_cur[.@i] = @sd_sol[.@i];', sudoku)
        self.assertIn('if (!@sd_cur[.@i]) .@full = 0;', sudoku)
        self.assertIn('if (.@full) { if (callfunc("F_CzSdValid")) {', sudoku)
        self.assertIn('.@d = select("1:2:3:4:清空"); if (.@d < 1 || .@d > 5) return; '
                      '@sd_cur[.@pick] = (.@d == 5) ? 0 : .@d;', sudoku)
        valid = ' '.join(function('F_CzSdValid').split())
        self.assertNotIn('@sd_sol', sudoku.split('while (1)')[1] + valid)
        for field, index in [('row', '.@k * 4 + .@i'), ('col', '.@i * 4 + .@k'),
                             ('box', '((.@k / 2) * 2 + .@i / 2) * 4 + (.@k % 2) * 2 + .@i % 2')]:
            self.assertIn(f'.@{field} = .@{field} | (1 << @sd_cur[{index}]);', valid)
        self.assertIn('if (.@row != 30 || .@col != 30 || .@box != 30) return 0; '
                      '.@row = 0; .@col = 0; .@box = 0; } return 1;', valid)
        digits = {1, 2, 3, 4}
        for unit in product(range(5), repeat=4):  # include blanks and duplicates
            mask = 0
            for digit in unit:
                mask |= 1 << digit
            self.assertEqual(mask == 30, set(unit) == digits)
        # Hiding all 1s and 2s plus one other cell allows at least two legal answers.
        alternate = [{1: 2, 2: 1}.get(d, d) for d in seed]
        givens = [i for i, d in enumerate(seed) if d not in (1, 2)][:7]
        self.assertNotEqual(seed, alternate)
        self.assertTrue(all(alternate[i] == seed[i] for i in givens))
        for board in (seed, alternate):
            rows = [board[i:i+4] for i in range(0, 16, 4)]
            boxes = [board[i:i+2] + board[i+4:i+6] for i in (0, 2, 8, 10)]
            for unit in rows + list(zip(*rows)) + boxes:
                self.assertEqual(set(unit), digits)

    def test_sokoban_all_source_levels_solve_and_replay(self):
        load, play = function('F_CzSokoLoad'), section('L_Soko')
        levels = re.findall(r'case (\d+):\s*setarray \.@row\$\[0\],\s*([^;]+);\s*break;', load)
        self.assertEqual([level for level, _ in levels], ['1', '2', '3'])
        loader = ' '.join(load.split())
        self.assertIn('@sk_h = getarraysize(.@row$); @sk_w = getstrlen(.@row$[0]);', loader)
        for tile in ('wall', 'goal', 'box'):
            self.assertIn(f'cleararray @sk_{tile}[0], 0, @sk_w * @sk_h;', loader)
        self.assertIn('.@ch$ = charat(.@row$[.@y], .@x); .@i = .@y * @sk_w + .@x; '
                      'if (.@ch$ == "#") @sk_wall[.@i] = 1; '
                      'if (.@ch$ == "." || .@ch$ == "*") @sk_goal[.@i] = 1; '
                      'if (.@ch$ == "$" || .@ch$ == "*") @sk_box[.@i] = 1; '
                      'if (.@ch$ == "@") { @sk_px = .@x; @sk_py = .@y;', loader)
        self.assertIn('if (.@lv < 1 || .@lv > 3) return; callfunc "F_CzSokoLoad", .@lv;', play)
        self.assertIn('select("上:下:左:右:重来:不玩了"); if (.@m < 1 || .@m > 5) return; if (.@m == 5) { '
                      'callfunc "F_CzSokoLoad", .@lv; .@steps = 0; continue;', play)
        self.assertIn('if (@sk_wall[.@n]) continue; if (@sk_box[.@n]) {', play)
        self.assertIn('if (@sk_wall[.@b] || @sk_box[.@b]) continue; @sk_box[.@n] = 0; @sk_box[.@b] = 1;', play)
        self.assertIn('if (@sk_goal[.@i] && !@sk_box[.@i]) .@done = 0; if (.@done) {', play)
        dx, dy = array(play, '.@dx', 1), array(play, '.@dy', 1)
        self.assertEqual(list(zip(dx, dy)), [(0, -1), (0, 1), (-1, 0), (1, 0)])
        for level, values in levels:
            with self.subTest(level=level):
                rows = json.loads('[' + values + ']')
                width = len(rows[0])
                self.assertTrue(all(len(row) == width and row[0] == row[-1] == '#' for row in rows))
                self.assertEqual(rows[0], '#' * width)
                self.assertEqual(rows[-1], '#' * width)
                cells = ''.join(rows)
                self.assertLessEqual(set(cells), set('# .$*@'))
                self.assertEqual(cells.count('@'), 1)
                floor = {i for i, ch in enumerate(cells) if ch != '#'}
                boxes = frozenset(i for i, ch in enumerate(cells) if ch in '$*')
                goals = {i for i, ch in enumerate(cells) if ch in '.*'}
                self.assertEqual(len(boxes), len(goals))
                start = cells.index('@')
                path = solve(floor, start, boxes, goals, width)
                self.assertTrue(path, f'Level {level} is unsolvable or already finished')
                # Replay independently in (row, column) using the actual NPC direction arrays.
                y, x = divmod(start, width)
                crates = {divmod(pos, width) for pos in boxes}
                for move in path:
                    y, x = y + dy[move], x + dx[move]
                    self.assertNotEqual(rows[y][x], '#')
                    if (y, x) in crates:
                        by, bx = y + dy[move], x + dx[move]
                        self.assertNotEqual(rows[by][bx], '#')
                        self.assertNotIn((by, bx), crates)
                        crates.remove((y, x))
                        crates.add((by, bx))
                self.assertEqual(crates, {divmod(pos, width) for pos in goals})

    def test_czfair_direct_self_only_no_parameters_or_queue(self):
        # A queued event loses the command locals. Reject it even when the lost
        # arguments would otherwise look like a valid zero-parameter query.
        engine = (ROOT / 'src/map/npc.cpp').read_text(encoding='utf-8')
        handler = engine.split('int32 npc_do_atcmd_event(')[1].split('\n}', 1)[0]
        queued, direct = handler.split('st = script_alloc_state(')
        self.assertIn('safestrncpy(sd->eventqueue[l],eventname,EVENT_NAME_LENGTH);', queued)
        self.assertNotIn('.@atcmd_', queued)
        self.assertIn('".@atcmd_command$", 0, command', direct)
        self.assertIn('".@atcmd_numparameters", 0, j', direct)
        self.assertIn('bindatcmd "czfair", strnpcinfo(3) + "::OnFair", 0, 100;', section('OnInit'))
        self.assertRegex(section('OnFair'), r'^if \(charat\(\.@atcmd_command\$, 0\) != "@"\) end; '
                         r'if \(\.@atcmd_numparameters\) \{ dispbottom "[^"]+@czfair[^"]*"; end; \} \.@left = ')

    def test_czfair_is_read_only_even_across_midnight(self):
        report = section('OnFair')
        self.assertIn('.@left = (cz_game_day == callfunc("F_CzToday")) ? 10 - min(10, max(0, cz_game_cnt)) : 10;', report)
        self.assertIn('.@slot = inarray(.race_cid, getcharid(0));', report)
        self.assertIn('if (.@slot >= 0) { .@pick = .race_pick[.@slot]; if (.@pick >= 1 && .@pick <= 3)', report)
        self.assertIn('max(0,25 - getnpctimer(0)/1000)', report)
        self.assertEqual(report.count('callfunc'), 1)  # F_CzDailyLeft would reset day and count.
        code = re.sub(r'"[^"]*"', '', report)
        for line in re.findall(r'dispbottom ([^;]*);', code):
            self.assertNotIn(',', line)  # no other recipient
        code = re.sub(r'\.@\w+\$?\s*\+?=(?!=)', '', code)
        self.assertNotRegex(code, r'(?<![!=<>])=(?!=)|\+\+|--')
        names = set(re.findall(r'[.@#$a-zA-Z_][\w$]*', re.sub(r'\.@\w+\$?', '', code)))
        self.assertEqual(names, set('''if else end dispbottom charat callfunc min max getarraysize inarray
            getcharid getnpctimer .race_cid .race_no .race_pick .racer$ .race_last$ cz_game_day cz_game_cnt
            cz_race_hits cz_race_plays cz_dice_best cz_guess_best
            cz_mine_wins cz_mem_wins cz_sudoku_wins cz_soko_wins'''.split()))
        self.assertIn('dispbottom "[本人成绩册] 扫雷 " + cz_mine_wins + " 胜，翻牌 " + cz_mem_wins '
                      '+ " 胜，数独 " + cz_sudoku_wins + " 胜，推箱子 " + cz_soko_wins + " 胜。";', report)

    def test_free_fair_shared_round_and_ties(self):
        self.assertNotRegex(FAIR, r'\b(?:Zeny|getitem\w*|delitem\w*|setd|cashpoint|mail|atcommand|L_Win)\b|F_CzDaily')
        self.assertEqual(re.findall(r'callsub (\w+)', FAIR), ['L_Race', 'L_Dice', 'L_Guess', 'L_RaceLeave', 'L_RaceLeave'])
        self.assertEqual(FAIR.count('callfunc'), 1)  # only F_CzToday in the report
        race, settle = section('L_Race'), section('OnTimer25000')
        self.assertIn('.@round = .race_no;', race)
        self.assertIn('.@n = getarraysize(.race_cid); if (.@round != .race_no || (.@n && getnpctimer(0) >= 25000))',
                      race.split('select(.racer$')[1])
        self.assertIn('else if (inarray(.race_cid, .@cid) < 0) { .race_cid[.@n] = .@cid; '
                      '.race_aid[.@n] = getcharid(3); .race_pick[.@n] = .@pick; if (!.@n) initnpctimer;', race)
        self.assertIn('callsub L_RaceLeave, getcharid(0);', section('OnPCLogoutEvent'))
        draw, score = settle.split('for (.@i = 0; .@i < getarraysize(.race_cid); .@i++)')
        self.assertIn('for (.@i = 1; .@i <= 3; .@i++) { for (.@leg = 0; .@leg < 3; .@leg++) '
                      '.@steps[.@i] += rand(4 - .@i, 4 + .@i); .@best = max(.@best, .@steps[.@i]);', draw)
        self.assertNotIn('rand(', score)
        self.assertIn('if (!isloggedin(.race_aid[.@i], .@cid)) continue; if (strcharinfo(3, .@cid) != "prontera") {', score)
        self.assertIn('continue; } .@pick = .race_pick[.@i]; .@hit = (.@steps[.@pick] == .@best); '
                      'set cz_race_plays, getvar(cz_race_plays, .@cid) + 1, .@cid; if (.@hit) '
                      'set cz_race_hits, getvar(cz_race_hits, .@cid) + 1, .@cid;', score)
        for name in ('cid', 'aid', 'pick'):
            self.assertIn(f'deletearray .race_{name}[.@i], 1;', section('L_RaceLeave'))
            self.assertIn(f'deletearray .race_{name};', score)
        self.assertTrue(score.endswith('.race_no++; end;'))

    def test_dice_and_seven_guesses(self):
        dice, guess = section('L_Dice'), section('L_Guess')
        self.assertIn('for (.@turn = 1; .@turn <= 5; .@turn++)', dice)
        self.assertIn('if (.@pick == 4) return; .@roll = rand(1, 6); '
                      '.@answer = (.@roll > .@die ? 1 : (.@roll < .@die ? 2 : 3)); '
                      'if (.@pick == .@answer) .@score += (.@pick == 3 ? 3 : 1); '
                      'if (.@turn == 5 && .@score > cz_dice_best) cz_dice_best = .@score;', dice)
        self.assertIn('.@die = .@roll;', dice)
        low, high, limit = map(int, re.search(r'\.@answer = rand\((\d+), (\d+)\); .*?while \(\.@tries < (\d+)\)', guess).groups())
        self.assertEqual((low, high, limit), (1, 100, 7))
        self.assertIn('input(.@guess, 0, 100) != 0 || (.@guess && (.@guess < .@low || .@guess > .@high))', guess)
        self.assertIn('continue; } if (!.@guess) return; .@tries++; if (.@guess == .@answer) { '
                      'if (!cz_guess_best || .@tries < cz_guess_best) cz_guess_best = .@tries;', guess)
        self.assertIn('if (.@guess < .@answer) .@low = .@guess + 1; else .@high = .@guess - 1;', guess)
        for target in range(low, high + 1):
            lo, hi = low, high
            for _ in range(limit):
                mid = (lo + hi) // 2
                if mid == target:
                    break
                if mid < target:
                    lo = mid + 1
                else:
                    hi = mid - 1
            else:
                self.fail(f'Unreachable in {limit} guesses: {target}')

    def test_shared_ten_wins_preflight_before_debit_or_random_draw(self):
        for game, won in [('Mine', '.@cnt >= 21'), ('Memory', '!.@left'),
                          ('Sudoku', 'callfunc("F_CzSdValid")'), ('Soko', '.@done')]:
            body = section('L_' + game)
            victory = body.split(f'if ({won}) {{', 1)[1].split('}', 1)[0]
            finish = 'break;' if game == 'Memory' else 'return;'
            self.assertIn('callsub L_Win; next; ' + finish, victory)
        self.assertEqual(NPC.count('callsub L_Win;'), 4)
        self.assertEqual(NPC.count('F_CzDailyLeft'), 2)
        self.assertIn('callfunc("F_CzDailyLeft", "cz_game", 10)', MENU)
        self.assertEqual(NPC.count('F_CzDailyUse'), 1)
        check, award = section('L_Win').split('callfunc "F_CzDailyUse", "cz_game";')
        coins = re.search(r'\.@z = rand\((\d+), (\d+)\); Zeny \+= \.@z;', award)
        item = re.search(r'if \(rand\(100\) < (\d+)\) \{ getitem (\d+), (\d+);', award)
        self.assertEqual(coins.groups(), ('2000', '5000'))
        self.assertEqual(item.groups(), ('3', '603', '1'))
        self.assertEqual(re.sub(r'mes "[^"]*"; ', '', check),
                         'if (callfunc("F_CzDailyLeft", "cz_game", 10) <= 0) { return; } '
                         f'if (Zeny > MAX_ZENY - {coins[2]} || countitem({item[2]}) >= 30000 || '
                         f'!checkweight({item[2]},{item[3]})) {{ return; }} ')
        self.assertEqual(NPC.count('Zeny +='), 1)
        self.assertEqual(NPC.count('getitem '), 1)


if __name__ == '__main__':
    unittest.main()
