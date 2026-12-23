#!/usr/bin/env python3
"""Offline contracts for the cook's read-only, one-dish readiness menu; no NPC VM."""
import re
import unittest

from test_cook_session import PREP, STOCK, values


MENU, CHOOSE = ' '.join(PREP.split()).split('L_CzChoose:')
CHOOSE, DETAIL = CHOOSE.split('L_CzPrep:')
DETAIL, READY = DETAIL.split('L_CzReady:')
READY, TRAY = READY.split('L_CzTray:')


class CookReady(unittest.TestCase):
    def test_append_after_exit_even_with_empty_favorites(self):
        self.assertIn('if (.@only && !.@star) continue;', MENU)
        self.assertIn('if (!.@size) mes "还没有收藏。', MENU)
        self.assertTrue(MENU.rstrip().endswith(
            '.@pick = select(.@menu$ + (.@only ? "全部菜单" : "我的收藏") + ":自选套餐:不吃了:现在能点什么:调饮料带走") - 1; '
            'if (.@pick == .@size + 3) { clear; goto L_CzReady; } '
            'if (.@pick == .@size + 4) { clear; goto L_CzDrinks; } '
            'if (.@pick < 0 || .@pick > .@size + 1) close; clear; '
            'if (.@pick == .@size) { .@only = !.@only; goto L_CzDishes; } '
            '.@combo = (.@pick == .@size + 1);'))
        self.assertNotIn('.@only', READY)

    def test_one_fresh_list_and_all_reasons_per_dish(self):
        self.assertIn('全部菜品按单点一份估算，仅供参考', READY)
        self.assertIn('只计单堆普通食材', READY)
        self.assertIn('以确认时的复核为准', READY)
        self.assertTrue(READY.lstrip().startswith('.@wallet = Zeny;'))
        self.assertEqual((READY + STOCK).count('getinventorylist;'), 1)
        self.assertIn('getinventorylist; .@menu$ = ""; .@size = 0; '
                      'for (.@i = 0; .@i < .@count; .@i++) { .@why$ = "";', READY)
        self.assertEqual(READY.count('callsub('), 2)
        for n, var in ((1, 'a'), (2, 'b')):
            guard = 'if (.@m2[.@i]) { ' if n == 2 else ''
            self.assertIn(guard + f'.@{var} = callsub(L_CzStock, .@m{n}[.@i]); '
                          f'if (.@{var} < .@n{n}[.@i]) .@why$ += " 缺" + getitemname(.@m{n}[.@i]) '
                          f'+ " x" + (.@n{n}[.@i] - .@{var});', READY)
        self.assertIn('if (.@wallet < .@cost[.@i]) .@why$ += " 缺" + (.@cost[.@i] - .@wallet) + " 金币";', READY)
        self.assertIn('if (getstatus(.@sc[.@i], 1) >= 3 || getstatus(.@cash[.@i], 1) >= 3) .@why$ +=', READY)
        self.assertIn('(.@why$ == "" ? " 可点" : " 暂不可点：" + .@why$);', READY)
        self.assertNotIn('else', READY)

    def test_sparse_mapping_refresh_back_and_cancel(self):
        self.assertIn('if (.@why$ != "") continue; .@order[.@size] = .@i; .@size++; '
                      '.@menu$ += .@name$[.@i] + " " + .@desc$[.@i] + ":"; } '
                      'if (!.@size) mes "现在没有能点的菜。";', READY)
        self.assertTrue(READY.rstrip().endswith(
            '.@pick = select(.@menu$ + "重查:返回菜单") - 1; '
            'if (.@pick < 0 || .@pick > .@size + 1) close; clear; '
            'if (.@pick == .@size) goto L_CzReady; if (.@pick == .@size + 1) goto L_CzDishes; '
            '.@combo = 0; goto L_CzChoose;'))
        names = values('name$')
        for mask in range(1 << len(names)):
            order = [i for i in range(len(names)) if mask & (1 << i)]
            menu = [names[i] for i in order] + ['重查', '返回菜单']
            for choice in (0, *range(1, len(menu) + 2), 255):
                pick = choice - 1
                dish = order[pick] if 0 <= pick < len(order) else None
                label = menu[pick] if 0 <= pick < len(menu) else None
                self.assertEqual(dish, names.index(label) if label in names else None)

    def test_read_only_then_fresh_original_single_detail(self):
        code = re.sub(r'"[^"]*"', '', READY)
        code = re.sub(r'\.@\w+\$?(?:\[\.@\w+\])?\s*(?:\+?=(?!=)|\+\+)', '', code)
        self.assertNotRegex(code, r'(?<![!=<>])=(?!=)|\+\+|--')
        commands = set(re.findall(r'[a-zA-Z_.$@#][\w$]*', re.sub(r'\.@\w+\$?', '', code)))
        allowed = set('Zeny mes getinventorylist for if callsub L_CzStock getitemname getstatus continue '
                      'select close clear goto L_CzReady L_CzDishes L_CzChoose'.split())
        self.assertFalse(commands - allowed)
        self.assertEqual(CHOOSE.strip(), '.@tray = 0; .@done = 0; if (!.@combo) { .@k = .@order[.@pick]; '
                         '.@bit = 1 << .@k; .@tray = .@bit; .@parts = 1; }')
        self.assertTrue(DETAIL.lstrip().startswith('.@wallet = Zeny; if (.@tray) getinventorylist;'))
        for check in ('callsub(L_CzStock, .@m1[.@i])', 'callsub(L_CzStock, .@m2[.@i])',
                      'getstatus(.@sc[.@i], 1)', 'getstatus(.@cash[.@i], 1)', 'if (.@combo) goto L_CzTray;'):
            self.assertIn(check, DETAIL.split('select(', 1)[0])
        self.assertIn('.@action = select(', DETAIL)
        self.assertTrue(DETAIL.rstrip().endswith('goto L_CzNextDish;'))


if __name__ == '__main__':
    unittest.main()
