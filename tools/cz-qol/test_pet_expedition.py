#!/usr/bin/env python3
"""Pet expedition rules that a small edit could break: rewards fixed at departure, no loss or double payout."""
from pathlib import Path
import re
import unittest

ROOT = Path(__file__).resolve().parents[2]
SOURCE = (ROOT / 'npc/custom/cz/cz_adventure.txt').read_text(encoding='utf-8')
CODE = re.sub(r'^\s*//.*', '', SOURCE, flags=re.M)
REWARD = CODE.split('F_CzPetReward\t', 1)[1].split('\n}', 1)[0]
NPC = CODE.split('::cz_petexp\t', 1)[1].split('\n}', 1)[0]
MAIN, PICK = NPC.split('\nL_Pick:')
PICK, SUBS = PICK.split('\nS_Clear:')
EGG = (ROOT / 'src/map/cz_pet.inc').read_text(encoding='utf-8')


def array(text, name):
    return [int(v) for v in re.search(r'setarray \.@' + name + r'\[0\], ([^;]+);', text)[1].split(',')]


def rolls(hours, bond):
    bonus = 2 if bond >= 900 else 1 if bond >= 750 else 0
    return hours // 2 + (bonus // 2 if hours == 2 else bonus)


class PetExpedition(unittest.TestCase):
    def in_order(self, text, steps):
        at = -1
        for step in steps:
            found = text.find(step, at + 1)
            self.assertGreater(found, at, step)
            at = found

    def test_draw_table(self):
        self.assertIn('.@bond >= 900 ? 2 : (.@bond >= 750 ? 1 : 0)', CODE)
        self.assertIn('.@h / 2 + (.@h == 2 ? .@bonus / 2 : .@bonus)', CODE)
        hours = array(PICK, 'hours')
        self.assertEqual([[rolls(h, b) for h in hours] for b in (250, 749, 750, 899, 900)],
                         [[1, 2, 4, 6], [1, 2, 4, 6], [1, 3, 5, 7], [1, 3, 5, 7], [2, 4, 6, 8]])

    def test_stored_reward_can_be_read_back(self):
        self.assertIn('cz_petexp_rw[.@k] = .@item[.@i] * 1000 + .@qty[.@i];', REWARD)
        self.assertEqual(len(array(REWARD, 'item')), len(array(REWARD, 'w')))
        most = int(re.search(r'rand\(3, (\d+)\)', REWARD)[1]) * rolls(12, 1000)
        self.assertLess(most, 1000)
        # The coins mark the record as drawn, so they can never be zero.
        self.assertIn('if (!cz_petexp_end || cz_petexp_rw[0]) return;', REWARD)
        self.assertIn('max(1, cz_petexp_hours) * rand(1000, 3000)', REWARD)

    def test_nothing_is_drawn_or_given_twice(self):
        self.assertNotIn('rand(', NPC)
        self.assertNotIn('F_CzPick', NPC)
        claim = MAIN.split('现在就召回')[1].split('close;\n\t}\n', 1)[1]
        # Pet first, then room for everything, then forget the trip, then hand over in the same breath.
        self.in_order(claim, ['select("领取:离开")', 'if (!callsub(S_Back)) close;', 'checkweight2(.@id, .@n)', 'close;',
                              'callsub S_Clear;', 'getitem .@id[.@i], .@n[.@i];', 'Zeny += .@z;'])
        self.assertNotRegex(claim.split('callsub S_Clear;')[1], r'\b(select|next|sleep2?|input)\b')
        self.in_order(SUBS, ['cz_petexp_end = 0;', 'deletearray cz_petexp_rw[0];'])

    def test_recall_needs_the_pet_back_first(self):
        recall = MAIN.split('现在就召回')[1].split('close;\n\t}\n', 1)[0]
        self.in_order(recall, ['if (!callsub(S_Back)) close;', 'callsub S_Clear;'])

    def test_departure_only_after_the_pet_is_handed_over(self):
        self.in_order(PICK, ['.@int < 250', 'cz_pet_take(.@pet[.@k])', 'cz_petexp_egg[1] != .@pet[.@k]', 'close;',
                             'cz_petexp_end = gettimetick(2)', 'deletearray cz_petexp_rw[0];', 'callfunc "F_CzPetReward";'])
        self.assertNotRegex(PICK.split('cz_petexp_name$ = ')[1].split('F_CzPetReward')[0], r'\b(select|next|sleep2?)\b')

    def test_custody_moves_the_egg_without_deleting_the_pet(self):
        self.assertNotIn('intif_delete_petdata', EGG)
        back = EGG.split('int32 pet_back(', 1)[1]
        self.in_order(back, ['pc_additem(', 'return 0;', 'pc_setregistry(&sd,kept_var(i),0)'])
        # Script and source agree on the slot that holds the pet id.
        self.assertRegex(EGG, r'enum Kept : uint32 \{ kept_item, kept_pet, kept_card, kept_bound, kept_walked, kept_fields \}')


if __name__ == '__main__':
    unittest.main()
