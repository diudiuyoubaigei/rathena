#!/usr/bin/env python3
"""Offline receipt-order contracts for @dig settlement; no server or client state."""
from pathlib import Path
import re
import unittest


ROOT = Path(__file__).resolve().parents[2]
SOURCE = (ROOT / 'npc/custom/cz/cz_adventure.txt').read_text(encoding='utf-8')
TREASURE = SOURCE.split('function\tscript\tF_CzTreClue\t', 1)[1].split('function\tscript\tF_CzMapName\t', 1)[0]
DIG_RAW = SOURCE.split('\nOnDig:\n', 1)[1].split('\n}\n', 1)[0]
DIG = re.sub(r'//.*', '', DIG_RAW)
BEFORE_BAR, AFTER_BAR = DIG.split('progressbar "ffff00", 3;')
RECHECK, AFTER_CONSUME = AFTER_BAR.split('cz_tre_map$ = "";')
PAYOUT, FULL = AFTER_CONSUME.split('L_NoRoom:')
AWARDS, FOUND = PAYOUT.split('L_Found:')
MIMIC = AWARDS.split('if (rand(100) < 25) {', 1)[1].split('\tsetarray .@w', 1)[0]
GOLD = AWARDS.split('if (.@item[.@p] == 0) {', 1)[1].split('} else {', 1)[0]
ITEM = AWARDS.split('} else {', 1)[1]
LOOT_FITS = 'callfunc("F_CzLootFits", .@item, 1, 15, 30000)'
MIMIC_TEXT = '挖出来的箱子突然动了起来……是宝箱怪！'
GOLD_TEXT = '挖到了一袋钱：'
ITEM_TEXT = '获得 '
ANNOUNCE_TEXT = '挖宝挖到了'


