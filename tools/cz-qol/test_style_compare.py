#!/usr/bin/env python3
"""Offline outfit comparison contracts and synthetic original-item cases; no game VM."""
import re
import unittest
from dataclasses import replace

from test_style_mix import FIELDS, PARTS, outfit
from test_style_outfits import Piece, resolve, section


BOOK = section('} else if (.@pick == 7)', 'explode .@setdata$')
PAIR = BOOK.split('if (.@act == 5) {', 1)[1].split('if (!.@ok) close;', 1)[0]
COMPARE = section('S_Compare:', 'S_Details:')
DETAILS = section('S_Details:', 'S_Resolve:')
NAME = section('S_MixName:', 'S_Compare:')


def compare_part(a, b, part, inventory):
    """Only verified originals can be classified, even for identical saved strings."""
    missing = tuple(x != '-' and not resolve(x, part, inventory) for x in (a, b))
    if any(missing):
        return missing
    if '-' in (a, b):
        return '保留当前穿戴'
    first, second = a.split(','), b.split(',')
    if first[3] == second[3]:
        return '同一原件'
    if first[1] == second[1]:
        return '同款不同原件'
    return '同外观不同物品' if first[2] == second[2] else '不同款'


class StyleCompare(unittest.TestCase):
    def ordered(self, text, *steps):
        start = 0
        for step in steps:
            start = text.index(step, start) + len(step)

    def test_append_only_for_saved_slots_and_cancel(self):
        self.ordered(BOOK, 'select(.@menu$ + "取消:试穿常用搭配:清除常用搭配:常用光效:五套原件清点") - 1',
                     'if (.@set < 0 || .@set >= 5) close;', 'if (.@old$ == "")', '.@act = 3;',
                     'if (.@recall)', 'else if (.@ok)',
                     '整套试穿（收藏色）:整套试穿（另选试染色）:用当前穿戴覆盖:删除这套:两套混搭试穿:取消:设为常用搭配:两套逐项对照")',
                     '.@compare = .@act == 8;', 'if (.@act == 7)',
                     'select("用当前穿戴覆盖:删除这套:取消:两套逐项对照") + 2;',
                     'if (.@act == 5) close;', '.@compare = .@act == 6;',
                     'if (.@compare) .@act = 5;', 'if (.@act < 1 || .@act > 5) close;')

    def test_distinct_saved_slots_and_fresh_snapshots(self):
        self.ordered(PAIR, 'callsub(S_Owner, .@aid, .@cid)', 'cz_style_sets$[.@set] != .@old$',
                     '.@list$ = "取消";', '.@i < 5', '.@i == .@set || cz_style_sets$[.@i] == ""',
                     '.@alt[.@count] = .@i;', '.@ref$[.@count] = cz_style_sets$[.@i];',
                     'if (!.@count)', '再来对照', 'close;', 'select(.@list$) - 2',
                     'if (.@which < 0 || .@which >= .@count) close;', '.@other = .@alt[.@which]',
                     '.@second$ = .@ref$[.@which]', 'callsub(S_Owner, .@aid, .@cid)', 'callsub(S_Ready)',
                     '.@gear$ != callsub(S_Gear)', 'cz_style_sets$[.@set] != .@old$',
                     'cz_style_sets$[.@other] != .@second$', 'if (.@compare)',
                     'callsub S_Compare, .@old$, .@second$, .@set + 1, .@other + 1;', 'close;')
        self.ordered(BOOK, 'callsub S_Compare,', 'close;', 'if (!.@ok) close;', 'callsub(S_Mix,')

    def test_read_only_and_private_output(self):
        self.assertNotRegex(PAIR + COMPARE + NAME, r'\b(?:changelook|setlook|equip|unequip|Zeny|getitem|delitem|'
                            r'specialeffect2|close2|sleep2|setd|query_sql|S_Mix|S_Palette|S_Capture)\b|'
                            r'cz_style_\w+\$?(?:\[[^\]]+\])?\s*=(?!=)')
        self.assertNotRegex(COMPARE, r'\bmes [^;]*(?:\.\@(?:a|b|one|two)\$|getarg\([01]\)|uid|uniqueid)')
        self.assertNotRegex(NAME, r'\.\@item\$\[3\]|uid|uniqueid')
        self.assertIn('if (getarg(1) >= 4) return getarg(0) + " 号";', NAME)
        self.assertIn('if (getarg(0) == "-") return "保留当前穿戴";', NAME)
        self.assertIn('getitemname(atoi(.@item$[1]))', NAME)
        self.assertIn('空位保留当前穿戴', COMPARE)

    def test_same_parser_and_six_fields(self):
        self.ordered(DETAILS, 'getarraysize(.@data$) != 8', 'implode(.@data$, ":") != getarg(0)',
                     'Class + "," + Sex', 'if (.@piece$ == "-") continue;', 'callsub(S_Resolve, .@piece$, .@p)',
                     'if (!.@view) .@missing |= 1 << .@p;', 'callsub(S_Color, 4,', 'callsub(S_Color, 5,',
                     'if (!.@n || !.@ok) return 0;', 'if (.@quiet == 2) return (1 << 4) | .@missing;',
                     'return !.@missing;')
        self.ordered(COMPARE, 'callsub(S_Details, getarg(0), 2)', 'callsub(S_Details, getarg(1), 2)',
                     'if (!.@left || !.@right)', 'return;', 'explode .@a$', 'explode .@b$',
                     '.@p < 6', '.@k = .@field[.@p]', 'callsub(S_MixName, .@a$[.@k], .@p)',
                     'callsub(S_MixName, .@b$[.@k], .@p)', 'if (.@p >= 4)', '（相同）', '（不同）',
                     '(.@left | .@right) & (1 << .@p)', '.@first$ += "（缺原件或不可试穿）"',
                     '.@second$ += "（缺原件或不可试穿）"', '.@a$[.@k] != "-" && .@b$[.@k] != "-"',
                     '.@a$[.@k] == .@b$[.@k]', '同一原件', '.@one$[1] == .@two$[1]', '同款不同原件',
                     '.@one$[2] == .@two$[2]', '同外观不同物品', '不同款', 'mes .part$[.@p]')
        fields = tuple(map(int, re.search(r'setarray \.@field\[0\], ([\d, ]+);', COMPARE)[1].split(',')))
        self.assertEqual(fields, FIELDS)
        self.assertEqual(PARTS, ['头上', '头中', '头下', '披肩', '发色', '衣色'])
        saved = outfit([None, None, None, Piece(7, 200, 42, '10')], 0, 5)
        self.assertEqual([saved[k] for k in fields], ['-', '-', '-', '7,200,42,10', '0', '5'])

    def test_exact_identity_missing_original_and_empty_slots(self):
        for part in range(4):
            item = Piece(part + 4, 123, 42, str(2**64 - 1))
            other = replace(item, uid=str(2**64 - 2))
            a, b = item.record(), other.record()
            self.assertEqual(compare_part(a, a, part, [item]), '同一原件')
            self.assertEqual(compare_part(a, b, part, [other, item]), '同款不同原件')
            for view, label in ((42, '同外观不同物品'), (43, '不同款')):
                alt = replace(other, item=124, view=view)
                self.assertEqual(compare_part(a, alt.record(), part, [item, alt]), label)
            self.assertEqual(compare_part(a, b, part, [other]), (True, False))
            self.assertEqual(compare_part(a, b, part, [item]), (False, True))
            for inventory in ([], [other], [item, item], [replace(item, valid=False)]):
                self.assertEqual(compare_part(a, a, part, inventory), (True, True))
            for x, y in ((a, '-'), ('-', a), ('-', '-')):
                self.assertEqual(compare_part(x, y, part, [item]), '保留当前穿戴')


if __name__ == '__main__':
    unittest.main()
