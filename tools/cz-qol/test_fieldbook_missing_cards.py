#!/usr/bin/env python3
"""Offline fieldbook missing-card contracts and synthetic drop buffers; no script VM."""
from pathlib import Path
import re
import unittest


SOURCE = (Path(__file__).resolve().parents[2] / 'npc/custom/cz/cz_fieldbook.txt').read_text(encoding='utf-8')
BOOK, DROPS = re.sub(r'//.*', '', SOURCE).split('function\tscript\tF_CzFieldBook\t{')[1].split('L_Drops:')


def missing(recent, replies, album):
    """Newest-first valid encounters; a failed lookup can leave the entire old buffer intact."""
    result = []
    for mob in dict.fromkeys(recent[:12]):
        success, count, buffer = replies[mob]
        if not success or count <= 0:
            continue
        cards = dict.fromkeys(item for item, rate, kind, subtype in buffer[:count]
                              if 0 < item <= 2**31 - 1 and rate > 0 and kind == 'IT_CARD'
                              and subtype == 'CARD_NORMAL' and item not in album)
        if cards:
            result.append((mob, list(cards)))
    return result


class FieldbookMissingCards(unittest.TestCase):
    def ordered(self, text, *tokens):
        pos = 0
        for token in tokens:
            pos = text.index(token, pos) + len(token)

    def test_recent_species_only_and_shared_picker(self):
        self.ordered(BOOK, 'copyarray .@order[0], cz_fb_order[0], 12;', '.@mob[.@n] = .@id;',
                     '.@query$ = "";', 'if (.@mode == 2)', 'input(.@query$', '.@query$ = "?" + .@query$;',
                     'else if (.@mode == 7)', '.@query$ = "!";', '只查本角色最近 12 组足迹中的普通掉落',
                     '未收录不等于可交', '交一张卡片', '.@m = 0;', '.@i < .@n;', '.@id = .@mob[.@i];',
                     'else if (inarray(.@mob, .@id) != .@i)', 'continue;',
                     'if (!callsub(L_Drops, .@id, .@query$))', 'continue;', '.@ids[.@m] = .@id;',
                     '暂无有效足迹', '没找到未收录的普通卡片', 'getstrlen(.@menu$ + .@tail$) >= 255',
                     '.@menu$ = .@brief$;', 'select(.@menu$ + .@tail$)', '.@pick >= .@m',
                     '.@id = .@ids[.@pick];', 'callsub(L_Drops, .@id, "")', 'cz_fb_target = .@id;')
        self.assertNotIn('getitemname', BOOK)  # Card names, including colons, are never menu options.

    def test_one_fresh_bounded_snapshot_and_literal_search(self):
        self.assertEqual(DROPS.count('getmobdrops('), 1)
        self.ordered(DROPS, '.@missing = .@query$ == "!";', 'delchar(.@query$, 0)',
                     'if (!getmobdrops(.@id))', 'return 0;', '.@count = $@MobDrop_count;',
                     'if (.@count <= 0)', 'return 0;', 'copyarray .@items[0], $@MobDrop_item[0], .@count;',
                     'if (.@query$ == "")', 'copyarray .@rates[0], $@MobDrop_rate[0], .@count;',
                     '.@i < .@count;', '.@item = .@items[.@i];', 'if (.@query$ != "")',
                     '.@query$ == "" + .@item', 'strpos(getitemname(.@item), .@query$)', 'return 1;',
                     'continue;', '.@rate = .@rates[.@i];')
        self.assertNotIn('$@MobDrop', DROPS.split('for (')[1])

    def test_normal_cards_per_species_read_only(self):
        self.ordered(DROPS, '.@normal = 0;', 'if (.@item > 0 && .@item <= INT_MAX)',
                     'if (getiteminfo(.@item, ITEMINFO_TYPE) == IT_CARD)', 'ITEMINFO_SUBTYPE) == CARD_NORMAL;',
                     'if (.@missing)', 'if (!.@normal || .@rate <= 0) continue;',
                     'if (inarray(.@cards, .@item) >= 0) continue;', 'if (getd("cz_album_" + .@item)) continue;',
                     'if (!.@found) mes getmonsterinfo', 'mes "　" + getitemname(.@item) + " #" + .@item;',
                     '.@cards[.@found] = .@item;', '.@found++;', 'continue;', 'if (.@missing) return .@found;')
        self.assertNotRegex(DROPS, r'\b(?:select|input|next|setd|getitem|delitem|countitem|getinventorylist|attachrid|freeloop)\b')

    def test_stale_failed_empty_and_shorter_replies(self):
        old = [(4001, 1, 'IT_CARD', 'CARD_NORMAL'), (4002, 2, 'IT_CARD', 'CARD_NORMAL')]
        replies = {1002: (True, 2, old), 1003: (False, 2, old), 1004: (True, 0, old), 1005: (True, 1, old)}
        recent = [1002, 1003, 1002, 1004, 1005] + [1002] * 7 + [9999]
        self.assertEqual(missing(recent, replies, set()), [(1002, [4001, 4002]), (1005, [4001])])
        self.assertEqual(missing(recent, replies, {4001, 4002}), [])
        self.assertEqual(missing([], {}, set()), [])

    def test_only_positive_normal_unrecorded_cards_once(self):
        rows = [(item, rate, 'IT_CARD', 'CARD_NORMAL') for item, rate in
                [(0, 1), (2**31, 1), (4001, 0), (4002, 1), (4001, 1), (4001, 9), (4003, 1)]]
        rows += [(501, 1, 'IT_HEALING', 'CARD_NORMAL'), (4004, 1, 'IT_CARD', 'CARD_ENCHANT')]
        self.assertEqual(missing([1002], {1002: (True, len(rows), rows)}, {4002}), [(1002, [4001, 4003])])


if __name__ == '__main__':
    unittest.main()
