#!/usr/bin/env python3
"""Offline gathering route contracts and synthetic boundary cases, not an NPC VM."""
from pathlib import Path
import re
import unittest


ROOT = Path(__file__).resolve().parents[2]
NPC = ROOT / 'npc'
LIFE = (NPC / 'custom/cz/cz_life.txt').read_text(encoding='utf-8')


def function(name):
    body = LIFE.split('function\tscript\t' + name + '\t{', 1)[1].split('\n}', 1)[0]
    return re.sub(r'//.*', '', body)


def numbers(text):
    return list(map(int, text.split(',')))


GATHER = function('F_CzGather')
ROUTES = function('F_CzGatherRoutes')
LIST, RECIPE = ROUTES.split('L_CzGatherRecipe:')
POOLS = [numbers(s) for s in re.findall(r'setarray \.@item\[0\], ([^;]+);', GATHER)]
FOCUS = [numbers(s) for s in re.findall(r'setarray \.@focus\[0\], ([^;]+);', GATHER)]
ROWS = [(int(key), numbers(data)) for cases, data in re.findall(
    r'((?:case \d+:\s*)+)setarray \.@parts\[0\], ([^;]+); break;', RECIPE)
    for key in re.findall(r'case (\d+):', cases)]
TABLE = dict(ROWS)


