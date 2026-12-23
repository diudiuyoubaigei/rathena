#!/usr/bin/env python3
"""Read-only treasure gap contracts and synthetic character bitmaps, offline."""
import re
import unittest

if __package__:
    from .test_treasure_journey import SOURCE, TRAIL
else:
    from test_treasure_journey import SOURCE, TRAIL


BUILD, VIEW = ' '.join(TRAIL.split()).split('L_Summary:')
SUMMARY, PAGE = VIEW.split('L_Page:')


def snapshot(bits):
    lit = []
    for region in range(14):
        found = sum((bits >> (region * 4 + j)) & 1 for j in range(4))
        if found:
            lit.append((region, 4 - found))
    gaps = [(region, need) for need in range(1, 4) for region, missing in lit if missing == need]
    pages = [gaps[i:i + 4] for i in range(0, len(gaps), 4)]
    return len(lit), 14 - len(lit), len(lit) - len(gaps), pages


class TreasureGaps(unittest.TestCase):
    def test_only_existing_character_counts_in_original_order(self):
        self.assertEqual(SOURCE.encode('gbk').decode('gbk'), SOURCE)
        self.assertEqual(re.findall(r'\bcz_\w+\$?', TRAIL), ['cz_tre_bits', 'cz_tre_last'])
        self.assertIn('if ((cz_tre_bits >> (.@i * 4 + .@j)) & 1) .@found++; '
                      'if (.@found) { .@missing[.@lit] = 4 - .@found; '
                      '.@lit$[.@lit] = .@name$ + " " + .@found + "/4"; .@lit++;', BUILD)
        self.assertTrue(BUILD.rstrip().endswith(
            'for (.@need = 1; .@need <= 3; .@need++) { for (.@i = 0; .@i < .@lit; .@i++) { '
            'if (.@missing[.@i] == .@need) { .@gap$[.@gaps] = .@lit$[.@i] + "，还差 " + .@need + " 处"; '
            '.@gaps++; } } } .@complete = .@lit - .@gaps;'))

    def test_summary_and_shared_pager_no_region_picker(self):
        self.assertEqual(TRAIL.count('select('), 2)
        self.assertIn('其中已集齐 " + .@complete + " 地。', SUMMARY)
        self.assertIn('剩余地区（0/4）：" + .@dark + " 地。', SUMMARY)
        self.assertIn('.@kind = select("关闭:已点亮地区:剩余地区:还差几处"); '
                      'if (.@kind < 2 || .@kind > 4) close; '
                      '.@count = .@kind == 2 ? .@lit : (.@kind == 3 ? .@dark : .@gaps); .@start = 0;', SUMMARY)
        self.assertIn('(.@kind == 3 ? "剩余地区" : "还差几处")', PAGE)
        self.assertIn('for (.@i = .@start; .@i < .@start + 4 && .@i < .@count; .@i++) '
                      'mes .@kind == 2 ? .@lit$[.@i] : (.@kind == 3 ? .@dark$[.@i] : .@gap$[.@i]);', PAGE)
        self.assertIn('select("返回总览" + (.@start > 0 ? ":上一页" : "") + (.@start + 4 < .@count ? ":下一页" : "")); '
                      'if (.@turn == 1) goto L_Summary;', PAGE)

    def test_empty_mixed_and_all_complete_are_distinct(self):
        self.assertIn('if (!.@count) { if (.@kind == 3) mes "所有地区都已点亮。"; '
                      'else if (!.@lit) mes "还没点亮任何地区。"; '
                      'else if (.@complete == .@regions) mes "所有地区都已集齐（4/4）。"; '
                      'else mes "已点亮的地区都已集齐，剩余地区均为 0/4。";', PAGE)
        self.assertEqual(snapshot(0), (0, 14, 0, []))
        self.assertEqual(snapshot(15 | (15 << 52)), (2, 12, 2, []))
        self.assertEqual(snapshot((1 << 56) - 1), (14, 0, 14, []))

    def test_every_partial_mask_and_high_bit(self):
        for region in range(14):
            for mask in range(1, 15):
                self.assertEqual(snapshot(mask << (region * 4)),
                                 (1, 13, 0, [[(region, 4 - mask.bit_count())]]))

    def test_stable_ties_across_pages_and_partial_last_page(self):
        masks = (1, 0, 7, 15, 3, 11, 8, 13, 6, 14, 9, 12, 2, 7)
        bits = sum(mask << (i * 4) for i, mask in enumerate(masks))
        self.assertEqual(snapshot(bits), (13, 1, 1, [
            [(2, 1), (5, 1), (7, 1), (9, 1)],
            [(13, 1), (4, 2), (8, 2), (10, 2)],
            [(11, 2), (0, 3), (6, 3), (12, 3)],
        ]))
        pages = snapshot(0x88888888888888)[3]
        self.assertEqual(list(map(len, pages)), [4, 4, 4, 2])
        self.assertEqual([row for page in pages for row in page], [(i, 3) for i in range(14)])


if __name__ == '__main__':
    unittest.main()
