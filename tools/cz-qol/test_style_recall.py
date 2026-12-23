#!/usr/bin/env python3
"""Offline contracts for character-local mirror preferences; no VM or client assets."""
import re
import unittest

from test_style_outfits import NPC, builtin, section


BOOK = section('} else if (.@pick == 7)', 'explode .@setdata$')
FX = section('S_Fx:', 'S_FxStart:')


class StyleRecall(unittest.TestCase):
    def ordered(self, text, *steps):
        offset = 0
        for step in steps:
            offset = text.index(step, offset) + len(step)

    def test_append_only_and_confirmed_favorite(self):
        self.ordered(BOOK, '.@fav = cz_style_fav;', '.@fav >= 1 && .@fav <= 5',
                     '.@favdata$ = cz_style_sets$[.@fav - 1]', '.@i < 5',
                     'select(.@menu$ + "取消:试穿常用搭配:清除常用搭配:常用光效:五套原件清点") - 1',
                     'if (.@set == 5) close;', 'callsub(S_Owner, .@aid, .@cid)', 'callsub(S_Ready)',
                     'if (.@set == 8)', 'if (.@set == 7)', 'if (.@set == 6)',
                     'if (.@set < 0 || .@set >= 5) close;', '.@ok = callsub(S_Details, .@old$)',
                     'else if (.@ok)', '整套试穿（收藏色）:整套试穿（另选试染色）:用当前穿戴覆盖:删除这套:两套混搭试穿:取消:设为常用搭配',
                     'if (.@act == 7)', 'select("取消:确认设为常用搭配") != 2',
                     'callsub(S_Owner, .@aid, .@cid)', 'callsub(S_Ready)', '.@gear$ != callsub(S_Gear)',
                     'cz_style_fav != .@fav', 'cz_style_sets$[.@set] != .@old$',
                     '!callsub(S_Details, .@old$, 1)', 'cz_style_fav = .@set + 1;', 'close;')

    def test_clear_and_slot_invalidation(self):
        self.ordered(BOOK, 'if (.@set == 7)', 'select("取消:确认清除常用搭配") != 2',
                     'callsub(S_Owner, .@aid, .@cid)', 'callsub(S_Ready)', 'cz_style_fav != .@fav',
                     'cz_style_fav = 0;', 'close;', 'if (.@set == 6)')
        for value in ['""', '.@new$']:
            self.ordered(BOOK, 'cz_style_sets$[.@set] = ' + value + ';',
                         'if (cz_style_sets$[.@set] == ' + value + ' && .@fav == .@set + 1) cz_style_fav = 0;')
        self.assertEqual(NPC.count('cz_style_fav = '), 4)
        self.assertNotRegex(NPC, r'[#@$]cz_style_(?:fav|fx)\b')

    def test_recall_uses_the_checked_whole_set_not_a_cached_view(self):
        self.ordered(BOOK, 'if (.@set == 6)', 'if (.@favdata$ == "")', '.@set = .@fav - 1;',
                     'cz_style_sets$[.@set] != .@favdata$', '.@recall = 1;', '.@old$ = cz_style_sets$[.@set]',
                     '.@gear$ = callsub(S_Gear)', 'callsub(S_Details, .@old$)', 'if (.@recall)',
                     'if (!.@ok)', 'close;', '.@act = 1;', '.@preview$ = .@old$;')
        self.ordered(NPC.split('close2;')[-1], 'callsub(S_Owner, .@aid, .@cid)', 'for (.@step',
                     'callsub(S_Ready)', 'callsub(S_Gear)', '.@recall && (cz_style_fav != .@fav',
                     'cz_style_sets$[.@set] != .@old$', 'callsub(S_Resolve, .@plan$', 'callsub(S_Color,',
                     'if (.@p < 6) break;', 'changelook ', 'sleep2 500;', 'callsub(S_Owner, .@aid, .@cid)',
                     '@cz_style_serial != .@serial', 'callsub S_Restore;')
        self.assertIn('playerattached() == getarg(0) && isloggedin(getarg(0), getarg(1))', NPC)

    def test_fx_is_opt_in_reconfirmed_and_throttled(self):
        labels = re.search(r'\.@fx = select\("取消:([^"]+)"\);', NPC)[1].split(':')
        self.assertIn('setarray .fx$[2], "' + '", "'.join(labels) + '";', NPC)
        self.ordered(FX, '.@saved = cz_style_fx;', '取消:设为' + ':设为'.join(labels) + ':关闭常用光效:重播常用光效',
                     '.@choice < 2 || .@choice > 6', 'callsub(S_Owner,', 'cz_style_fx != .@saved',
                     'if (.@choice == 6)', '.@saved < 2 || .@saved > 4', 'return .@saved;',
                     'if (.@choice == 5) .@choice = 0;', 'select("取消:确认保存光效偏好") != 2',
                     'callsub(S_Owner,', 'callsub(S_Ready)', 'cz_style_fx != .@saved', 'cz_style_fx = .@choice;')
        self.assertEqual(NPC.count('cz_style_fx = '), 1)
        self.ordered(BOOK, 'callsub(S_Fx, .@aid, .@cid)', '.@replay < 2 || .@replay > 4',
                     '.@pick = 5;', 'goto L_Ready;')
        self.ordered(NPC, '@cz_style_fx_check = 0;', 'L_Ready:', 'callsub S_FxStart, .@cid, .@replay;',
                     'callsub(S_Ready)', '.@fx = select(', 'close2;', 'callsub(S_Ready)', 'specialeffect2 ')
        self.assertIn('pc_setreg(sd, add_str("@menu"), menu);', builtin('select'))
        self.ordered(section('S_FxStart:', 'S_Sample:'), '@cz_style_fx_next > gettimetick(0)',
                     '@cz_style_fx_check = getarg(1) ? -getarg(1) : -1;', '@cz_style_fx_check = -@cz_style_fx_check;',
                     '.@fx = @cz_style_fx_check;', '@cz_style_fx_check = 0;', 'isloggedin(playerattached(), @cz_style_fx_cid)',
                     '@cz_style_fx_next > gettimetick(0)', '.@fx != cz_style_fx || @menu != .@fx',
                     '@cz_style_fx_next = gettimetick(0) + 3000;')
        self.assertNotRegex(NPC, r'\b(?:announce|mapannounce|areaannounce|addtimer|doevent|attachrid|hateffect)\b')


if __name__ == '__main__':
    unittest.main()
