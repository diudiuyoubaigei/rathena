#!/usr/bin/env python3
"""Offline pet expedition source contracts and synthetic previews; no live characters."""
from pathlib import Path
import re
import unittest


ROOT = Path(__file__).resolve().parents[2]
SOURCE = (ROOT / 'npc/custom/cz/cz_adventure.txt').read_text(encoding='utf-8')
PET = re.sub(r'//.*', '', SOURCE.split('function\tscript\tF_CzPetStatus\t', 1)[1].split('::cz_petexp\t', 1)[0])
NPC = re.sub(r'//.*', '', SOURCE.split('::cz_petexp\t', 1)[1].split('\n}', 1)[0])
STATUS, HELPERS = PET.split('function\tscript\tF_CzPetRolls')
CLAIM, PLAN = NPC.split('.@pet = getpetinfo(PETINFO_ID);')
PICK, REST = PLAN.split('.@action = select("返回重选:确认派遣:暂不派遣");')
DEPART, CHECK = REST.split('S_Check:')
CHECK, SHOW = CHECK.split('S_Show:')
HOURS = [int(h) for h in re.findall(r'\.@h = (\d+);', NPC)]


def rolls(text, hours, intimacy):
    """Read only the numeric operands of the NPC's integer/ternary formula."""
    expr = text.replace('cz_petexp_intimacy', '.@bond').replace('cz_petexp_hours', '.@h')
    match = re.search(r'\.@bonus = \.@bond >= (\d+) \? (\d+) : \(\.@bond >= (\d+) \? (\d+) : (\d+)\);\s*'
                      r'(?:return |\.@rolls = )\.@h / (\d+) \+ \(\.@h == (\d+) \? \.@bonus / (\d+) : \.@bonus\);', expr)
    high, top, low, extra, base, divisor, short, split = map(int, match.groups())
    bonus = top if intimacy >= high else extra if intimacy >= low else base
    return hours // divisor + (bonus // split if hours == short else bonus)


