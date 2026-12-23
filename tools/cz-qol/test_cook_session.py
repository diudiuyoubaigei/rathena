#!/usr/bin/env python3
"""Offline cook dialogue contracts and tray arithmetic; does not run the script VM."""
from pathlib import Path
import re
import unittest


ROOT = Path(__file__).resolve().parents[2]
SOURCE = (ROOT / 'npc/custom/cz/cz_life.txt').read_text(encoding='utf-8')
NPC = re.sub(r'//.*', '', SOURCE.split('::cz_cook\t', 1)[1].split('\n}', 1)[0])
TAKEAWAY = 'L_CzDrinks:' + NPC.split('L_CzDrinks:', 1)[1].split('L_CzCookError:', 1)[0]
NPC = NPC.replace(TAKEAWAY, '')
PREP, SERVE = NPC.split('L_CzNextDish:')
SERVE, STOCK = SERVE.split('L_CzStock:')
ASK, PAY = SERVE.split('if (select("先不做:确认扣料和手工费，吃一份") != 2) close;')
PAY, RESULT = PAY.split('specialeffect2 EF_HEAL2;')


def values(name):
    line = re.search(r'setarray \.@' + re.escape(name) + r'\[0\], ([^;]+);', PREP)[1]
    return [v.strip(' "') for v in line.split(',')]


