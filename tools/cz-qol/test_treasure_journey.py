#!/usr/bin/env python3
"""Offline treasure contracts and synthetic boundaries; no character or server state."""
import operator
from pathlib import Path
import re
import unittest
from zlib import crc32


ROOT = Path(__file__).resolve().parents[2]
SOURCE = (ROOT / 'npc/custom/cz/cz_adventure.txt').read_text(encoding='utf-8')
FITS = SOURCE.split('function\tscript\tF_CzLootFits\t')[1].split('\n}')[0]
TREASURE = re.sub(r'//.*', '', SOURCE.split('function\tscript\tF_CzTreClue\t')[1].split('function\tscript\tF_CzMapName\t')[0])
CLUE, REST = TREASURE.split('function\tscript\tF_CzTrePrep\t')
PREP, REST = REST.split('prontera,170,189,4\tscript\t寻宝人::cz_treasure\t')
SHOP, SPOTS, COMMANDS = REST.split('OnInit:')
SHOP, TRAIL = SHOP.split('L_Trail:')
SITES = re.findall(r'"(\w+,\d+,\d+)"', SPOTS)
HELD, BUY = SHOP.split('\n\t}\n', 1)
BINDINGS, STATUS = COMMANDS.split('OnClue:')
STATUS, DIG = STATUS.split('OnDig:')
BEFORE, AFTER = DIG.split('progressbar "ffff00", 3;')
RECHECK, PAYOUT = AFTER.split('cz_tre_map$ = "";')
PAYOUT, FULL = PAYOUT.split('L_NoRoom:')
AWARDS, FOUND = PAYOUT.split('L_Found:')
CHECK = 'callfunc("F_CzLootFits", .@item, 1, 15, 30000)'
DAILY = 'callfunc("F_CzDailyLeft", "cz_tre", 5)'


def array(text, name):
    values = re.search(r'setarray \.@' + name + r'\[0\],\s*([^;]+);', text)[1]
    return list(map(int, values.split(',')))


def rejected(guard, values):
    """Apply only the NPC's OR-ed comparisons to supplied observations, never eval script."""
    compare = {'!=': operator.ne, '==': operator.eq, '<=': operator.le, '<': operator.lt, '>': operator.gt}
    for term in guard.split(' || '):
        if term in values:
            if values[term]:
                return True
            continue
        lhs, op, rhs = term.rsplit(' ', 2)
        limit = int(rhs) if rhs.isdigit() else ('' if rhs == '""' else values[rhs])
        if compare[op](values[lhs], limit):
            return True
    return False


