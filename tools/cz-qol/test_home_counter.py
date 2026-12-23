#!/usr/bin/env python3
"""Offline home desk contracts and synthetic menu choices, not a script VM."""
from itertools import product
from pathlib import Path
import re
import unittest


ROOT = Path(__file__).resolve().parents[2]
SOURCE = (ROOT / 'npc/custom/cz/cz_home_desk.txt').read_text(encoding='utf-8')
NPC = ' '.join(re.sub(r'//.*', '', SOURCE).split())
FURNITURE = ['床', '书柜', '壁炉', '箱', '成就架', '首领架']


def section(start, end):
    return NPC.split('L_' + start + ': ', 1)[1].split(' L_' + end + ':', 1)[0]


def names(var):
    return re.findall(r'"([^"]+)"', NPC.split('setarray .@' + var + '$[', 1)[1].split(';', 1)[0])


class HomeCounter(unittest.TestCase):
    def test_entry_and_authority(self):
        self.assertIn('prontera,178,189,4\tscript\t家园接待员::cz_home_desk\t4_F_JOB_HUNTER,{', SOURCE)
        for phrase in ('服务器保存', '不是本机草图', '不传送', '不打开仓库', '展示架不授奖'):
            self.assertIn(phrase, section('Desk', 'Shop'))
        labels = re.findall(r'^(\w+):', SOURCE, re.M)
        self.assertEqual(len(labels), len(set(labels)))
        self.assertFalse(set(re.findall(r'goto (\w+);', NPC)).difference(labels))
        self.assertNotRegex(NPC, r'&&|\|\||\b(?:input|query_sql|getitem|delitem|Zeny|warp|openstorage|'
                                 r'getcharid|attachrid|atcommand|callsub|callfunc|setd|donpcevent)\b')
        # Only local variables, no edits to the native exports or other script commands.
        body = re.sub(r'"[^"]*"', '', NPC.split(',{ ', 1)[1])
        self.assertNotRegex(body, r'\.@hm_\w+\$?(?:\[[^\]]+\])?\s*(?:[+*/%-]?=(?!=)|\+\+|--)')
        body = re.sub(r'\.@\w+\$?|L_\w+', '', body)
        self.assertFalse(set(re.findall(r'[A-Za-z_]\w*', body)) - {
            'if', 'else', 'for', 'setarray', 'select', 'mes', 'next', 'clear', 'goto', 'close',
            'gettimetick', 'cz_home_page', 'cz_home_friends', 'cz_home_do'})

    def test_menu_safety_and_lengths(self):
        self.assertEqual(SOURCE.encode('gbk').decode('gbk'), SOURCE)
        self.assertEqual(names('furn'), ['空位'] + FURNITURE)
        self.assertEqual(names('col'), list('ABCDEFG'))
        self.assertEqual(names('verb'), ['购买', '放置', '移动', '旋转', '收回', '发出邀请', '接受邀请', '撤销邀请', '撤回全部邀请'])
        menus = re.findall(r'select\("([^"]*)"\)', NPC)
        self.assertEqual(NPC.count('select('), len(menus) + 4)
        self.assertEqual(NPC.count('select(.@menu$)'), 3)
        self.assertEqual(NPC.count('.@menu$ = "取消";'), 3)
        self.assertEqual(re.findall(r'\.@menu\$ \+= (.*?);', NPC), [
            '":" + (.@i + 1) + " 号"', '":上一页"', '":下一页"', '":" + .@col$[.@i] + .@row + " " + .@name$',
            '":" + .@furn$[.@i] + " " + .@hm_bag[.@i] + " 件"'])
        self.assertEqual(re.findall(r'\.@name\$ = (.*?);', NPC), ['"门口"', '.@furn$[.@hm_kind[.@slot - 1]]'])
        menus.extend(['取消:1 号:2 号:3 号:4 号:上一页:下一页',
                      '取消' + ''.join(f':{col}6 成就架' for col in names('col')),
                      '取消' + ''.join(f':{name} {2**63 - 1} 件' for name in FURNITURE)])
        menus.extend('取消，回接待处:确认' + verb for verb in names('verb'))
        for menu in menus:
            self.assertTrue(menu.startswith('取消'))
            self.assertNotIn('', menu.split(':'))
            for encoding in ('gbk', 'utf-8'):
                self.assertLess(len(menu.encode(encoding)), 255)

    def test_page_boundaries_and_shop(self):
        self.assertIn('select("取消，离开:进入我的小屋:购买小屋或家具:邀请好友与撤销:接受邀请与访友") - 2;', NPC)
        self.assertIn('if (.@mode == 0) goto L_Own; if (.@mode == 1) goto L_Shop; goto L_Friends;', NPC)
        self.assertEqual(re.findall(r'cz_home_page\((.*?)\)', NPC),
                         ['1, .@goods', '.@mode, .@friend', '4, .@friend', '0, 0'])
        self.assertEqual(NPC.count('.@expires = gettimetick(0) + 30000; .@result = cz_home_page('), 3)
        self.assertEqual(len(re.findall(r'cz_home_page\([^)]*\); if \(\.@result != 1\) goto L_Error;', NPC)), 4)
        shop = section('Shop', 'Friends')
        self.assertIn('.@goods = select("取消:账号小屋:' + ':'.join(FURNITURE) + '") - 2; '
                      'if (.@goods < 0) goto L_Back; if (.@goods > 6) close;', shop)
        for term in ('.@action = 1;', '.@hm_price', '.@hm_wallet', '.@furn$[.@goods]', 'goto L_Confirm;'):
            self.assertIn(term, shop)

    def test_all_coordinates_and_door(self):
        grid, cell = section('Grid', 'Cell'), section('Cell', 'Bag')
        self.assertIn('mes "[CZHOME1:"+.@hm_grid$+"]";', grid)
        self.assertIn('.@hm_count + "/40 件。左上 A1，右下 G6。D6 是门口。', grid)
        row_menu = re.search(r'\.@row = select\("([^"]+)"\) - 1;', cell)[1].split(':')
        self.assertEqual(row_menu, ['取消'] + [f'第 {r} 行' for r in range(1, 7)])
        self.assertIn('if (.@row < 1) goto L_Room; if (.@row > 6) close;', cell)
        width = int(re.search(r'\.@base = \(\.@row - 1\) \* (\d+);', cell)[1])
        self.assertIn('for (.@i = 1; .@i <= 7; .@i++) { .@slot = .@base + .@i;', cell)
        self.assertIn('.@column = select(.@menu$) - 1; if (.@column < 1) goto L_Room; if (.@column > 7) close; '
                      '.@slot = .@base + .@column; .@cell$ = .@col$[.@column] + .@row;', cell)
        cells = {f'{letter}{r}': (r - 1) * width + c for r in range(1, len(row_menu))
                 for c, letter in enumerate(names('col'), 1)}
        self.assertEqual(list(cells.values()), list(range(1, 43)))
        self.assertEqual((cells['A1'], cells['D6'], cells['G6']), (1, 39, 42))
        self.assertIn('if (.@slot == 39) .@name$ = "门口";', cell)
        self.assertIn('if (.@slot == 39) { mes "D6 是门口，不能摆放家具。"; next; goto L_Grid; } '
                      '.@kind = .@hm_kind[.@slot - 1]; if (.@action) { if (.@kind) {', cell)
        self.assertIn('请另选空位。"; next; goto L_Grid;', cell)
        self.assertIn('if (!.@kind) { mes .@cell$ + " 是空位。"; next; goto L_Room; } '
                      '.@src = .@slot; .@turn = .@hm_turn[.@src - 1];', cell)

    def test_edits_and_guest_isolation(self):
        room, cell, bag = section('Room', 'Cell'), section('Cell', 'Bag'), section('Bag', 'Confirm')
        self.assertTrue(room.startswith('.@action = 0; L_Grid:'))
        self.assertIn('if (.@mode == 4) { .@pick = select("取消，回接待处:查看格位和朝向:屋内漫步"); '
                      'if (.@pick == 3) goto L_Walk; if (.@pick != 2) goto L_Back; } else if (.@action == 2)', room)
        self.assertIn('else if (.@action == 3) mes .@old$ + "，要移到哪个空位？"; else { '
                      'mes "选中家具可移动、旋转或收回。"; '
                      '.@pick = select("取消，回接待处:查看或调整格位:未摆家具与放置:撤回全部邀请:刷新我的小屋:屋内漫步"); '
                      'if (.@pick == 6) goto L_Walk; if (.@pick == 5) goto L_Own;', room)
        self.assertEqual(NPC.count('goto L_Walk;'), 2)
        self.assertIn('if (.@mode != 0) { next; goto L_Room; } .@pick = select("取消:移动:顺时针旋转 90 度:收回");', cell)
        self.assertNotIn('.@hm_bag', room + cell)
        self.assertEqual(NPC.count('goto L_Bag;'), 1)
        self.assertIn('if (.@pick == 4) { .@action = 9;', room)
        self.assertIn('包括已移除的好友', room)
        self.assertIn('if (.@pick == 3) goto L_Bag;', room)
        self.assertIn('for (.@i = 1; .@i <= 6; .@i++)', bag)
        self.assertIn('.@piece = select(.@menu$) - 1; if (.@piece < 1) goto L_Room; if (.@piece > 6) close;', bag)
        for guard in ('.@hm_count >= 40', '.@hm_bag[.@piece] < 1'):
            self.assertRegex(bag, re.escape('if (' + guard + ') {') + r' mes [^;]*; next; goto L_Room; \}')
        self.assertIn('.@turn = select("取消:0 度:90 度:180 度:270 度") - 2; if (.@turn < 0) goto L_Room; '
                      'if (.@turn > 3) close; .@action = 2; goto L_Grid;', bag)
        for fragment in ('.@furn$[.@piece] + "放在 " + .@cell$', '.@old$ + "，移到 " + .@cell$',
                         'if (.@pick == 2) { .@action = 3; goto L_Grid;', 'if (.@pick == 3) { .@action = 4;',
                         '((.@turn + 1) % 4 * 90)', 'if (.@pick != 4) goto L_Room; .@action = 5;'):
            self.assertIn(fragment, cell)

    def test_friend_pages_and_one_based_options(self):
        listing = section('Friends', 'Invite')
        self.assertIn('.@n = cz_home_friends(); if (.@n < 0) { .@result = .@n; goto L_Error; } if (!.@n)', listing)
        self.assertIn('.@start = 0; L_List:', listing)
        self.assertIn('.@rows = .@n - .@start; if (.@rows > 4) .@rows = 4;', listing)
        self.assertIn('.@hm_friend$[.@start + .@i]', listing)
        self.assertIn('.@prev = 0; .@more = 0; .@opts = .@rows; if (.@start > 0) { .@opts++; .@prev = .@opts; '
                      '.@menu$ += ":上一页"; } if (.@start + .@rows < .@n) { .@opts++; .@more = .@opts;', listing)
        self.assertTrue(listing.endswith('.@pick = select(.@menu$) - 1; if (.@pick < 1) goto L_Back; '
                         'if (.@pick == .@prev) { .@start -= 4; goto L_List; } '
                         'if (.@pick == .@more) { .@start += 4; goto L_List; } if (.@pick > .@rows) close; '
                         '.@friend = .@start + .@pick; .@peer$ = .@hm_friend$[.@friend - 1];'))
        for n in range(1, 41):
            options = []
            for start in range(0, n, 4):
                rows = min(n - start, 4)
                options.extend(start + pick for pick in range(1, rows + 1))
                controls = [rows + 1] if start else []
                if start + rows < n:
                    controls.append(rows + len(controls) + 1)
                self.assertFalse(set(controls).intersection(range(rows + 1)))
            self.assertEqual(options, list(range(1, n + 1)))

    def test_invitation_state_gates(self):
        invite = section('Invite', 'Own')
        self.assertIn('从发出起 10 分钟有效，接受不延长', invite)
        self.assertIn('重发替换原邀请', invite)
        self.assertIn('if (.@mode == 2) { if (.@hm_state == 0) .@pick = select("取消:发出邀请"); '
                      'else .@pick = select("取消:重新邀请:撤销邀请"); if (.@pick == 2) { .@action = 6;', invite)
        self.assertIn('if (.@pick != 3) goto L_Back; if (!.@hm_state) close; .@action = 8;', invite)
        self.assertIn('if (.@mode != 3) close; if (.@hm_state == 1) { if (select("取消:接受邀请") != 2) '
                      'goto L_Back; .@action = 7;', invite)
        self.assertTrue(invite.endswith('if (.@hm_state != 2) goto L_Return; '
                        '.@visit_end = .@expires - 30000 + (.@hm_left - 1) * 1000; '
                        'if (select("取消:只读参观好友小屋") != 2) goto L_Back; '
                        'if (gettimetick(0) >= .@visit_end) goto L_Expired; '
                        'if (gettimetick(0) >= .@expires) goto L_Expired; '
                        '.@result = cz_home_page(4, .@friend); if (.@result != 1) goto L_Error; .@mode = 4; goto L_Room;'))
        self.assertNotRegex(invite, r'\.@friend\s*=|cz_home_friends\(')

    def test_walk_is_a_read_only_expiring_view(self):
        grid, cell, walk = section('Grid', 'Cell'), section('Cell', 'Bag'), section('Walk', 'Expired')
        age = 'if (gettimetick(0) >= .@expires) goto L_Expired; '
        ticket = 'if (gettimetick(0) >= .@visit_end) goto L_Expired; '
        self.assertTrue(grid.startswith(age + 'if (.@mode == 4) { ' + ticket + '} else if (.@mode != 0) close;'))
        for part in re.split(r'\.@(?:row|column) = select', cell):
            self.assertIn(age + 'if (.@mode == 4) ' + ticket, part)
        self.assertTrue(walk.startswith('if (.@action) close; .@walk_end = .@expires; if (.@mode == 4) { '
                       'if (.@visit_end < .@walk_end) .@walk_end = .@visit_end; .@walker$ = "访客"; } '
                       'else if (.@mode == 0) .@walker$ = "房主"; else close;'))
        self.assertNotRegex(walk, r'cz_home_|\.@(?:expires|visit_end|mode|action)\s*=(?!=)|\.@hm_bag|\bnext;')
        self.assertEqual(set(re.findall(r'goto L_(\w+);', walk)), {'Step', 'Room', 'Expired', 'Wall'})
        self.assertIn('.@at = 38; .@steps = 0; .@focus = 0;', walk)
        self.assertIn('L_Step: .@left = .@walk_end - gettimetick(0); if (.@left <= 0) goto L_Expired; clear;', walk)
        self.assertIn('mes "[CZWALK1:" + .@hm_grid$ + ":" + .@at + ":" + .@focus + "]"; mes .@note$; '
                      '.@dir = select("取消，回门牌:上:下:左:右:回门口"); '
                      'if (gettimetick(0) >= .@walk_end) goto L_Expired; if (.@dir == 1) goto L_Room; '
                      'if (.@dir < 2) close; if (.@dir > 6) close; .@focus = 0; '
                      'if (.@dir == 6) { .@at = 38; .@note$ = "回到 D6 门口。"; goto L_Step; }', walk)
        # Even a late visit response cannot renew the original page or invitation.
        for left, latest in [(1, 0), (2, 1000), (30, 29000), (31, 30000), (600, 30000)]:
            for elapsed in [0, 1, 999, 1000, 28999, 29000, 29999, 30000, 30001]:
                self.assertEqual(elapsed < min(30000, (left-1)*1000), elapsed < latest)

    def test_walk_edges_and_furniture(self):
        walk = section('Walk', 'Expired')
        self.assertIn('.@to = .@at + .@stride[.@dir]; if (.@to < 0) goto L_Wall; '
                      'if (.@to >= 42) goto L_Wall; if (.@dir >= 4) if (.@to / 7 != .@at / 7) goto L_Wall; '
                      '.@thing = .@hm_kind[.@to]; if (.@thing) { .@focus = .@to + 1;', walk)
        self.assertIn('.@furn$[.@thing] + " " + (.@hm_turn[.@to] * 90) + " 度。" + .@story$[.@thing]; '
                      '} else { .@at = .@to; .@steps++;', walk)
        self.assertEqual(walk.count('.@steps++'), 1)
        self.assertTrue(walk.endswith('L_Wall: .@note$ = "摸到了墙壁，换个方向吧。"; goto L_Step;'))
        stories = names('story')
        self.assertEqual(len(stories), len(FURNITURE))
        self.assertEqual(len(set(stories)), 6)
        self.assertIn('箱子没开', stories[3])
        strides = [int(n) for n in re.search(r'setarray \.@stride\[2\], ([^;]+);', walk)[1].split(',')]
        self.assertEqual(len(strides), 4)
        # Compare script linear offsets with independent row/column neighbours.
        def step(at, direction, occupied):
            target = at + strides[direction-2]
            if not 0 <= target < 42 or (direction >= 4 and target//7 != at//7):
                return at, 0, 0
            return (at, target+1, 0) if target in occupied else (target, 0, 1)
        for at, (direction, (dr, dc)) in product(range(42), enumerate([(-1,0), (1,0), (0,-1), (0,1)], 2)):
            row, col = divmod(at, 7)
            valid = 0 <= row+dr < 6 and 0 <= col+dc < 7
            target = 7*(row+dr) + col+dc
            self.assertEqual(step(at, direction, set()), (target,0,1) if valid else (at,0,0))
            if valid and target != 38:
                self.assertEqual(step(at, direction, {target}), (at,target+1,0))
        self.assertEqual([step(38,d,{31,37,39}) for d in range(2,6)],
                         [(38,32,0), (38,0,0), (38,38,0), (38,40,0)])
        self.assertEqual(step(30,4,{29}), (30,30,0))  # C5 looks left at B5.

    def test_only_explicit_confirm_can_write(self):
        confirm = section('Confirm', 'Walk')
        self.assertIn('mes .@preview$;', confirm)
        gate = re.search(r'if \(select\("取消，回接待处:确认" \+ \.@verb\$\[\.@action\]\) != (\d+)\) goto L_Back; '
                         r'clear; if \(gettimetick\(0\) >= \.@expires\) goto L_Expired; ', confirm)
        self.assertIsNotNone(gate)
        calls = re.findall(r'if \(\.@action == (\d+)\) \.@result = cz_home_do\((\d+), ([^)]*)\);', confirm[gate.end():])
        self.assertEqual(len(calls), NPC.count('cz_home_do('))
        expected = ['0, 0, 0', '.@piece, .@slot, .@turn', '.@src, .@slot, 0', '.@src, 0, 0', '.@src, 0, 0'] + ['0, 0, 0'] * 4
        self.assertEqual(calls, [(str(i), str(i), args) for i, args in enumerate(expected, 1)])
        for action, pick, age in product(range(1, 10), (0, 1, 2, 3, 255), (0, 29999, 30000, 30001)):
            submitted = [int(i) for guard, i, _ in calls if int(guard) == action and pick == int(gate[1]) and age < 30000]
            self.assertEqual(submitted, [action] if pick == 2 and age < 30000 else [])
        self.assertIn('else close; if (.@result != 1) goto L_Error; mes "[家园接待员] 已核实："', confirm)
        self.assertTrue(confirm.endswith('goto L_Return;'))

    def test_failure_is_not_a_receipt_or_retry(self):
        error = section('Error', 'Return')
        messages = dict(re.findall(r'if \(\.@result == (-\d+)\) mes "([^"]+)";', error))
        for status, phrase in enumerate(('暂未开放', '已过期', '尚无小屋', '双向好友', '格位冲突', '邀请已失效',
                                         '正忙', '金币不足', '已有小屋'), 2):
            self.assertIn(phrase, messages[str(-status)])
        self.assertNotIn('-1', messages)
        self.assertTrue(error.endswith('else mes "结果未核实。请先重查，不要重复提交。";'))
        self.assertNotIn('cz_home_', NPC.split('L_Expired: ', 1)[1])
        self.assertTrue(NPC.endswith('L_Return: if (select("取消，离开:回接待处") != 2) close; L_Back: clear; goto L_Desk; }'))


if __name__ == '__main__':
    unittest.main()
