#!/usr/bin/env python3
"""Offline fishing NPC contracts and exhaustive synthetic weighted pools; no server."""
from itertools import accumulate
import json
from pathlib import Path
import re
import unittest


ROOT = Path(__file__).resolve().parents[2]
SOURCE = (ROOT / 'npc/custom/cz/cz_life.txt').read_text(encoding='utf-8')
FISH = re.sub(r'//.*', '', SOURCE.split('script\tcz_fishing\t', 1)[1].split('\n}', 1)[0])
RULES = (ROOT / 'src/common/cz_life_rules.inc').read_text(encoding='utf-8')
DROPS = [list(map(int, row.split(','))) for row in re.findall(
    r'\{([^{}]+)\},', RULES.split('Drop fish[] = {', 1)[1].split('};', 1)[0])]


def array(name):
    raw = re.search(r'setarray \.@' + re.escape(name) + r'\[0\],\s*([^;]+);', FISH)[1]
    return json.loads('[' + raw + ']')


class FishingBait(unittest.TestCase):
    def test_docks_and_loan_menu(self):
        self.assertEqual(SOURCE.encode('gbk').decode('gbk'), SOURCE)
        sites = re.findall(r'^(\w+),(\d+),(\d+),\d+\s+duplicate\(cz_fishing\)\s+猫船员#', SOURCE, re.M)
        self.assertEqual(sites, [('alberta', '236', '108'), ('comodo', '206', '80'), ('amatsu', '190', '82'),
                                 ('ayothaya', '250', '96'), ('hugel', '205', '107')])
        self.assertEqual(array('water$'), [site[0] for site in sites])
        baits, targets = array('bait$'), array('target')
        self.assertEqual(len(baits), len(set(baits)))
        self.assertGreaterEqual(len(baits), 2)
        self.assertEqual(len(targets), len(sites) * len(baits))
        self.assertEqual(targets[::len(baits)], [579, 567, 544, 956, 1023])  # original local catch
        for offset in range(0, len(targets), len(baits)):
            self.assertEqual(len(set(targets[offset:offset+len(baits)])), len(baits))
        self.assertEqual(array('unlock'), [1, 3, 8])
        self.assertEqual(array('bias'), [60, 95, 130])
        self.assertIn('.@offset = .@dock * getarraysize(.@bait$);', FISH)
        self.assertIn('getitemname(.@target[.@offset + .@i])', FISH)
        self.assertIn('.@to = inarray(.@item, .@target[.@offset + .@bait]);', FISH)

    def test_book_pages_and_stable_slots(self):
        # Dock and drop order are now persistent keys, not just display order.
        self.assertEqual(array('item'), [0, 579, 1023, 544, 567, 956, 963, 6775, 6776, 950, 603])
        self.assertEqual(array('pool$'), ['港湾鱼群', '珊瑚浅滩', '樱岸回流', '红树林汊口', '北湾深堤'])
        self.assertEqual(array('bait$'), ['本地拟饵', '浮水拟饵', '沉底拟饵'])
        self.assertEqual(array('target'), [579, 567, 963, 567, 544, 956, 544, 579, 1023,
                                          956, 567, 963, 1023, 544, 956])
        self.assertEqual(re.findall(r'[.@$#]*cz_fish_book\[[^\]]+\]', FISH),
                         ['cz_fish_book[.@i]', 'cz_fish_book[.@page]', 'cz_fish_book[.@dock]'])
        self.assertEqual(FISH.count('.@dock = '), 1)
        self.assertIn('.@dock = inarray(.@water$, strnpcinfo(4));', FISH)
        self.assertIn('if (.@dock < 0) end;', FISH)
        self.assertIn('if (cz_fish_book[.@i] & (1 << .@j)) .@known++;', FISH)
        self.assertIn('.@seen = cz_fish_book[.@page];', FISH)
        self.assertIn('if (.@seen & (1 << .@i))', FISH)
        self.assertIn('mes "已获："', FISH)
        self.assertIn('mes "仍缺："', FISH)
        self.assertEqual(FISH.count('getitemname(.@item[.@i]);'), 2)
        self.assertIn('不补记旧渔获', FISH)
        self.assertIn('不保证钓中', FISH)

    def test_book_manual_target_before_shared_cast(self):
        menu = '.@mode = select("随手钓（原鱼池）:选竿看漂（免费选饵）:不钓了:渔获册");'
        setup = FISH.split(menu)[1].split('close2;')[0]
        steps = ['if (.@mode == 4) {', 'for (.@i = 0; .@i < getarraysize(.@water$); .@i++)',
                 'for (.@j = 1; .@j < getarraysize(.@item); .@j++)',
                 '.@page = select(.@pages$ + "不钓了") - 1;',
                 'if (.@page < 0 || .@page >= getarraysize(.@water$)) close;',
                 'for (.@i = 1; .@i < getarraysize(.@item); .@i++)',
                 'if (.@page != .@dock) close;',
                 'for (.@i = 0; .@i < getarraysize(.@bait$); .@i++)',
                 '.@slot = inarray(.@item, .@target[.@offset + .@i]);',
                 'if (.@slot < 1 || .@slot > 6) close;', '(.@seen & (1 << .@slot))',
                 '.@book = select(.@choices$ + "不钓了");',
                 'if (.@book < 1 || .@book > getarraysize(.@bait$)) close;', '.@mode = 2;',
                 'if (.@mode < 1 || .@mode > 2) close;', 'if (.@left <= 0)', 'if (.@mode == 2)',
                 '.@rod = select(.@menu$ + "不钓了") - 1;', 'if (cz_fish_lv + 1 < .@unlock[.@rod])',
                 'if (.@book) {', '.@bait = .@book - 1;', 'if (select("抛一竿:不钓了") != 1) close;',
                 '} else {', '.@bait = select(.@menu$ + "不钓了") - 1;',
                 'if (.@bait < 0 || .@bait >= getarraysize(.@bait$)) close;',
                 '.@to = inarray(.@item, .@target[.@offset + .@bait]);']
        pos = 0
        for step in steps:
            pos = setup.index(step, pos) + len(step)
        self.assertNotRegex(setup, r'\b(?:countitem|getitem|callfunc|rand|progressbar)\b|cz_fish_exp')
        self.assertEqual(FISH.count('.@offset = '), 1)
        self.assertEqual(FISH.count('rand('), 1)
        self.assertIn('.@bite = rand(3);', FISH)

    def test_weight_conservation_all_levels(self):
        # Same baseline as life_rules.py --check. F_CzPick uses [0, sum) and a
        # cumulative scan: unchanged boundaries preserve even the exact rare rolls.
        ids = array('item')
        self.assertEqual(ids, [d[0] for d in DROPS])
        self.assertEqual([d[6] for d in DROPS], [1] + [3]*6 + [10, 10, 30, 30])
        self.assertIn('.@from = .@to == 1 ? 2 : 1;', FISH)
        self.assertIn('if (.@to < 1 || .@to > 6 ||', FISH)
        self.assertIn('.@bias[.@rod] >= .@w[.@from]', FISH)
        self.assertRegex(FISH, r'if \(\.@answer == \.@bite \+ 1\) \{\s*'
                         r'\.@w\[\.@from\] -= \.@bias\[\.@rod\];\s*\.@w\[\.@to\] \+= \.@bias\[\.@rod\];')
        self.assertEqual(len(re.findall(r'\.@w\[.*?\]\s*[-+]?=', FISH)), 2)
        for level in range(50):
            base = [d[1] + level*d[4]//d[5] for d in DROPS]
            self.assertEqual(base, [250, 300, 200, 100, 80, 50, 40, 20+2*level, 20+2*level, 8+level, 1+level//5])
            for item in array('target'):
                target = ids.index(item)
                self.assertIn(target, range(1, 7))
                donor = 2 if target == 1 else 1
                for bias in array('bias'):
                    weights = base.copy()
                    weights[target] += bias
                    weights[donor] -= bias
                    self.assertGreater(min(weights), 0)
                    self.assertEqual(sum(weights), sum(base))
                    self.assertEqual(weights[0], base[0])
                    self.assertEqual(list(accumulate(weights))[6:], list(accumulate(base))[6:])

    def test_cancel_and_single_settlement(self):
        self.assertNotRegex(FISH, r'\b(?:Zeny|delitem|goto|do|while|sleep2?)\b|F_CzGive')
        self.assertEqual(FISH.count('"F_CzDailyLeft", "cz_fish", 300'), 2)
        for token in ('"F_CzDailyUse"', 'progressbar ', '"F_CzPick"', 'getitem ', '"F_CzDayLife"'):
            self.assertEqual(FISH.count(token), 1, token)
        setup, cast = FISH.split('callfunc "F_CzDailyUse", "cz_fish";')
        for guard in ('.@mode > 2) close;', '.@rod >= getarraysize(.@rod$)) close;',
                      'cz_fish_lv + 1 < .@unlock[.@rod]', '.@bait >= getarraysize(.@bait$)) close;',
                      'checkweight(579, 10)', '!checkweight(.@item[.@i], 1)'):
            self.assertIn(guard, setup)
        self.assertLess(setup.index('close2;'), setup.rindex('F_CzDailyLeft'))
        self.assertRegex(cast, r'^\s*progressbar "0000ff", 4;\s*if \(\.@mode == 2\) \{')
        play, result = cast.split('.@p = callfunc("F_CzPick", .@w);')
        self.assertIn('.@answer > 4) close;', play)
        self.assertIn('轻提:放线:稳拉:随手收竿:放弃本竿', play)
        self.assertNotRegex(result, r'\b(?:select|prompt|next|progressbar|for)\b')
        self.assertIn('if (.@p < 0 || .@p >= getarraysize(.@item))', result)
        empty, hit = result.split('.@before = countitem(.@catch);')
        self.assertIn('cz_fish_exp += 1;', empty)
        self.assertIn('if (checkweight(.@catch, 1)) getitem .@catch, 1;', hit)
        failure, success = hit.split('if (countitem(.@catch) != .@before + 1) {')[1].split('}', 1)
        self.assertIn('end;', failure)
        self.assertIn('.@catch = .@item[.@p];', empty)
        self.assertIn('if (.@catch == 0) {', empty)
        for token in ('cz_fish_book[.@dock] |= 1 << .@p;', 'EF_HIT1', '"获得 ', '"F_CzDayLife"',
                      'cz_fish_exp += (.@p', 'announce '):
            self.assertEqual(FISH.count(token), 1, token)
            self.assertIn(token, success)


if __name__ == '__main__':
    unittest.main()
