#!/usr/bin/env python3
"""Read the production NPC contract, then exercise synthetic record combinations offline.
No rAthena VM, player sessions, GRFs or database.
"""
import itertools
import re
import unittest
from pathlib import Path

from test_style_outfits import NPC, Piece, preview, section


MIX = section('S_Mix:', 'S_MixName:')
FIELDS = tuple(int(n) for n in re.search(r'setarray \.@field\[0\], ([\d, ]+);', MIX)[1].split(','))
PARTS = re.findall('"([^"]+)"', NPC.split('setarray .part$[0], ', 1)[1].split(';', 1)[0])


def outfit(gear, hair, cloth):
    return ('1', '7,1', str(hair), str(cloth), *(x.record() if x else '-' for x in gear))


def choose(left, right, mask):
    # Reference model uses semantic slot order, not the menu's compressed indices.
    pieces = tuple((right if mask & (1 << p) else left)[p + 4] for p in range(4))
    if all(x == '-' for x in pieces):
        return None
    return (*left[:2], (right if mask & 16 else left)[2], (right if mask & 32 else left)[3], *pieces)


class MixerContract(unittest.TestCase):
    def test_query_is_own_immediate_and_read_only(self):
        self.assertIn('bindatcmd "czstyle", strnpcinfo(3) + "::OnStyle", 0, 100;', NPC)
        query = section('OnStyle:', 'OnInit:')
        for guard in ['charat(.@atcmd_command$, 0) != "@"', 'if (.@atcmd_numparameters)']:
            self.assertLess(query.index(guard), query.index('cz_style_sets$'))
        self.assertIn('.@i < 5', query)
        self.assertIn('getlook(LOOK_HAIR_COLOR)', query)
        self.assertIn('getlook(LOOK_CLOTHES_COLOR)', query)
        self.assertEqual(query.count('cz_style_sets$'), 1)
        self.assertIn('if (cz_style_sets$[.@i] == "") continue;', query)
        self.assertNotRegex(query, r'\b(?:attachrid|callsub|callfunc|select|getinventorylist|changelook|specialeffect2|mes|set|setd|query_sql|getitem|delitem|Zeny)\b')
        self.assertNotRegex(query, r'(?:@cz_style|uniqueid|\.\@atcmd_parameters)')
        self.assertIn('npc: npc/custom/cz/cz_style.txt', (Path(__file__).resolve().parents[2] / 'npc/scripts_custom.conf').read_text())

    def test_cancellation_and_valid_sources_before_review(self):
        book = section('} else if (.@pick == 7)', 'explode .@setdata$')
        self.assertIn('用当前穿戴覆盖:删除这套:两套混搭试穿:取消', book)
        self.assertIn('if (.@act == 5) close;', book)
        self.assertIn('if (.@act < 1 || .@act > 5) close;', book)
        mix = book.split('if (.@act == 5) {', 1)[1]
        prior = -1
        for step in ['.@list$ = "取消"', '.@i < 5', '.@i == .@set || cz_style_sets$[.@i] == ""',
                     '.@ref$[.@count] = cz_style_sets$[.@i]', 'if (!.@count)', 'select(.@list$) - 2',
                     '.@which < 0 || .@which >= .@count', '.@other = .@alt[.@which]',
                     '.@second$ = .@ref$[.@which]', 'callsub(S_Ready)', 'cz_style_sets$[.@set] != .@old$',
                     'cz_style_sets$[.@other] != .@second$', 'callsub(S_Details, .@second$)', 'callsub(S_Mix,',
                     'if (.@preview$ == "") close;', 'callsub(S_Ready)', '.@gear$ != callsub(S_Gear)',
                     'cz_style_sets$[.@set] != .@old$', 'cz_style_sets$[.@other] != .@second$',
                     'callsub(S_Details, .@old$, 1)', 'callsub(S_Details, .@second$, 1)',
                     'callsub(S_Details, .@preview$)', 'select("取消:确认混搭试穿") != 2']:
            prior = mix.index(step, prior + 1)
        self.assertNotRegex(mix + MIX, r'\b(?:changelook|specialeffect2|setlook|equip|unequip|getitem|delitem|Zeny)\b|cz_style_sets\$\[.+?\]\s*=(?!=)')
        self.assertIn('explode .@setdata$, .@preview$, ":";', NPC)

    def test_compact_choices_and_revalidation_after_close(self):
        self.assertEqual(PARTS, ['头上', '头中', '头下', '披肩', '发色', '衣色'])
        self.assertEqual(FIELDS, (4, 5, 6, 7, 2, 3))
        for text in ['if (!.@options)', '.@list$ = "取消"', '.@n = 0;', '.@pieces = 0;',
                     '.@result$[.@k] = .@use ? .@b$[.@k] : .@a$[.@k]', 'if (!(.@options & (1 << .@p))) continue;',
                     '.@change[.@n] = .@p;', 'select(.@list$ + ":核对混搭") - 2',
                     'if (.@choice < 0 || .@choice > .@n) return "";', 'if (!.@pieces) continue;',
                     '.@bits ^= 1 << .@change[.@choice];', 'return implode(.@result$, ":");']:
            self.assertIn(text, MIX)
        self.assertNotIn('getitemname', MIX)  # dynamic options include only trusted slot labels and numbers
        display = NPC.split('close2;')[-1].split('S_Ready:', 1)[0]
        each = display.split('for (.@step', 1)[1].split('changelook ', 1)[0]
        for text in ['if (.@act == 5)', 'cz_style_sets$[.@set] != .@old$', 'cz_style_sets$[.@other] != .@second$',
                     'callsub(S_Details, .@old$, 1)', 'callsub(S_Details, .@second$, 1)',
                     'callsub(S_Resolve, .@plan$', 'callsub(S_Color', 'callsub(S_Ready)', 'callsub(S_Gear)']:
            self.assertIn(text, each)
        details = section('S_Details:', 'S_Resolve:')
        self.assertIn('.@quiet = getarg(1, 0);', details)
        self.assertIn('if (!.@quiet) {', details)
        self.assertIn('deletearray .@a$[0];', details)
        self.assertIn('implode(.@data$, ":") != getarg(0)', details)
        self.assertIn('implode(.@a$, ",") != getarg(0)', section('S_Resolve:', 'S_Owned:'))
        self.assertIn('if (@cz_style_mask) callsub S_Restore;', display)

    def test_all_64_combinations_keep_exact_original_ids_and_colors(self):
        gear = [Piece(i, 300 + i, 500 + i, str(2**64 - 1 - i)) for i in range(8)]
        left, right = outfit(gear[:4], 0, 7), outfit(gear[4:], 4, 0)
        before = (left, right)
        for mask in range(64):
            mixed = choose(left, right, mask)
            via_fields = list(left)
            for p, field in enumerate(FIELDS):
                if mask & (1 << p):
                    via_fields[field] = right[field]
            self.assertEqual(tuple(via_fields), mixed)
            expected = [500 + p + (4 if mask & (1 << p) else 0) for p in range(4)]
            self.assertEqual(preview(mixed[4:], gear, [1, 2, 3, 4]), expected)
            self.assertLess(len(':'.join(mixed)), 255)
            self.assertEqual(before, (left, right))
        self.assertEqual(choose(left, right, 0), left)
        self.assertEqual(choose(left, right, 63), right)

    def test_empty_positions_reversible_sparse_menu_and_overlap(self):
        top = Piece(0, 123, 10, '18446744073709551615')
        mid = Piece(5, 456, 11, '18446744073709551614')
        left = outfit([top, None, None, None], 1, 1)
        right = outfit([None, mid, None, None], 3, 1)
        available = [p for p, field in enumerate(FIELDS) if left[field] != right[field]]
        self.assertEqual(available, [0, 1, 4])
        self.assertIsNone(choose(left, right, 1))
        for path in itertools.permutations(available):
            bits = 0
            for p in (*path, *path[::-1]):
                choice = available.index(p) + 2
                bits ^= 1 << available[choice - 2]
            self.assertEqual(bits, 0)
        mixed = choose(left, right, 18)
        self.assertEqual(mixed[2:4], ('3', '1'))
        self.assertEqual(preview(mixed[4:], [mid, top], [1, 2, 3, 4]), [10, 11, 3, 4])
        self.assertIsNone(preview(mixed[4:], [mid, top], [1, 2, 10, 4]))
        self.assertIsNone(preview(mixed[4:], [top], [1, 2, 3, 4]))


if __name__ == '__main__':
    unittest.main()