class TreasureJourney(unittest.TestCase):
    def test_original_sites_and_approximate_clues(self):
        self.assertEqual(TREASURE.encode('gbk').decode('gbk'), TREASURE)
        sites = SITES
        self.assertEqual((len(sites), len(set(sites)), len({s.split(',')[0] for s in sites})), (56, 56, 14))
        # Lock the original ordered table without duplicating its solutions.
        self.assertEqual(crc32(';'.join(sites).encode('ascii')), 0x5ef15553)
        for token in ('if (cz_tre_map$ == "")', '普隆德拉 (170,189)', '.@same && .@d <= 3',
                      '(.@same && .@d <= 15) ? 5 : 10', '.@d > 40 ? "还远" : (.@d > 15 ? "快到了" : "很近了")',
                      '.@x < cz_tre_x ? "东" : (.@x > cz_tre_x ? "西" : "")',
                      '.@y < cz_tre_y ? "北" : (.@y > cz_tre_y ? "南" : "")'):
            self.assertIn(token, CLUE)
        for axis in 'xy':
            self.assertIn(f'.@{axis}0 = cz_tre_{axis} / .@size * .@size;', CLUE)
            self.assertIn(f'(.@{axis}0 + .@size - 1)', CLUE)
        self.assertNotRegex(TREASURE, r'(?:return|mes|dispbottom|announce) [^;]*(?:cz_tre_[xy]|\.spot\$|\.@part\$|\.@t[xy])')

    def test_free_status_and_double_discard(self):
        self.assertIn('bindatcmd "treasure", strnpcinfo(3) + "::OnClue", 0, 100;', BINDINGS)
        self.assertIn('if (cz_tre_map$ != "")', STATUS)
        preview, discard = HELD.split('next;')
        for path in (preview, STATUS, BUY):
            self.assertIn('callfunc("F_CzTreClue")', path)
            self.assertIn('callfunc("F_CzTrePrep")', path)
        self.assertNotRegex(CLUE + PREP + preview + STATUS,
                            r'cz_tre_\w+\$?\s*=(?!=)|Zeny\s*[-+]?=|\b(?:F_CzDaily\w+|F_CzGive|F_CzPick|rand|getitem|monster|progressbar|OnDig|useatcmd)\b')
        self.assertIn('25% 几率遇到宝箱怪', PREP)
        self.assertIn('背包和钱包能装下最大奖励', PREP)
        self.assertIn('装不下最大奖励', PREP)
        self.assertRegex(discard, r'^\s*\.@choice = select\("保留藏宝图:扔掉这张图:寻宝足迹"\);\s*'
                         r'if \(\.@choice == 3\) goto L_Trail;\s*if \(\.@choice != 2\)\s*close;\s*'
                         r'mes "丢弃不退还金币或今日次数。";\s*if \(select\("保留藏宝图:确认丢弃"\) != 2\)\s*close;\s*cz_tre_map\$ = "";')
        self.assertEqual(TREASURE.count('cz_tre_map$ = "";'), 2)

    def test_default_cancel_then_fresh_purchase_checks(self):
        quote, confirm = BUY.split('if (.@choice != 2)')
        for token in (DAILY, '每张 5000 金币', '今日还可买 " + .@left', '现有 " + Zeny', '购后剩余 " + (Zeny - 5000)',
                      '还差 " + (5000 - Zeny)', '25% 几率遇到宝箱怪', '金币和次数均不退还'):
            self.assertIn(token, quote)
        self.assertRegex(quote, r'if \(\.@left <= 0 \|\| Zeny < 5000\) \{\s*'
                         r'if \(select\("离开:寻宝足迹"\) == 2\) goto L_Trail;\s*close;\s*\}\s*'
                         r'\.@choice = select\("暂不购买:确认购买（5000 金币）:寻宝足迹"\);\s*'
                         r'if \(\.@choice == 3\) goto L_Trail;\s*$')
        self.assertRegex(confirm, r'^\s*close;\s*clear;\s*\.@left = ' + re.escape(DAILY) + ';')
        before, paid = confirm.split('Zeny -= 5000;')
        guard = re.search(r'if \(([^\n]+)\) \{\s*mes [^;]+;\s*close;\s*\}', before)[1]
        self.assertNotRegex(quote + before, r'Zeny\s*[-+]?=|F_CzDailyUse|rand\(|cz_tre_\w+\$?\s*=(?!=)')
        for held in ('', 'other'):
            for left in (-1, 0, 1, 5):
                for cash in (0, 4999, 5000, 5001):
                    self.assertEqual(rejected(guard, {'cz_tre_map$': held, '.@left': left, 'Zeny': cash}),
                                     bool(held) or left < 1 or cash < 5000)
        self.assertNotRegex(confirm, r'\b(?:select|prompt|next|sleep2?|progressbar)\b')
        self.assertRegex(paid, r'^\s*callfunc "F_CzDailyUse", "cz_tre";\s*\.@i = rand\(getarraysize\(\.spot\$\)\);')
        for token in ('F_CzDailyUse', 'Zeny -=', 'cz_tre_map$ = .@part$[0];', 'cz_tre_x = atoi(.@part$[1]);', 'cz_tre_y = atoi(.@part$[2]);'):
            self.assertEqual(TREASURE.count(token), 1)

    def test_capacity_matches_worst_alternative_at_all_three_checks(self):
        ids = array(BEFORE, 'item')
        self.assertEqual(array(PREP, 'item'), ids)
        self.assertEqual(ids, [0, 501, 502, 503, 644, 730, 603, 617])
        self.assertIn('if (' + CHECK + ')', PREP)
        for stage in (BEFORE, RECHECK):
            self.assertTrue(stage.rstrip().endswith('if (!' + CHECK + ') goto L_NoRoom;'))
        self.assertRegex(FULL, r'藏宝图已保留。";\s*end;')
        self.assertIn('Zeny > MAX_ZENY - getarg(3) || !checkweight(1201, .@rolls)', FITS)
        self.assertIn('countitem(.@id) + .@qty > 30000 || !checkweight(.@id, .@qty)', FITS)
        split = int(re.search(r'\.@rolls \* \(\.@i < (\d+) \? getarg\(2\) : 1\)', FITS)[1])
        rolls, stack, cash = map(int, re.search(r'\.@item, (\d+), (\d+), (\d+)\)', PREP).groups())
        self.assertEqual([budget >= cash for budget in (29999, 30000, 30001)], [False, True, True])
        for index in range(1, len(ids)):
            qty = rolls * (stack if index < split else 1)
            last = 30000 - (15 if index <= 3 else 1)
            self.assertLessEqual(last + qty, 30000)
            self.assertGreater(last + 1 + qty, 30000)

    def test_no_replay_or_changed_state_after_bar(self):
        self.assertIn('bindatcmd "dig", strnpcinfo(3) + "::OnDig", 0, 100;', BINDINGS)
        self.assertIn('if (charat(.@atcmd_command$, 0) != "@") end;', BEFORE)
        self.assertRegex(BEFORE, r'if \(\.@atcmd_numparameters \|\| cz_tre_map\$ == ""\)\s*goto OnClue;')
        self.assertIn('.@map$ != cz_tre_map$ || distance(.@x, .@y, cz_tre_x, cz_tre_y) > 3', BEFORE)
        self.assertRegex(BEFORE, r'if \(isdead\(\)\) \{[^}]*end;')
        self.assertIn('.@tx = cz_tre_x;', BEFORE)
        self.assertIn('.@ty = cz_tre_y;', BEFORE)
        self.assertNotRegex(BEFORE + RECHECK + FULL, r'cz_tre_\w+\$?\s*=(?!=)|Zeny\s*[-+]?=|F_CzPick|F_CzGive|monster |rand\(')
        self.assertNotRegex(AFTER, r'\b(?:select|prompt|next|sleep2?|progressbar)\b')
        guard = re.search(r'if \((.*?)\) \{[^}]*end;', ' '.join(RECHECK.split()))[1]
        loc = 'getmapxy(.@here$, .@px, .@py, BL_PC)'
        dist = 'distance(.@px, .@py, cz_tre_x, cz_tre_y)'
        state = {loc: 0, 'isdead()': False, 'cz_tre_map$': 'field', '.@map$': 'field', '.@here$': 'field',
                 'cz_tre_x': 10, '.@tx': 10, 'cz_tre_y': 20, '.@ty': 20, '.@x': 13, '.@px': 13, '.@y': 20, '.@py': 20, dist: 3}
        self.assertFalse(rejected(guard, state))
        for key, changed in [(loc, -1), ('isdead()', True), ('cz_tre_map$', ''), ('cz_tre_map$', 'other'),
                             ('cz_tre_x', 11), ('cz_tre_y', 19), ('.@here$', 'other'), ('.@px', 12), ('.@py', 21), (dist, 4)]:
            self.assertTrue(rejected(guard, {**state, key: changed}), key)

    def test_single_settlement_and_original_odds(self):
        for token in ('rand(100) < 25', 'monster .@map$, .@x, .@y, "--ja--", 1191, 1;', 'callfunc("F_CzPick", .@w)',
                      'if (.@item[.@p] == 0)', '.@z = rand(5000, 30000);', 'Zeny += .@z;',
                      '.@qty = (.@p <= 3 ? rand(5, 15) : 1);', 'getitem .@item[.@p], .@qty;'):
            self.assertEqual(PAYOUT.count(token), 1, token)
        self.assertNotIn('F_CzGive', PAYOUT)
        self.assertEqual(array(PAYOUT, 'w'), [300, 150, 150, 100, 120, 60, 40, 5])
        self.assertRegex(PAYOUT, r'\.@oldmob = \$@mobid\[0\];\s*monster [^;]+1191, 1;\s*'
                         r'if \(\$@mobid\[0\] == \.@oldmob \|\| !unitexists\(\$@mobid\[0\]\)\) \{\s*'
                         r'dispbottom [^;]+;\s*end;\s*\}\s*'
                         r'dispbottom "挖出来的箱子突然动了起来……是宝箱怪！";\s*goto L_Found;\s*'
                         r'\}\s*setarray \.@w')
        self.assertEqual(DIG.count('rand('), 3)

    def test_only_verified_results_reach_the_original_target(self):
        self.assertEqual(TREASURE.count('goto L_Found;'), 1)
        self.assertNotRegex(TREASURE.split('L_Trail:')[0] + SPOTS + COMMANDS.split('L_Found:')[0] + FULL,
                            r'cz_tre_(?:bits|last)\b')
        self.assertRegex(AWARDS, r'\.@cash = Zeny;\s*Zeny \+= \.@z;\s*'
                         r'if \(Zeny != \.@cash \+ \.@z\) \{\s*dispbottom [^;]+;\s*end;\s*\}\s*'
                         r'dispbottom "挖到了一袋钱：" \+ \.@z \+ " Zeny！";\s*\} else \{\s*'
                         r'\.@before = countitem\(\.@item\[\.@p\]\);\s*'
                         r'\.@qty = \(\.@p <= 3 \? rand\(5, 15\) : 1\);\s*'
                         r'getitem \.@item\[\.@p\], \.@qty;\s*'
                         r'if \(countitem\(\.@item\[\.@p\]\) != \.@before \+ \.@qty\) \{\s*'
                         r'dispbottom [^;]+;\s*end;\s*\}\s*'
                         r'dispbottom "获得 " \+ getitemname\(\.@item\[\.@p\]\) \+ " x" \+ \.@qty;\s*'
                         r'if \(\.@item\[\.@p\] == 617\)\s*announce [^;]+;\s*\}\s*$')
        self.assertEqual(' '.join(FOUND.split()),
                         '.@slot = inarray(getvariableofnpc(.spot$, "cz_treasure"), .@map$ + "," + .@tx + "," + .@ty); '
                         'if (.@slot < 0 || .@slot >= 56) end; cz_tre_bits |= 1 << .@slot; '
                         'cz_tre_last = .@slot / 4 + 1; end;')

    def test_trail_is_read_only_and_only_shows_area_counts(self):
        self.assertEqual(TREASURE.count('goto L_Trail;'), 3)
        self.assertEqual(re.findall(r'callfunc\("(\w+)"', TRAIL), ['F_CzMapName'])
        self.assertEqual(re.findall(r'goto (\w+);', TRAIL), ['L_Summary', 'L_Page'])
        code = re.sub(r'"[^"]*"', '""', TRAIL)
        # No character edits, active map, reward, other script call, or public output.
        writes = re.findall(r'([.@#$]*\w+\$?)(?:\[[^\]]+\])?\s*(?:[-+*/|&]?=(?!=)|\+\+|--)', code)
        self.assertTrue(writes and all(name.startswith('.@') for name in writes), writes)
        names = re.findall(r'[a-zA-Z_@#$][\w$]*', re.sub(r'\.@\w+\$?', '', code))
        self.assertEqual(set(names), set('''getarraysize spot$ for explode callfunc if else cz_tre_bits
            cz_tre_last clear mes select close goto L_Summary L_Page'''.split()))
        self.assertIn('explode(.@field$, .spot$[.@i * 4], ",");', TRAIL)
        self.assertIn('.@name$ = callfunc("F_CzMapName", .@field$[0]);', TRAIL)
        self.assertEqual((TRAIL.count('.spot$'), TRAIL.count('.@field$')), (2, 2))
        self.assertIn('.@regions = getarraysize(.spot$) / 4;', TRAIL)
        self.assertIn('for (.@i = 0; .@i < .@regions; .@i++)', TRAIL)
        self.assertRegex(' '.join(TRAIL.split()), re.escape(
            '.@found = 0; for (.@j = 0; .@j < 4; .@j++) if ((cz_tre_bits >> (.@i * 4 + .@j)) & 1) .@found++; '
            'if (.@found) { .@missing[.@lit] = 4 - .@found; '
            '.@lit$[.@lit] = .@name$ + " " + .@found + "/4"; .@lit++; .@total += .@found; '
            'if (cz_tre_last == .@i + 1) .@recent$ = .@name$; } else { .@dark$[.@dark] = .@name$ + " 0/4"; .@dark++; }'))
        for token in ('.@recent$ = "暂无";', '本角色已点亮 ', '最近成功：', '只记足迹上线后', '还没点亮任何地区',
                      '所有地区都已点亮', 'select("关闭:已点亮地区:剩余地区:还差几处")',
                      '.@count = .@kind == 2 ? .@lit : (.@kind == 3 ? .@dark : .@gaps);',
                      'mes .@kind == 2 ? .@lit$[.@i] : (.@kind == 3 ? .@dark$[.@i] : .@gap$[.@i]);'):
            self.assertIn(token, TRAIL)
        self.assertNotRegex(TRAIL, r'\d+,\d+|(?:mes|select)[^;]*(?:cz_tre_|\.@field|\.spot\$)')

    def test_four_per_region_first_last_revisit_and_no_backfill(self):
        fields = [site.split(',')[0] for site in SITES]
        self.assertEqual(fields, [name for name in dict.fromkeys(fields) for _ in range(4)])
        # Independent synthetic history: a real trigger may be several tiles from the player.
        def record(history, target):
            if target not in SITES:
                return history
            slot = SITES.index(target)
            return history[0] | 1 << slot, slot // 4 + 1

        empty = (0, 0)
        self.assertEqual(record(empty, fields[0] + ',0,0'), empty)
        first = record(empty, SITES[0])
        self.assertEqual(first, (1, 1))
        both = record(first, SITES[-1])
        self.assertEqual(both, ((1 << 55) | 1, 14))
        self.assertEqual(record(both, SITES[0]), (both[0], 1))
        self.assertEqual(record(both, 'other,' + SITES[0].split(',', 1)[1]), both)
        history = empty
        for i, site in enumerate(SITES):
            history = record(history, site)
            self.assertEqual(record(history, site), history)
            counts = [((history[0] >> start) & 15).bit_count() for start in range(0, 56, 4)]
            self.assertEqual((sum(counts), counts.count(0), counts[i // 4]), (i + 1, 13 - i // 4, i % 4 + 1))
        self.assertEqual(history, ((1 << 56) - 1, 14))

    def test_short_pages_and_return_to_summary(self):
        self.assertIn('.@start = 0;\nL_Page:', TRAIL)
        self.assertIn('for (.@i = .@start; .@i < .@start + 4 && .@i < .@count; .@i++)', TRAIL)
        self.assertIn('select("返回总览" + (.@start > 0 ? ":上一页" : "") + (.@start + 4 < .@count ? ":下一页" : ""))', TRAIL)
        self.assertIn('if (.@turn == 1) goto L_Summary;', TRAIL)
        self.assertIn('if (.@turn == 2 && .@start > 0) .@start -= 4;', TRAIL)
        self.assertIn('else if (.@turn == (.@start > 0 ? 3 : 2) && .@start + 4 < .@count) .@start += 4;', TRAIL)
        self.assertTrue(TRAIL.rstrip().endswith('goto L_Page;'))
        for count in range(15):
            pages = [list(range(start, min(start + 4, count))) for start in range(0, count, 4)]
            self.assertEqual(len(pages), (count + 3) // 4)
            self.assertEqual([row for page in pages for row in page], list(range(count)))

    def test_public_life_guide_extraction_contract(self):
        # Match the guide's boundaries and expressions without importing its client/build inputs.
        adventure = re.sub(r'//[^\n]*', '', SOURCE)
        _, treasure = adventure.split('::cz_treasure')
        dig = treasure.split('OnDig:')[1].split('function\t')[0]
        self.assertEqual(re.search(r'"cz_tre", (\d+)\)', treasure)[1], '5')
        self.assertEqual(re.search(r'Zeny -= (\d+)', treasure)[1], '5000')
        self.assertEqual(re.search(r'rand\(100\) < (\d+)', dig)[1], '25')
        self.assertEqual(re.search(r'(?:\.@d|distance\([^)]*\)) > (\d+)', dig)[1], '3')
        self.assertEqual(re.search(r'\.@z = rand\((\d+), (\d+)\)', dig).groups(), ('5000', '30000'))
        self.assertEqual(re.search(r'\.@p (<=?) (\d+)\)? \? rand\((\d+), (\d+)\) : 1', dig).groups(), ('<=', '3', '5', '15'))
        self.assertEqual((array(dig, 'item'), array(dig, 'w')), (array(BEFORE, 'item'), array(PAYOUT, 'w')))
        spots = re.search(r'setarray \.spot\$\[0\],([^;]+);', treasure)[1]
        maps = dict(re.findall(r'\.@m\$ == "(\w+)"\) return "([^"]+)"', adventure))
        fields = {m: maps[m] for m in dict.fromkeys(re.findall(r'"(\w+),', spots))}
        self.assertEqual(list(fields), [s.split(',')[0] for s in SITES[::4]])
        self.assertEqual(len(set(fields.values())), 14)


if __name__ == '__main__':
    unittest.main()