class PetJourney(unittest.TestCase):
    def test_menu_and_times(self):
        (PET + NPC).encode('gbk')
        self.assertEqual(HOURS, [2, 4, 8, 12])
        self.assertEqual(re.findall(r'case (\d+): \.@h = (\d+); break;', PICK),
                         [(str(i), str(h)) for i, h in enumerate(HOURS, 1)])
        for token in ('.@pet <= 0', '.@bond < 250', '.@now = gettimetick(2);', '.@i = 1; .@i <= 4;',
                      '.@hours[.@i] = .@h;', '.@draws[.@i] = callfunc("F_CzPetRolls", .@h, .@bond);',
                      'callsub S_Show, .@h, .@draws[.@i], .@now;', '.@menu$ += .@h + " 小时:";',
                      '.@pick < 1 || .@pick > 4', '.@h = .@hours[.@pick];', '.@rolls = .@draws[.@pick];',
                      'callsub S_Show, .@h, .@rolls, gettimetick(2);'):
            self.assertIn(token, PICK)
        self.assertIn('gettimestr("%m-%d %H:%M", 16, .@now + .@h * 3600)', SHOW)
        self.assertIn('callfunc("F_CzPetLoot", .@h, getarg(1))', SHOW)
        self.assertIn('getarg(1) + " 抽，背包预留 " + getarg(1) + " 格，"', HELPERS)
        self.assertIn('(getarg(0) * 1000) + "～" + (getarg(0) * 3000)', HELPERS)
        for part in (DEPART, SHOW):
            self.assertIn('.@now <= 0 || .@now > 2147483647 - .@h * 3600', part)

    def test_preview_matches_locked_draws(self):
        for bond in range(1001):  # include older saves with no recorded intimacy
            expected = [1, 2, 4, 6] if bond < 750 else ([1, 3, 5, 7] if bond < 900 else [2, 4, 6, 8])
            for text in (HELPERS, CLAIM):
                self.assertEqual([rolls(text, h, bond) for h in HOURS], expected, bond)
        self.assertIn('.@h != 2 && .@h != 4 && .@h != 8 && .@h != 12) return 0;', HELPERS)

    def test_both_dialogue_boundaries_recheck(self):
        guard = '.@bond = callsub(S_Check, .@pet, .@h, .@rolls);'
        for part in (PICK, DEPART):
            self.assertIn(guard + '\n\tif (!.@bond) goto L_Changed;', part)
        self.assertIn('cz_petexp_end || getpetinfo(PETINFO_ID) != .@pet || getpetinfo(PETINFO_INTIMATE) < 250', CHECK)
        self.assertIn('.@bond = getpetinfo(PETINFO_INTIMATE);', CHECK)
        self.assertIn('callfunc("F_CzPetRolls", getarg(1), .@bond) != getarg(2)) return 0;', CHECK)
        self.assertIn('return .@bond;', CHECK)
        self.assertRegex(DEPART, r'if \(\.@action == 1\) \{\s*clear;\s*goto L_Plan;')
        self.assertRegex(DEPART, r'L_Changed:[^}]*next;\s*goto L_Plan;')
        order = ['if (.@action != 2) close;', guard, '.@now = gettimetick(2);', '2147483647 - .@h * 3600',
                 'cz_petexp_name$ = getpetinfo(PETINFO_NAME);', 'cz_petexp_intimacy = .@bond;',
                 'cz_petexp_hours = .@h;', 'cz_petexp_end = .@now + .@h * 3600;', 'mes callfunc("F_CzPetStatus");']
        self.assertEqual(sorted(order, key=DEPART.index), order)
        self.assertNotRegex(DEPART.split('L_Changed:')[0] + CHECK, r'\b(?:select|prompt|next|sleep2?|progressbar)\b')
        self.assertEqual(re.findall(r'cz_petexp_(\w+\$?) = ', PET + NPC), ['end', 'name$', 'intimacy', 'hours', 'end'])
        self.assertNotRegex(PET + PLAN, r'\b(?:rand|getitem|delitem|F_CzGive|F_CzPick|F_CzDailyUse|attachrid|query_sql)\b|Zeny\s*[-+]?=')

    def test_status_and_claim_only_use_saved_trip(self):
        self.assertNotIn('getpetinfo', PET + CLAIM)
        self.assertIn('callfunc("F_CzPetRolls", cz_petexp_hours, cz_petexp_intimacy)', STATUS)
        self.assertIn('callfunc("F_CzPetLoot", cz_petexp_hours, .@rolls)', STATUS)
        self.assertIn('if (!cz_petexp_end)', STATUS)
        self.assertIn('if (!.@rolls)', STATUS)
        self.assertIn('F_CzDuration', STATUS)
        self.assertIn('已归队', STATUS)
        self.assertIn('callfunc("F_CzPetStatus")', SOURCE.split('OnPetStatus:', 1)[1].split('end;', 1)[0])
        self.assertIn('mes callfunc("F_CzPetStatus");', CLAIM)
        self.assertIn('gettimetick(2) < .@end || !callfunc("F_CzPetRolls", .@h, .@bond)', CLAIM)
        confirm = 'if (select("暂不领取:确认领取战利品") != 2)'
        order = [confirm, '!cz_petexp_end || gettimetick(2) < cz_petexp_end', 'cz_petexp_end != .@end',
                 'cz_petexp_hours != .@h || cz_petexp_intimacy != .@bond', '.@rolls = cz_petexp_hours / 2',
                 'if (!callfunc("F_CzLootFits", .@item, .@rolls, 8, cz_petexp_hours * 3000))',
                 '战利品仍在。', 'cz_petexp_end = 0;', 'for (.@i = 0; .@i < .@rolls; .@i++)',
                 'callfunc("F_CzPick", .@w)', '(.@p < 4) ? rand(3, 8) : 1', 'callfunc "F_CzGive", .@item[.@p], .@n;',
                 'countitem(.@item[.@p]) != .@before + .@n', 'cz_petexp_hours * rand(1000, 3000)',
                 'Zeny += .@z;', 'if (.@miss || Zeny != .@cash + .@z)', '已领取 ']
        self.assertEqual(sorted(order, key=CLAIM.index), order)
        self.assertRegex(CLAIM, r'战利品仍在。";\s*close;\s*\}\s*cz_petexp_end = 0;')
        for token in ('cz_petexp_end = 0;', 'F_CzPick', 'F_CzGive', 'Zeny +=', 'F_CzLootFits'):
            self.assertEqual(CLAIM.count(token), 1)
        self.assertEqual(CLAIM.count('rand('), 2)
        self.assertNotRegex(CLAIM.split(confirm)[1], r'\b(?:select|prompt|next|sleep2?|progressbar|goto)\b')


if __name__ == '__main__':
    unittest.main()
