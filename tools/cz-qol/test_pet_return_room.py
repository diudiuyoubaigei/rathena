#!/usr/bin/env python3
"""Offline checks for the captain's pre-claim snapshot; no VM or player data."""
import re
import unittest

if __package__:
    from .test_pet_journey import CLAIM, HELPERS, NPC, ROOT, SOURCE, rolls
else:
    from test_pet_journey import CLAIM, HELPERS, NPC, ROOT, SOURCE, rolls


BEFORE, REST = CLAIM.split('if (gettimetick(2) < .@end || !callfunc("F_CzPetRolls", .@h, .@bond))')
ROOM = BEFORE.split('.@bond = cz_petexp_intimacy;')[1].strip()
FITS = SOURCE.split('function\tscript\tF_CzLootFits\t')[1].split('\n}')[0]


class PetReturnRoom(unittest.TestCase):
    def test_valid_trip_before_wait_or_confirm_only(self):
        self.assertEqual(NPC.encode('gbk').decode('gbk'), NPC)
        self.assertIn('if (cz_petexp_end) {', BEFORE)
        self.assertIn('mes callfunc("F_CzPetStatus");', BEFORE)
        self.assertIn('.@h = cz_petexp_hours;', BEFORE)
        self.assertTrue(' '.join(ROOM.split()).startswith(
            '.@slots = callfunc("F_CzPetRolls", .@h, .@bond); if (.@slots) { getinventorylist;'))
        self.assertTrue(ROOM.endswith('}'))
        self.assertEqual(NPC.count('[领取准备]'), 1)
        self.assertRegex(REST, r'^\s*close;\s*mes [^;]+;\s*if \(select\("暂不领取:确认领取战利品"\) != 2\)')
        # Only local calculations and messages; inventorylist is the engine's scratch output.
        body = re.sub(r'"[^"]*"|\.@\w+|\d+|[^\w@#$]', ' ', ROOM)
        self.assertEqual(set(body.split()), set('callfunc if getinventorylist MAX_INVENTORY @inventorylist_count '
                                                'MAX_ZENY Zeny max MaxWeight Weight mes'.split()))
        self.assertNotRegex(ROOM, r'(?:Zeny|Weight|@inventorylist_count)\s*[-+*/%]?=|\+\+|--')
        self.assertEqual(ROOM.count('callfunc('), 1)

    def test_slot_capacity_is_verified_at_login_and_rows_not_quantity(self):
        pc = (ROOT / 'src/map/pc.cpp').read_text(encoding='utf-8')
        self.assertIn('st->inventory_slots != MAX_INVENTORY', pc.split('bool pc_authok(')[1].split('\n}')[0])
        engine = (ROOT / 'src/map/script.cpp').read_text(encoding='utf-8')
        inventory = engine.split('BUILDIN_FUNC(getinventorylist)')[1].split('\n}')[0]
        self.assertIn('items_inventory[i].nameid > 0 && sd->inventory.u.items_inventory[i].amount > 0', inventory)
        self.assertIn('j++;', inventory)
        self.assertIn('pc_setreg(sd,add_str("@inventorylist_count"),j);', inventory)
        self.assertIn('.@free = MAX_INVENTORY - @inventorylist_count;', ROOM)
        self.assertIn('!checkweight(1201, .@rolls)', FITS)
        self.assertIn('背包须留 " + .@slots + " 格，当前空 " + .@free + " 格，还差 " + max(0, .@slots - .@free)', ROOM)
        for hours, bond, free, gap in [(2, 750, 0, 1), (2, 900, 2, 0), (4, 749, 3, 0), (12, 900, 7, 1)]:
            self.assertEqual(max(0, rolls(HELPERS, hours, bond) - free), gap)

    def test_wallet_ceiling_and_weight_are_not_a_claim_verdict(self):
        self.assertIn('Zeny > MAX_ZENY - getarg(3)', FITS)
        self.assertIn('"F_CzLootFits", .@item, .@rolls, 8, cz_petexp_hours * 3000', REST)
        self.assertIn('.@reserve = .@h * 3000;', ROOM)
        self.assertIn('.@room = MAX_ZENY - Zeny;', ROOM)
        self.assertIn('钱包须留 " + .@reserve + " 金币，还能收 " + .@room + "，还差 " + max(0, .@reserve - .@room)', ROOM)
        self.assertIn('.@weight = max(0, MaxWeight - Weight);', ROOM)
        self.assertIn('(.@weight / 10) + "." + (.@weight % 10)', ROOM)
        self.assertIn('按上限检查，实际占用可能更少', ROOM)
        self.assertIn('占用可能变化，空格、负重、堆叠和金币以领取时复核为准', ROOM)
        self.assertNotRegex(ROOM, '可以领取|可领|已满足|已通过')
        for room, gap in [(0, 36000), (35999, 1), (36000, 0), (36001, 0)]:
            self.assertEqual(max(0, 12 * 3000 - room), gap)


if __name__ == '__main__':
    unittest.main()
