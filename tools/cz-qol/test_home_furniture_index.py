#!/usr/bin/env python3
"""Offline owner inventory contracts and synthetic snapshots, not a script VM."""
import re
import unittest

from test_home_counter import FURNITURE, NPC, SOURCE, names, section


INDEX = section('Bag', 'Place')
ITEMS = section('Items', 'Place')
AGE = 'if (gettimetick(0) >= .@expires) goto L_Expired;'


def indexed(grid, spots):
    """Reuse the slot buffer across synthetic pages, just like one desk dialogue."""
    stride = int(re.search(r'\.@spots\[\.@kind \* (\d+) ', INDEX)[1])
    counts = [0] * 7
    for slot, (kind, _) in enumerate(grid, 1):
        if slot != 39 and kind:
            counts[kind] += 1
            spots[kind * stride + counts[kind]] = slot
    return counts


def rows_for(kind, count, page, grid, spots):
    stride, size = map(int, re.search(r'\.@offset = \.@piece \* (\d+) \+ \.@page \* (\d+);', ITEMS).groups())
    offset = kind * stride + page * size
    for i in range(1, min(size, count - page * size) + 1):
        slot = spots[offset + i]
        pos = slot - 1
        yield slot, names('col')[pos % 7] + str(pos // 7 + 1), grid[pos][1] * 90


class HomeFurnitureIndex(unittest.TestCase):
    def test_non_board_owner_path_and_clock(self):
        self.assertIn('房主可在“未摆家具与放置”里按类清点家具', section('Desk', 'Shop'))
        self.assertIn('if (.@pick == 3) goto L_Bag; if (.@pick != 2) goto L_Back;', section('Grid', 'Cell'))
        self.assertTrue(INDEX.startswith('if (.@mode != 0) close; if (.@action) close; ' + AGE))
        self.assertNotRegex(INDEX, r'cz_home_|CZHOME1|CZWALK1|\.@(?:mode|expires|action|src)\s*=(?!=)')
        self.assertEqual(set(re.findall(r'goto L_(\w+);', INDEX)),
                         {'Expired', 'Room', 'Types', 'Items', 'Place', 'Inspect'})
        self.assertIn('L_Types: ' + AGE + ' clear;', INDEX)
        self.assertIn('if (.@piece > 6) close; ' + AGE + ' .@page = 0;', INDEX)
        self.assertTrue(ITEMS.startswith(AGE + ' clear;'))
        self.assertIn('} ' + AGE + ' if (.@pick == 1) goto L_Types; if (.@pick == 2) goto L_Place;', ITEMS)
        for label in ('Types', 'Items', 'Place'):
            self.assertEqual(NPC.count('goto L_' + label + ';'), INDEX.count('goto L_' + label + ';'))

    def test_six_counts_and_cell_mapping(self):
        self.assertIn('setarray .@placed[1], 0, 0, 0, 0, 0, 0; '
                      'for (.@i = 1; .@i <= 42; .@i++) { .@kind = .@hm_kind[.@i - 1]; '
                      'if (.@i != 39) if (.@kind) { .@placed[.@kind]++; '
                      '.@spots[.@kind * 42 + .@placed[.@kind]] = .@i;', INDEX)
        self.assertIn('for (.@i = 1; .@i <= 6; .@i++) { '
                      'mes .@furn$[.@i] + " 已摆 " + .@placed[.@i] + " 未摆 " + .@hm_bag[.@i];', INDEX)
        self.assertIn('.@rows = .@placed[.@piece] - .@page * 4; if (.@rows > 4) .@rows = 4; '
                      '.@offset = .@piece * 42 + .@page * 4; for (.@i = 1; .@i <= .@rows; .@i++) { '
                      '.@pos = .@spots[.@offset + .@i] - 1; '
                      '.@label$[.@i] = .@col$[.@pos % 7 + 1] + (.@pos / 7 + 1);', ITEMS)
        self.assertIn('.@label$[.@i] + "，朝向 " + (.@hm_turn[.@pos] * 90) + " 度。";', ITEMS)
        grid = [(0, 0)] * 42
        for slot, value in {1:(1, 3), 7:(6, 1), 8:(2, 0), 22:(3, 1), 38:(5, 2), 40:(4, 2), 42:(1, 0)}.items():
            grid[slot - 1] = value
        spots = {}
        counts = indexed(grid, spots)
        self.assertEqual(counts[1:], [2, 1, 1, 1, 1, 1])
        self.assertEqual([list(rows_for(k, counts[k], 0, grid, spots)) for k in range(1, 7)],
                         [[(1, 'A1', 270), (42, 'G6', 0)], [(8, 'A2', 0)], [(22, 'A4', 90)],
                          [(40, 'E6', 180)], [(38, 'C6', 180)], [(7, 'G1', 90)]])

    def test_exact_options_and_shorter_refresh(self):
        self.assertIn('.@pages = (.@placed[.@piece] + 3) / 4;', INDEX)
        self.assertIn('.@page = (.@page + .@pages - 1) % .@pages; goto L_Items;', ITEMS)
        self.assertIn('.@page = (.@page + 1) % .@pages; goto L_Items;', ITEMS)
        self.assertIn('.@pick -= 4; } else .@pick -= 2; if (.@pick < 1) close; if (.@pick > .@rows) close;', ITEMS)
        menus = re.findall(r'select\("([^"]+)"\)', ITEMS)
        self.assertEqual(len(menus), 9)
        slots = [n for n in range(1, 43) if n not in (2, 39)]
        spots = {}
        for n in range(40, -1, -1):
            grid = [(0, 0)] * 42
            for slot in slots[:n]:
                grid[slot - 1] = (6, slot % 4)
            counts = indexed(grid, spots)
            self.assertEqual(counts[6], n)
            selected = []
            pages = (n + 3) // 4
            for page in range(max(1, pages)):
                rows = list(rows_for(6, counts[6], page, grid, spots))
                controls = ['取消，回分类', '放置一件']
                if pages > 1:
                    controls += ['上一页', '下一页']
                options = menus[len(rows) - 1 if pages > 1 else 4 + len(rows)].split(':')
                self.assertEqual(options, controls + [f'{i + 1} 号' for i in range(len(rows))])
                selected.extend(slot for slot, _, _ in rows)
            self.assertEqual(selected, slots[:n])

    def test_reuse_only_original_inspection_and_placement(self):
        self.assertTrue(ITEMS.endswith('.@slot = .@spots[.@offset + .@pick]; if (.@slot < 1) close; '
                        'if (.@slot > 42) close; if (.@slot == 39) close; '
                        'if (.@hm_kind[.@slot - 1] != .@piece) goto L_Expired; '
                        '.@cell$ = .@label$[.@pick]; goto L_Inspect;'))
        inspect = section('Inspect', 'Bag')
        self.assertTrue(inspect.startswith(AGE))
        self.assertIn('.@src = .@slot; .@turn = .@hm_turn[.@src - 1];', inspect)
        self.assertIn('select("取消:移动:顺时针旋转 90 度:收回"); ' + AGE, inspect)
        place = section('Place', 'Confirm')
        self.assertTrue(place.startswith('if (.@hm_count >= 40)'))
        self.assertLess(place.index('if (.@hm_bag[.@piece] < 1)'), place.index('.@turn = select('))
        self.assertTrue(place.endswith('.@action = 2; goto L_Grid;'))

    def test_original_preview_literals(self):
        # Same first-prefix extraction as the offline HUD; no client runtime needed.
        for prefix, expected in [('取消，回接待处:查看或', '取消，回接待处:查看或调整格位:未摆家具与放置:撤回全部邀请:刷新我的小屋:屋内漫步'),
                                 ('取消，回接待处:查看格', '取消，回接待处:查看格位和朝向:屋内漫步'),
                                 ('取消:第 1 行', '取消:' + ':'.join(f'第 {i} 行' for i in range(1, 7))),
                                 ('取消:移动:', '取消:移动:顺时针旋转 90 度:收回'),
                                 ('取消，回门牌:', '取消，回门牌:上:下:左:右:回门口')]:
            self.assertEqual(prefix + SOURCE.split('select("' + prefix)[1].split('")')[0], expected)
        self.assertEqual(names('furn')[1:], FURNITURE)
        walk = section('Walk', 'Expired')
        self.assertEqual(len(names('story')), 6)
        self.assertEqual(len(re.findall(r'[.]@note[$] = "[^"]+";', walk)), 5)
        self.assertEqual(SOURCE.encode('gbk').decode('gbk'), SOURCE)


if __name__ == '__main__':
    unittest.main()
