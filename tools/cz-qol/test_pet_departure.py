#!/usr/bin/env python3
"""Offline departure hints: check source contracts against the existing roll preview."""
import unittest

from test_pet_journey import DEPART, HELPERS, HOURS, NPC, PICK, rolls


PREVIEW, SELECTED = PICK.split('.@pick = select(.@menu$ + "暂不派遣");')
HINT = PREVIEW.split('callsub S_Show, .@h, .@draws[.@i], .@now;')[1]


class PetDeparture(unittest.TestCase):
    def test_read_only_before_original_choice_and_checks(self):
        self.assertEqual(NPC.encode('gbk').decode('gbk'), NPC)
        self.assertRegex(PREVIEW, r'if \(\.@pet <= 0\) \{[^}]*close;\s*\}\s*\.@bond = getpetinfo\(PETINFO_INTIMATE\);')
        self.assertRegex(PREVIEW, r'if \(\.@bond < 250\) \{[^}]*\(250 - \.@bond\)[^}]*close;\s*\}')
        self.assertIn('.@draws[.@i] = callfunc("F_CzPetRolls", .@h, .@bond);', PREVIEW)
        self.assertNotRegex(PREVIEW, r'\b(select|prompt|next|goto|rand|Zeny|getitem|delitem|cz_petexp_\w+)\b')
        self.assertIn('.@h = .@hours[.@pick];', SELECTED)
        self.assertIn('.@rolls = .@draws[.@pick];', SELECTED)
        guard = '.@bond = callsub(S_Check, .@pet, .@h, .@rolls);'
        self.assertIn(guard, SELECTED)
        self.assertLess(DEPART.index('if (.@action != 2) close;'), DEPART.index(guard))
        self.assertLess(DEPART.index(guard), DEPART.index('cz_petexp_end ='))

    def test_short_long_and_next_tier(self):
        for index, kind in enumerate(('short', 'long'), 1):
            self.assertIn(f'.@{kind}Add = .@draws[{index}] - callfunc("F_CzPetRolls", .@hours[{index}], 250);', HINT)
        self.assertIn('可派遣。以上已含亲密加抽：短途（2 小时）+" + .@shortAdd', HINT)
        self.assertIn('长途（4/8/12 小时）各 +" + .@longAdd', HINT)
        for condition, tier, benefit in [('if', 750, '长途各多 1 抽'), ('else if', 900, '四档各再多 1 抽')]:
            self.assertIn(f'{condition} (.@bond < {tier}) mes "距 {tier} 还差 " + ({tier} - .@bond) + '
                          f'" 点亲密度，届时{benefit}。";', ' '.join(HINT.split()))
        self.assertRegex(HINT, r'else\s*mes "已达最高加抽档（亲密度 900 起）。";')
        for bond in (250, 749, 750, 899, 900, 1000):
            bonus = [rolls(HELPERS, h, bond) - rolls(HELPERS, h, 250) for h in HOURS]
            expected = [0] * 4 if bond < 750 else [0, 1, 1, 1] if bond < 900 else [1, 2, 2, 2]
            self.assertEqual(bonus, expected, bond)


if __name__ == '__main__':
    unittest.main()