class DigReceiptOrder(unittest.TestCase):
    def test_gbk_roundtrip_and_original_odds_and_preflight_are_preserved(self):
        self.assertEqual(SOURCE.encode('gbk').decode('gbk'), SOURCE)
        self.assertEqual(DIG.encode('gbk').decode('gbk'), DIG)
        self.assertEqual(DIG.count('cz_tre_map$ = "";'), 1)
        self.assertEqual(TREASURE.count('cz_tre_map$ = "";'), 2)
        self.assertEqual(DIG.count('rand('), 3)
        for token in (
            'progressbar "ffff00", 3;',
            'setarray .@item[0], 0, 501, 502, 503, 644, 730, 603, 617;',
            'rand(100) < 25',
            'monster .@map$, .@x, .@y, "--ja--", 1191, 1;',
            'rand(5000, 30000)',
            'setarray .@w[0], 300, 150, 150, 100, 120, 60, 40, 5;',
            '.@qty = (.@p <= 3 ? rand(5, 15) : 1);',
            'callfunc("F_CzPick", .@w)',
        ):
            self.assertEqual(DIG.count(token), 1, token)
        self.assertEqual(DIG.count(LOOT_FITS), 2)
        self.assertTrue(BEFORE_BAR.rstrip().endswith('if (!' + LOOT_FITS + ') goto L_NoRoom;'))
        self.assertTrue(RECHECK.rstrip().endswith('if (!' + LOOT_FITS + ') goto L_NoRoom;'))
        for token in (
            'getmapxy(.@here$, .@px, .@py, BL_PC) != 0', 'isdead()', 'cz_tre_map$ == ""',
            'cz_tre_map$ != .@map$', 'cz_tre_x != .@tx', 'cz_tre_y != .@ty',
            '.@here$ != .@map$', '.@px != .@x', '.@py != .@y',
            'distance(.@px, .@py, cz_tre_x, cz_tre_y) > 3',
        ):
            self.assertIn(token, RECHECK)

    def test_no_success_receipt_or_delivery_before_consumption_and_checks(self):
        markers = (MIMIC_TEXT, GOLD_TEXT, ITEM_TEXT, ANNOUNCE_TEXT)
        for part in (BEFORE_BAR, RECHECK, FULL):
            for marker in markers:
                self.assertNotIn(marker, part)
            self.assertNotIn('announce ', part)
        for token in ('getitem ', 'Zeny +=', 'monster ', 'F_CzPick'):
            self.assertNotIn(token, BEFORE_BAR + RECHECK + FULL)
        self.assertNotIn('F_CzGive', DIG)
        self.assertEqual(len(re.findall(r'\bgetitem\b', DIG)), 1)
        self.assertEqual(DIG.count('announce '), 1)

    def test_mimic_message_only_after_spawn_verified_and_failure_is_honest(self):
        oldmob = MIMIC.index('.@oldmob = $@mobid[0];')
        spawn = MIMIC.index('monster .@map$, .@x, .@y, "--ja--", 1191, 1;')
        guard = MIMIC.index('if ($@mobid[0] == .@oldmob || !unitexists($@mobid[0])) {')
        failure = MIMIC.index('dispbottom "[寻宝] 宝箱怪未能生成，本次未记录足迹。藏宝图已消耗，请联系管理员核对。";')
        failed_end = MIMIC.index('end;', failure)
        receipt = MIMIC.index('dispbottom "' + MIMIC_TEXT + '";')
        goto = MIMIC.index('goto L_Found;')
        self.assertLess(oldmob, spawn)
        self.assertLess(spawn, guard)
        self.assertLess(guard, failure)
        self.assertLess(failure, failed_end)
        self.assertLess(failed_end, receipt)
        self.assertLess(receipt, goto)
        self.assertNotIn(MIMIC_TEXT, MIMIC[:guard])
        self.assertNotIn('藏宝图已保留', MIMIC)
        self.assertNotIn('end;', MIMIC[receipt:goto])
        self.assertRegex(MIMIC, r'\.@oldmob = \$@mobid\[0\];\s*monster [^;]+1191, 1;\s*'
                                r'if \(\$@mobid\[0\] == \.@oldmob \|\| !unitexists\(\$@mobid\[0\]\)\) \{\s*'
                                r'dispbottom "[^"]+";\s*end;\s*\}\s*'
                                r'dispbottom "' + re.escape(MIMIC_TEXT) + r'";\s*goto L_Found;')
        self.assertEqual(PAYOUT.count(MIMIC_TEXT), 1)
        self.assertEqual(TREASURE.count('goto L_Found;'), 1)

    def test_gold_receipt_after_balance_is_verified(self):
        deposit = GOLD.index('Zeny += .@z;')
        guard = GOLD.index('if (Zeny != .@cash + .@z) {')
        failure = GOLD.index('dispbottom "[寻宝] 金币未能核实到账，本次未记录足迹。藏宝图已消耗，请联系管理员核对。";')
        failed_end = GOLD.index('end;', failure)
        receipt = GOLD.index('dispbottom "' + GOLD_TEXT + '" + .@z + " Zeny！";')
        self.assertLess(deposit, guard)
        self.assertLess(guard, failure)
        self.assertLess(failure, failed_end)
        self.assertLess(failed_end, receipt)
        self.assertNotIn(GOLD_TEXT, GOLD[:guard])
        self.assertNotIn('藏宝图已保留', GOLD)
        self.assertNotIn('end;', GOLD[receipt:])
        self.assertNotIn('goto ', GOLD[receipt:])
        self.assertEqual(GOLD.count('Zeny += .@z;'), 1)
        self.assertEqual(GOLD.count(GOLD_TEXT), 1)

    def test_item_receipt_and_617_announce_only_after_exact_count_verified(self):
        before = ITEM.index('.@before = countitem(.@item[.@p]);')
        qty = ITEM.index('.@qty = (.@p <= 3 ? rand(5, 15) : 1);')
        give = ITEM.index('getitem .@item[.@p], .@qty;')
        guard = ITEM.index('if (countitem(.@item[.@p]) != .@before + .@qty) {')
        failure = ITEM.index('dispbottom "[寻宝] 物品未能核实入包，本次未记录足迹。藏宝图已消耗，请联系管理员核对。";')
        failed_end = ITEM.index('end;', failure)
        receipt = ITEM.index('dispbottom "' + ITEM_TEXT + '" + getitemname(.@item[.@p]) + " x" + .@qty;')
        announce_guard = ITEM.index('if (.@item[.@p] == 617)')
        announce = ITEM.index('announce strcharinfo(0) + " ' + ANNOUNCE_TEXT + '" + getitemname(617) + "！", bc_all, "0x99CCFF";')
        for earlier, later in ((before, qty), (qty, give), (give, guard), (guard, failure),
                               (failure, failed_end), (failed_end, receipt), (receipt, announce_guard),
                               (announce_guard, announce)):
            self.assertLess(earlier, later)
        self.assertNotIn(ITEM_TEXT, ITEM[:guard])
        self.assertNotIn(ANNOUNCE_TEXT, ITEM[:guard])
        self.assertNotIn('announce ', ITEM[:guard])
        self.assertNotIn('藏宝图已保留', ITEM)
        self.assertNotIn('end;', ITEM[announce:])
        self.assertNotIn('goto ', ITEM)
        self.assertEqual(ITEM.count('getitem .@item[.@p], .@qty;'), 1)

    def test_region_and_recent_bits_keep_original_order_after_success_only(self):
        self.assertNotIn('cz_tre_bits', AWARDS)
        self.assertNotIn('cz_tre_last', AWARDS)
        found = ' '.join(FOUND.split())
        self.assertEqual(found,
            '.@slot = inarray(getvariableofnpc(.spot$, "cz_treasure"), .@map$ + "," + .@tx + "," + .@ty); '
            'if (.@slot < 0 || .@slot >= 56) end; cz_tre_bits |= 1 << .@slot; '
            'cz_tre_last = .@slot / 4 + 1; end;')

    def test_failure_hints_match_consumption_state(self):
        self.assertIn('dispbottom "[寻宝] 请复活后再挖。藏宝图已保留。";', BEFORE_BAR)
        self.assertIn('dispbottom "[寻宝] 持图、位置或状态有变，本次未挖宝。";', RECHECK)
        self.assertIn('dispbottom "[寻宝] 请留 1 格背包，检查负重和堆叠，钱包留出 30000 金币。藏宝图已保留。";', FULL)
        self.assertNotIn('藏宝图已保留', PAYOUT)
        for part, message in (
            (MIMIC, '宝箱怪未能生成'),
            (GOLD, '金币未能核实到账'),
            (ITEM, '物品未能核实入包'),
        ):
            self.assertIn(message, part)
            self.assertIn('藏宝图已消耗', part)
            self.assertIn('本次未记录足迹', part)
        self.assertEqual(FULL.count('dispbottom '), 1)
        self.assertEqual(PAYOUT.count('藏宝图已消耗'), 3)


if __name__ == '__main__':
    unittest.main()