class CookSession(unittest.TestCase):
    def test_generated_recipes_independent_materials_and_effects(self):
        rules = (ROOT / 'src/common/cz_life_rules.inc').read_text(encoding='utf-8')
        rows = re.findall(r'\{Food::(\w+)_food, (\d+), \{(\d+), (\d+)\}, \{(\d+), (\d+)\}\}', rules)
        attrs = [row[0].upper() for row in rows]
        self.assertEqual(attrs, 'STR AGI VIT DEX INT LUK'.split())
        self.assertEqual(values('sc'), ['SC_' + a + 'FOOD' for a in attrs])
        self.assertEqual(values('cash'), ['SC_FOOD_' + a + '_CASH' for a in attrs])
        self.assertEqual(values('desc$'), ['力量 +3', '敏捷 +3', '体质 +3', '灵巧 +3', '智力 +3', '幸运 +3'])
        self.assertEqual(values('name$'), '葡萄酒 苹果酒 胡萝卜浓汤 香烤鲜鱼 水果拼盘 柠檬蜂蜜茶'.split())
        for i, name in enumerate(('cost', 'm1', 'n1', 'm2', 'n2'), 1):
            self.assertEqual(values(name), [row[i] for row in rows])
        ids = [v for v in values('m1') + values('m2') if v != '0']
        self.assertEqual(len(ids), len(set(ids)), 'combined preview needs aggregation if recipes share materials')

    def test_entry_menu_sizes_and_free_estimate(self):
        self.assertIn('prontera,166,185,4\tscript\t老饕::cz_cook', SOURCE)
        self.assertEqual(NPC.encode('gbk').decode('gbk'), NPC)
        dishes = list(zip(values('name$'), values('desc$'), strict=True))
        menus = [''.join(f'[藏] {n} {d} 已尝:' for n, d in dishes) + '我的收藏:自选套餐:不吃了:现在能点什么:调饮料带走',
                 ''.join(f'{n} {d}:' for n, d in dishes) + '重查:返回菜单',
                 ''.join(f'[选] {n} {d}:' for n, d in dishes) + '返回菜单:查看第一道',
                 '查看一份并确认:试算份数（不扣费）:取消收藏:换一道菜:离开:打包带走（每份 20 分钟）']
        menus += re.findall(r'select\("([^"\n]+)"\)', NPC)
        self.assertEqual(len(menus), NPC.count('select('))
        for menu in menus:
            self.assertLess(len(menu.encode('gbk')), 255)
        self.assertIn('if (.@pick < 0 || .@pick > .@size + 1) close;', PREP)
        self.assertIn('.@k = .@order[.@pick];', PREP)
        self.assertIn('cz_cook_fav = cz_cook_fav ^ .@bit;', PREP)
        self.assertIn('if (input(.@qty, 0, 99) != 0) close;', PREP)
        self.assertIn('if (.@qty > 0) .@parts = .@qty;', PREP)
        self.assertRegex(PREP, r'if \(\.@parts > 1\) \{\s*\.@parts = 1;\s*goto L_CzPrep;')
        self.assertNotRegex(SERVE, r'\.@(?:qty|parts|fee)\b')

    def test_plan_and_each_possible_stopping_point(self):
        self.assertIn('.@tray = .@tray ^ (1 << .@pick);', PREP)
        self.assertIn('.@fee += .@cost[.@i];', PREP)
        for col in '12':
            self.assertIn(f'.@n{col}[.@i] - .@have{col}[.@i]', PREP)
        self.assertIn('.@food[.@i] >= 3 || .@boost[.@i] >= 3', PREP)
        self.assertIn('.@goal && .@ready == .@goal && !.@blocked && .@wallet >= .@fee;', PREP)
        self.assertIn('if (!.@start) close;', PREP)
        self.assertIn('while (.@k < .@count && !(.@tray & (1 << .@k))) .@k++;', ASK)
        self.assertIn('if (.@k >= .@count) close;', ASK)
        self.assertRegex(RESULT, r'\.@tray = \.@tray & ~\.@bit;\s*\.@done\+\+;')
        self.assertIn('if (!.@tray || .@done >= .@goal) close;', RESULT)
        self.assertRegex(RESULT, r'if \(select\("停止上菜:继续下一道"\) != 2\) close;\s*clear;\s*goto L_CzNextDish;')
        costs = list(map(int, values('cost')))
        for mask in range(1, 1 << len(costs)):
            chosen = [i for i in range(len(costs)) if mask & (1 << i)]
            wallet = sum(costs[i] for i in chosen)
            for done, dish in enumerate(chosen):
                self.assertEqual(mask.bit_count(), len(chosen) - done)
                self.assertEqual(wallet, sum(costs[i] for i in chosen[done:]))
                self.assertEqual(mask & -mask, 1 << dish)
                mask &= ~(1 << dish)
                wallet -= costs[dish]
            self.assertEqual((mask, wallet), (0, 0))

    def test_snapshot_protects_both_ingredients(self):
        self.assertIn('.@id = getarg(0);', STOCK)
        self.assertLess(STOCK.index('.@row < 0 || .@row >= @inventorylist_count'), STOCK.index('[.@row]'))
        for check in ('@inventorylist_amount[.@row] != .@n', 'rentalcountitem(.@id)', '@inventorylist_favorite',
                      '@inventorylist_bound', '@inventorylist_equip', '@inventorylist_uniqueid$[.@row] != "0"',
                      'countitem4(.@id, 1, 0, 0, 0, 0, 0, 0, 0, .@zero, .@zero, .@zero) != .@n'):
            self.assertIn(check, STOCK)
        for section, idx in ((PREP, 'i'), (PAY, 'k')):
            self.assertLess(section.index('getinventorylist;'), section.index('callsub(L_CzStock'))
            self.assertRegex(section, rf'if \(\.@m2\[\.@{idx}\]\) [^;]*callsub\(L_CzStock, \.@m2\[\.@{idx}\]\);')
        for check in ('.@a >= .@n1[.@k]', '.@a == .@have1[.@k]', '.@b < .@n2[.@k]', '.@b != .@have2[.@k]',
                      'Zeny >= .@cost[.@k]', 'Zeny == .@wallet', 'if (!.@enough)'):
            self.assertIn(check, PAY[:PAY.index('sc_start ')])

    def test_takeaway_checks_everything_after_the_last_input(self):
        drinks, pack = TAKEAWAY.split('L_CzPack:')
        self.assertNotRegex(drinks, r'\b(?:getitem|delitem)\b|Zeny\s*[-+]?=')
        final = pack.split('input(.@qty, 0, .@max)', 1)[1]
        self.assertNotRegex(final, r'\b(?:select|prompt|next|input|sleep2?)\b')
        order = ['getinventorylist;', 'Zeny < .@price * .@qty', 'if (!checkweight(.@out, .@qty))',
                 'delitem .@need1, .@per1 * .@qty;', 'delitem .@need2, .@per2 * .@qty;',
                 'Zeny -= .@price * .@qty;', 'getitem .@out, .@qty;', 'callfunc "F_CzDayLife";']
        positions = [final.index(token) for token in order]
        self.assertEqual(positions, sorted(positions))
        for token in ('delitem ', 'getitem ', 'Zeny -='):
            self.assertEqual(final.count(token), 2 if token == 'delitem ' else 1)

    def test_only_one_confirmed_settlement_and_no_retry(self):
        self.assertNotRegex(NPC, r'\b(?:getitem|checkweight|sc_end|attachrid|query_sql|sleep2?|progressbar|freeloop)\b')
        self.assertNotRegex(PAY + STOCK, r'\b(?:select|prompt|next|for|while|input)\b')
        self.assertNotRegex(PREP + ASK + STOCK + RESULT, r'\b(?:sc_start|delitem|F_CzDayLife)\b|Zeny\s*[-+]?=')
        for kind in ('sc', 'cash'):
            for op in ('> 3', '== 3', '!= .@'):
                self.assertIn(f'getstatus(.@{kind}[.@k], 1) {op}', PAY[:PAY.index('sc_start ')])
        order = ['sc_start .@sc[.@k], 1800000, 3;', 'if (getstatus(.@sc[.@k], 1) != 3)',
                 'delitem .@m1[.@k], .@n1[.@k];', 'countitem(.@m1[.@k]) != .@a - .@n1[.@k]',
                 'delitem .@m2[.@k], .@n2[.@k];', 'countitem(.@m2[.@k]) != .@b - .@n2[.@k]',
                 'Zeny -= .@cost[.@k];', 'if (Zeny != .@wallet)', 'cz_cook_taste = cz_cook_taste | .@bit;',
                 'callfunc "F_CzDayLife";']
        positions = [PAY.index(token) for token in order]
        self.assertEqual(positions, sorted(positions))
        self.assertEqual(re.findall(r'goto (\w+);', PAY), ['L_CzCookError'] * 3)
        self.assertRegex(RESULT, r'L_CzCookError:\s*mes [^;]+;\s*close;\s*$')
        for token, count in [('sc_start ', 1), ('delitem ', 2), ('Zeny -=', 1), ('F_CzDayLife', 1)]:
            self.assertEqual(NPC.count(token), count)


if __name__ == '__main__':
    unittest.main()
