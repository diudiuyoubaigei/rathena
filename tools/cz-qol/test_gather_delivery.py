#!/usr/bin/env python3
"""Offline gathering contracts: both pools, menu odds and one paid settlement."""
from pathlib import Path
import re
import unittest


ROOT = Path(__file__).resolve().parents[2]
SOURCE = (ROOT / 'npc/custom/cz/cz_life.txt').read_text(encoding='utf-8')
GATHER = re.sub(r'//.*', '', SOURCE.split('function\tscript\tF_CzGather\t', 1)[1].split('\n}', 1)[0])
RULES = (ROOT / 'src/common/cz_life_rules.inc').read_text(encoding='utf-8')


def array(name, text=GATHER):
    raw = re.search(r'setarray \.@' + name + r'\[0\],\s*([^;]+);', text)[1]
    return list(map(int, raw.split(',')))


class GatherDelivery(unittest.TestCase):
    def test_sites_mastery_and_rotation(self):
        self.assertEqual(GATHER.encode('gbk').decode('gbk'), GATHER)
        for kind, prefix, count in [('herb', 'h', 20), ('ore', 'o', 14)]:
            sites = re.findall(r'duplicate\(cz_' + kind + r'\)\s+[^#\n]+#' + prefix + r'(\d+)', SOURCE)
            self.assertEqual(list(map(int, sites)), list(range(1, count + 1)))
        self.assertIn('.@var$ = .@ore ? "cz_mine" : "cz_herb";', GATHER)
        self.assertIn('.@day % (.@ore ? 14 : 20) + 1', GATHER)
        self.assertIn('.@today = .@day % getarraysize(.@focus);', GATHER)
        self.assertEqual(array('steps'), [0, 10, 50])
        self.assertEqual(array('power'), [0, 35, 70])
        self.assertIn('.@steps[.@rank + 1] - .@skill', GATHER)

    def test_preview_matches_each_weight_shift(self):
        self.assertIn('.@hot = .@here && .@today == .@i;', GATHER)
        self.assertIn('if (!.@rank && !.@hot) continue;', GATHER)
        self.assertIn('.@total += .@w[.@i];', GATHER)
        self.assertIn('.@choice[.@n] = .@to;', GATHER)
        self.assertIn('.@shift[.@n] = .@power[.@rank] + (.@hot ? 55 : 0);', GATHER)
        self.assertIn('((.@w[.@to] + .@shift[.@n]) * 1000 + .@total / 2) / .@total', GATHER)
        self.assertIn('%d.%d%%→%d.%d%%', GATHER)
        self.assertIn('.@from = .@to == 0 ? 1 : 0;', GATHER)
        self.assertRegex(GATHER, r'\.@w\[\.@from\] -= \.@shift\[\.@pick\];\s*'
                         r'\.@w\[\.@to\] \+= \.@shift\[\.@pick\];')
        mine, herb = GATHER.split('if (.@ore) {', 1)[1].split('} else {', 1)
        for name, text, focus in [('mine', mine, [1002, 1003, 998]), ('herb', herb, [507, 508, 511])]:
            ids, base = array('item', text), array('w', text)
            rows = RULES.split('Drop ' + name + '[] = {', 1)[1].split('};', 1)[0]
            self.assertEqual(list(zip(ids, base, strict=True)),
                             [(int(i), int(w)) for i, w in re.findall(r'\{(\d+), (\d+)\}', rows)])
            self.assertEqual(array('focus', text), focus)
            for target in map(ids.index, focus):
                for power in array('power'):
                    for hot in (False, True):
                        if not power and not hot:
                            continue
                        weights = base.copy()
                        shift = power + (55 if hot else 0)
                        weights[1 if target == 0 else 0] -= shift
                        weights[target] += shift
                        self.assertGreater(min(weights), 0)
                        self.assertEqual(sum(weights), sum(base))
                        self.assertEqual(weights[5:], base[5:])
                        shown = ((base[target] + shift) * 1000 + sum(base)//2) // sum(base)
                        error = shown * sum(weights) - weights[target] * 1000
                        self.assertTrue(-sum(weights) <= 2 * error <= sum(weights))

    def test_cancel_and_each_possible_item_before_debit(self):
        self.assertEqual(GATHER.count('"F_CzDailyLeft", .@var$, 150'), 2)
        setup, _ = GATHER.split('callfunc "F_CzDailyUse", .@var$;')
        self.assertLess(setup.index('if (.@to < 0 || .@to >= getarraysize(.@w)) continue;'),
                        setup.index('.@w[.@to]'))
        self.assertLess(setup.index('if (.@pick < 0 || .@pick > .@n) close;'),
                        setup.index('.@choice[.@pick]'))
        preflight = setup.split('close2;')[1]
        self.assertIn('.@day != gettime(DT_DAYOFYEAR) || callfunc("F_CzDailyLeft", .@var$, 150) <= 0', preflight)
        self.assertRegex(preflight, r'for \(\.@i = 0; \.@i < getarraysize\(\.@item\); \.@i\+\+\) \{\s*'
                         r'if \(!checkweight\(\.@item\[\.@i\], 1\)\) \{\s*dispbottom [^;]+未扣次数[^;]+;\s*return;')
        self.assertNotRegex(GATHER, r'checkweight\(1002|checkweight2|getinventorylist|F_CzGive|\b(?:Zeny|delitem|goto|while)\b')

    def test_one_roll_verified_before_credit(self):
        for token in ('"F_CzDailyUse"', 'progressbar ', '"F_CzPick"', 'getitem ', '"F_CzDayLife"'):
            self.assertEqual(GATHER.count(token), 1, token)
        paid = GATHER.split('callfunc "F_CzDailyUse", .@var$;')[1]
        self.assertRegex(paid, r'^\s*progressbar "00ff00", 3;\s*\.@p = callfunc\("F_CzPick", \.@w\);')
        self.assertNotRegex(paid, r'\b(?:select|prompt|next|for|sleep2?)\b|_cnt')
        self.assertRegex(paid, r'if \(\.@p < 0 \|\| \.@p >= getarraysize\(\.@item\)\) \{[^}]*return;\s*\}\s*'
                         r'\.@loot = \.@item\[\.@p\];\s*\.@before = countitem\(\.@loot\);\s*'
                         r'if \(checkweight\(\.@loot, 1\)\) getitem \.@loot, 1;')
        failed, success = paid.split('if (countitem(.@loot) != .@before + 1) {')[1].split('}', 1)
        self.assertRegex(failed, r'dispbottom [^;]*未能放入背包[^;]*次数已用[^;]*;\s*return;')
        for token in ('"获得 ', 'if (.@skill < .@steps[2])', '.@skill++;',
                      'setd .@var$ + "_mastery", .@skill;', '"F_CzDayLife"'):
            self.assertEqual(GATHER.count(token), 1, token)
            self.assertIn(token, success)


if __name__ == '__main__':
    unittest.main()