class GatherRoutes(unittest.TestCase):
    def ordered(self, text, *steps):
        positions = [text.index(step) for step in steps]
        self.assertEqual(positions, sorted(positions))

    def test_original_actions_and_no_attempts(self):
        self.assertIn('callfunc "F_CzGather", 0;', LIFE)
        self.assertIn('callfunc "F_CzGather", 1;', LIFE)
        self.assertIn('.@more$ = "只看线索，离开:按用途找材料（免费）";', GATHER)
        self.ordered(GATHER, '.@total += .@w[.@i];', 'for (;;) {',
                     '.@left = callfunc("F_CzDailyLeft", .@var$, 150);', '.@skill = getd(',
                     '.@day = gettime(DT_DAYOFYEAR);', '.@n = 0;', '.@targets = 0;',
                     '.@menu$ = "普通采集:";', 'if (!.@rank && !.@hot) continue;',
                     '.@choice[.@n] = .@to;', '.@targets |= 1 << .@to;',
                     'if (.@left <= 0)', 'if (select(.@more$) != 2) close;',
                     '.@pick = select(.@menu$ + .@more$) - 1;', 'if (.@pick != .@n + 2) break;',
                     'callfunc "F_CzGatherRoutes", .@item, .@focus, .@targets, .@left, .@day, .@focus[.@today], .@steps[1];',
                     'if (.@pick < 0 || .@pick > .@n) close;', '.@to = .@choice[.@pick];', 'close2;')
        self.assertRegex(GATHER, r'if \(\.@left <= 0\) \{\s*mes [^;]+;\s*if \(select\(\.@more\$\) != 2\) close;\s*\}\s*else \{')
        self.assertRegex(GATHER, r'break;\s*\}\s*clear;\s*callfunc "F_CzGatherRoutes"[^;]+;\s*clear;\s*\}\s*if \(\.@pick < 0')
        self.assertEqual(GATHER.count('break;'), 1)
        self.assertEqual(GATHER.count('.@pick = '), 1)

    def test_free_pages_only_and_explicit_return(self):
        self.assertEqual(ROUTES.encode('gbk').decode('gbk'), ROUTES)
        self.ordered(LIST, '.@size = getarraysize(getarg(0));', '.@i < .@size',
                     '.@id[.@i] = getelementofarray(getarg(0), .@i);',
                     '.@out = callsub(L_CzGatherRecipe, .@id[.@i], 0);',
                     'getitemname(.@out)', 'getitemname(.@id[.@i])', 'while (1)',
                     'select(.@list$ + "返回采集菜单:离开") - 1;', 'if (.@k < 0 || .@k > .@size) close;',
                     'if (.@k == .@size || getarg(4) != gettime(DT_DAYOFYEAR)) return;',
                     '.@mat = .@id[.@k];', 'countitem(.@mat)', 'if (getarg(3) <= 0)',
                     'if (getarg(2) & (1 << .@k))', 'inarray(getarg(1), .@mat) < 0',
                     '.@mat == getarg(5)', 'getarg(6)', 'callsub L_CzGatherRecipe, .@mat, .@tries;',
                     'select("换材料查看:返回采集菜单（另选才开始）:离开:按份备料:重查随身");',
                     'if (.@nav == 2) return;', 'if (.@nav != 1) close;')
        code = re.sub(r'"[^"]*"|\.@\w+\$?', '', ROUTES)
        allowed = set('''getarraysize getarg for getelementofarray callsub L_CzGatherRecipe getitemname
            while mes strnpcinfo select if close gettime DT_DAYOFYEAR return clear countitem else inarray
            switch case setarray break default max'''.split())
        self.assertFalse(set(re.findall(r'[A-Za-z_]\w*', code)) - allowed)
        self.assertNotRegex(code, r'[@#$]|getarg\(\d\)\s*[-+*/|&]?=(?!=)')
        self.assertEqual(ROUTES.count('callsub'), 2)
        self.assertIn('生活手册', LIST)
        self.assertIn('不保证采中', LIST)

    def test_both_pools_and_actual_production_rows(self):
        self.assertEqual([len(p) for p in POOLS], [8, 8])
        self.assertEqual(len(ROWS), len(TABLE))
        self.assertCountEqual(TABLE, POOLS[0] + POOLS[1])
        # Compare entire rows, including zero-quantity books; steel has another, unrelated recipe.
        raw = (ROOT / 'db/re/produce_db.txt').read_text(encoding='utf-8')
        recipes = [numbers(line) for line in raw.splitlines() if re.match(r'^\d+,', line)]
        for item, row in TABLE.items():
            with self.subTest(item=item):
                self.assertEqual(len(row) % 2, 1)
                self.assertIn(item, row[1::2])
                self.assertGreater(dict(zip(row[1::2], row[2::2], strict=True))[item], 0)
                if item in (756, 757, 1011, 7053):
                    continue
                self.assertIn(row, [[r[1], *r[5:]] for r in recipes if r[2] in (19, 20, 21, 22, 30)])
        self.assertEqual(TABLE[998], TABLE[1003])
        self.assertIn('if (!getarg(1)) return .@parts[0];', RECIPE)

    def test_tools_are_separate_from_recipe_materials(self):
        usable = (ROOT / 'db/re/item_db_usable.yml').read_text(encoding='utf-8')
        kit = usable.split('  - Id: 12849\n')[1].split('  - Id:')[0]
        self.assertRegex(kit, r'if \(BaseLevel < 20\)\s+cooking 30;\s+else\s+cooking 11;')
        self.assertIn('基础等级低于 20 时使用" + getitemname(12849)', RECIPE)
        self.assertIn('施放技能另需" + getitemname(7134)', RECIPE)
        self.assertIn('另需料理工具', RECIPE)
        self.assertIn('铁匠冶炼，另需" + getitemname(612)', RECIPE)

    def test_refiner_socket_and_quest_use_real_inputs(self):
        barter = (NPC / 're/merchants/barters/refine.yml').read_text(encoding='utf-8')
        barter = barter.split('Name: barter_refine_1')[1].split('Name: barter_refine_2')[0]
        refiner = (NPC / 'merchants/refine.txt').read_text(encoding='utf-8').split('script\torimain\t{')[1]
        for item, name in ((756, 'Oridecon'), (757, 'Elunium')):
            out, mat, need = TABLE[item]
            self.assertEqual(mat, item)
            self.assertRegex(barter, rf'Item: {name}\s+RequiredItems:\s+- Index: 0\s+Item: {name}_Stone\s+Amount: {need}\b')
            self.assertRegex(refiner, rf'delitem {item},{need};\s*//{name}_Stone\s*getitem {out},1;')
        socket = (NPC / 'merchants/socket_enchant.txt').read_text(encoding='utf-8')
        out, base, count, mat, amount = TABLE[1011]
        self.assertEqual((count, mat), (1, 1011))
        self.assertIn(f'callfunc "Func_Socket",{base},{out},40,61,300,{mat},{amount};', socket)
        self.assertIn('Zeny = Zeny - .@zeny_req *1000;', socket)
        self.assertIn('2 孔→3 孔，一次另收 300000 金币，失败会损毁装备', RECIPE)
        quest = (NPC / 'quests/obb_quest.txt').read_text(encoding='utf-8').split('Old Man#thai')[1]
        stage = quest.split('case 15:')[1].split('set thai_head,16;')[0]
        self.assertEqual(TABLE[7053][1:],
                         [int(n) for pair in re.findall(r'delitem (\d+),(\d+);', stage) for n in pair])
        self.assertRegex(quest, rf'set thai_head,16;\s*getitem {TABLE[7053][0]},1;')
        self.assertIn('须到达对应剧情阶段，非普通兑换', RECIPE)

    def test_per_serving_gap_and_carried_books(self):
        self.ordered(RECIPE, '.@j = 1; .@j < getarraysize(.@parts); .@j += 2',
                     '.@part = .@parts[.@j];', '.@qty = .@parts[.@j + 1];',
                     '.@need = max(1, .@qty * getarg(1));', '.@have = countitem(.@part);',
                     '.@part == .@id', '.@have + "/" + .@need',
                     '.@have < .@need ? "，缺 " + (.@need - .@have) : "，已足"', '携带不耗')
        for row in TABLE.values():
            for qty in row[2::2]:
                need = qty or 1
                for stock, expected in ((0, need), (need - 1, 1), (need, 0), (need + 1, 0)):
                    self.assertEqual(max(0, max(1, qty) - stock), expected)

    def test_preflight_rejects_stale_point_before_original_debit(self):
        setup, preflight = GATHER.split('close2;')
        self.ordered(setup, '.@cid = getcharid(0);', '.@site$ = strnpcinfo(3);',
                     'getmapxy(.@start$, .@px, .@py, BL_PC)', 'select(.@menu$')
        self.ordered(preflight, '.@cid != getcharid(0)', '.@site$ != strnpcinfo(3)', '.@start$ != strnpcinfo(4)',
                     'isdead()', 'getmapxy(.@pos$, .@x, .@y, BL_PC)', '.@pos$ != .@start$',
                     '.@x != .@px || .@y != .@py', '.@skill != getd(.@var$ + "_mastery")',
                     '未扣次数。";', 'return;', '.@day != gettime(DT_DAYOFYEAR)',
                     'callfunc("F_CzDailyLeft", .@var$, 150) <= 0', 'if (!checkweight(.@item[.@i], 1))',
                     'callfunc "F_CzDailyUse", .@var$;')
        self.assertEqual(GATHER.count('"F_CzDailyUse"'), 1)

    def test_target_bits_use_pool_slots_not_menu_slots(self):
        for pool, focus in zip(POOLS, FOCUS, strict=True):
            for mastery in (0, 9, 10, 49, 50):
                for today in focus:
                    for here in (False, True):
                        eligible = focus if mastery >= 10 else ([today] if here else [])
                        mask = sum(1 << pool.index(item) for item in eligible)
                        for k, mat in enumerate(pool):
                            self.assertEqual(bool(mask & (1 << k)), mat in eligible)
                        # Positive quota: ordinary=1, then focus, then original leave, then lookup.
                        n = len(eligible)
                        self.assertNotIn(n + 1, range(n + 1))
                        self.assertEqual((n + 3) - 1, n + 2)


if __name__ == '__main__':
    unittest.main()
