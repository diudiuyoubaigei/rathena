#!/usr/bin/env python3
"""Offline contracts for the local fishing-book shortcut; no script VM or server."""
import unittest

if __package__:
    from .test_fishing_bait import FISH, array
else:
    from test_fishing_bait import FISH, array


SETUP, CAST = ' '.join(FISH.split()).split('close2;')
BOOK, PICK = SETUP.split('if (.@mode == 4) {')[1].split('for (;;) {')
PICK, CONFIRM = PICK.split('break; }')


class FishBookTarget(unittest.TestCase):
    def test_local_missing_only_and_empty_page(self):
        self.assertEqual(FISH.encode('gbk').decode('gbk'), FISH)
        self.assertIn('.@seen = cz_fish_book[.@page];', BOOK)
        self.assertIn('if (.@page != .@dock) close; '
                      'for (.@i = 0; .@i < getarraysize(.@bait$); .@i++) { '
                      '.@slot = inarray(.@item, .@target[.@offset + .@i]); '
                      'if (.@slot < 1 || .@slot > 6) close; '
                      'if (.@seen & (1 << .@slot)) continue; '
                      '.@bookCount++; .@bookBait[.@bookCount] = .@i + 1; '
                      '.@choices$ += getitemname(.@item[.@slot]) + "（" + .@bait$[.@i] + "）:"; }', BOOK)
        self.assertRegex(BOOK, r'if \(!\.@bookCount\) \{ mes "[^"]*集齐[^"]*"; close; \} \} $')
        self.assertIn('.@book = select(.@choices$ + "不钓了"); '
                      'if (.@book < 1 || .@book > .@bookCount) close; '
                      '.@book = .@bookBait[.@book]; '
                      'if (.@book < 1 || .@book > getarraysize(.@bait$)) close; .@mode = 2;', PICK)

    def test_sparse_menu_keeps_original_bait_for_every_book(self):
        items, targets, width = array('item'), array('target'), len(array('bait$'))
        for dock in range(len(array('water$'))):
            local = targets[dock * width:(dock + 1) * width]
            for mask in range(1 << (len(items) - 1)):
                seen = mask << 1  # slot zero is never recorded
                missing = {item for slot, item in enumerate(items) if 1 <= slot <= 6 and not seen & (1 << slot)}
                rows = {}
                for i, item in enumerate(local):
                    if not seen & (1 << items.index(item)):
                        rows[len(rows) + 1] = i + 1
                self.assertEqual([local[bait - 1] for bait in rows.values()], [i for i in local if i in missing])
                for cancel in (0, len(rows) + 1, 255):
                    self.assertNotIn(cancel, rows)

    def test_reselect_before_manual_rod_and_single_confirmation(self):
        self.assertTrue(PICK.startswith(' if (.@bookCount) {'))
        self.assertIn('.@menu$ = ""; for (.@i = 0; .@i < getarraysize(.@rod$); .@i++)', PICK)
        self.assertIn('getitemname(.@target[.@offset + .@book - 1]) + "（" + .@bait$[.@book - 1]', PICK)
        self.assertIn('.@rod = select(.@menu$ + "不钓了:重选目标") - 1; '
                      'if (.@rod == getarraysize(.@rod$) + 1) { clear; '
                      'mes "[渔获册] " + .@pool$[.@dock]; continue; } '
                      '} else .@rod = select(.@menu$ + "不钓了") - 1;', PICK)
        self.assertIn('if (.@rod < 0 || .@rod >= getarraysize(.@rod$)) close;', CONFIRM)
        self.assertIn('if (cz_fish_lv + 1 < .@unlock[.@rod])', CONFIRM)
        self.assertIn('.@pool$[.@dock] + " · " + .@rod$[.@rod]; if (.@book) { .@bait = .@book - 1; '
                      'mes "本竿免费借用" + .@bait$[.@bait] + "，目标：" + getitemname(.@target[.@offset + .@bait]) + "。"; '
                      'if (select("抛一竿:不钓了") != 1) close; } else {', CONFIRM)
        self.assertNotRegex(BOOK + PICK + CONFIRM, r'\b(?:Zeny|callfunc|setd|getitem|delitem|rand|progressbar|attachrid|detachrid)\b')
        self.assertEqual(CAST.count('callfunc "F_CzDailyUse", "cz_fish";'), 1)


if __name__ == '__main__':
    unittest.main()
