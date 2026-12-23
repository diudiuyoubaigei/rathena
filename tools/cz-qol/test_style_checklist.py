#!/usr/bin/env python3
"""Offline mirror checklist contracts and synthetic inventory snapshots, not a game VM."""
import re
import unittest
from dataclasses import replace

from test_style_mix import outfit
from test_style_outfits import ENGINE, NPC, Piece, resolve, section


MENU = section('.@set = select(', 'if (.@set == 8)')
CHECK = section('S_Checklist:', 'S_HeadConflict:')
HEADS = section('S_HeadConflict:', 'S_Fx:')
DETAILS = section('S_Details:', 'S_Resolve:')
RESOLVE = section('S_Resolve:', 'S_Owned:')
OWNED = section('S_Owned:', 'S_Color:')


def indexed_rows(sets, bag):
    """Match only entire decimal strings, never a suffix, view, item ID or saved row."""
    keys = ''.join(':'.join(s) + ':' for s in sets if s)
    rows = {}
    for j in reversed(range(len(bag))):
        key = keys.find(',' + bag[j].uid + ':') + 1
        rows[key] = -1 if key in rows else j + 1

    def original(record, part):
        key = keys.find(',' + record.split(',')[-1] + ':') + 1
        row = rows.get(key, 0)
        return key and row > 0 and resolve(record, part, [bag[row - 1]])

    return [None if not s else tuple(i for i, piece in enumerate(s[4:])
                                   if piece != '-' and not original(piece, i)) for s in sets]


class StyleChecklist(unittest.TestCase):
    def ordered(self, body, *steps):
        start = 0
        for step in steps:
            start = body.index(step, start) + len(step)

    def test_append_recheck_and_return_do_not_fall_through(self):
        self.ordered(MENU, '.@menu$ + "取消:试穿常用搭配:清除常用搭配:常用光效:五套原件清点") - 1;',
                     'if (.@set == 5) close;', 'while (1)', 'if (!callsub(S_Owner, .@aid, .@cid)) close;',
                     'if (!callsub(S_Ready)) close;', 'if (.@set != 9) break;', 'callsub S_Checklist;',
                     'select("返回我的搭配:重查原件")', 'if (.@again == 2) continue;',
                     'if (.@again != 1 || !callsub(S_Owner, .@aid, .@cid)) close;',
                     '.@menu$ = "";', '.@favdata$ = "";', 'goto L_Ready;')
        self.ordered(NPC, 'L_Ready:', 'callsub(S_Owner, .@aid, .@cid)', 'callsub(S_Ready)',
                     '.@fav = cz_style_fav;', '.@set = select(')
        self.assertEqual(MENU.count('callsub(S_Ready)'), 1)
        self.assertNotRegex(MENU + CHECK + HEADS, r'\b(?:changelook|setlook|equip|unequip|getitem|delitem|'
                            r'Zeny|attachrid|query_sql|setd|sleep2|close2|specialeffect2|freeloop)\b|'
                            r'cz_style_\w+\$?(?:\[[^\]]+\])?\s*=(?!=)')
        self.assertNotRegex(CHECK, r'\bmes [^;]*(?:uid|uniqueid|keys|saved|rows|cz_style|永久|丢失)')

    def test_five_statuses_use_the_checked_parser_and_exact_original(self):
        self.ordered(CHECK, '.@i < 5', '.@saved$[.@i] = cz_style_sets$[.@i];', '.@keys$ += .@saved$[.@i] + ":";',
                     '.@i < 5', 'if (.@saved$[.@i] == "")', 'mes .@label$ + "空";', 'continue;',
                     'callsub(S_Details, .@saved$[.@i], 2, .@keys$, .@rows)', 'if (!.@status)', '暂不可试',
                     '记录、职业、性别和色板', 'if (.@status == (1 << 4)) mes .@label$ + "可试";',
                     '.@parts$ = "";', '.@p < 4', '.@status & (1 << .@p)', '.part$[.@p]',
                     '暂不可试（" + .@parts$', '原件目前未找到或试穿条件不符')
        self.ordered(DETAILS, '.@indexed = getargcount() == 4;', 'getarraysize(.@data$) != 8',
                     'implode(.@data$, ":") != getarg(0)', 'Class + "," + Sex', 'if (.@piece$ == "-") continue;',
                     'if (.@indexed)', 'callsub(S_Resolve, .@piece$, .@p, getarg(2), getarg(3))',
                     '.@value[.@p] = .@view;', '.@mask |= 1 << .@p;', 'if (!.@view) .@missing |= 1 << .@p;',
                     'S_Color, 4', 'S_Color, 5', 'if (!.@n || !.@ok) return 0;',
                     'if (.@indexed) .@missing |= callsub(S_HeadConflict, .@mask, .@value);',
                     'if (.@quiet == 2) return (1 << 4) | .@missing;')
        self.assertIn('if (callsub(S_HeadConflict, .@mask, .@value))', NPC)
        self.ordered(HEADS, 'getarg(0) & 7', '.@p < 3', 'getelementofarray(getarg(1), .@p) : getlook(.look[.@p])',
                     '.@target <= 0', 'inarray(.@heads, .@target)', '(1 << .@other) | (1 << .@p)')
        self.ordered(RESOLVE, 'getarraysize(.@a$) != 4', 'implode(.@a$, ",") != getarg(0)',
                     '.@a$[.@k] != "" + atoi(.@a$[.@k])', 'if (getargcount() == 4)',
                     'strpos(getarg(2), "," + .@a$[3] + ":") + 1', 'if (!.@key) return 0;',
                     'getelementofarray(getarg(3), .@key)', 'if (.@row <= 0) return 0;',
                     'callsub(S_Owned, .@s, atoi(.@a$[1]), .@a$[3], .@view, .@row)')
        self.ordered(OWNED, '.@row = getarg(4, 0);', 'if (.@row) .@i = .@row - 1;', 'else if (', 'countinarray(',
                     '.@i < 0 || .@i >= @inventorylist_count', '.@row && @inventorylist_uniqueid$[.@i] != .@uid$',
                     '@inventorylist_id[.@i] != .@id', 'getequipuniqueid(.eq[.@s]) != .@uid$',
                     '@inventorylist_identify', 'ITEMINFO_VIEW', 'ITEMINFO_EQUIPLEVELMIN')

    def test_one_pass_budget_for_600_rows_and_20_pieces(self):
        self.assertNotRegex(CHECK + DETAILS + RESOLVE, r'\b(?:getinventorylist|freeloop|countinarray)\b')
        self.ordered(CHECK, '@inventorylist_count <= MAX_INVENTORY',
                     'getarraysize(@inventorylist_uniqueid$) == @inventorylist_count',
                     '.@j = @inventorylist_count;', 'while (.@j > 0)')
        loop = CHECK.split('while (.@j > 0) {', 1)[1].split('}', 1)[0]
        self.assertEqual(' '.join(loop.split()), '.@j--; .@key = strpos(.@keys$, "," + @inventorylist_uniqueid$[.@j] + ":") + 1; '
                         '.@rows[.@key] = .@rows[.@key] ? -1 : .@j + 1;')
        # Static allowances per run_script_main, not measurements or live settings.
        cmd, jumps = map(int, re.search(r'(\d+), (\d+), //warn_func_mismatch_paramnum/check_cmdcount/check_gotocount', ENGINE).groups())
        per_row = 9 + 9 + 20 + 20 + 5  # while, decrement, key, indexed assignment, back edge
        self.assertLess(600 * per_row + 20 * 960 + 5 * 1200 + 1800, cmd)
        self.assertLess(600 + 20 * 50 + 5 * 64 + 80, jumps)

    def test_duplicates_similar_ids_holes_and_rechecks(self):
        original = Piece(4, 123, 42, str(2**64 - 1))
        alt = replace(original, uid=original.uid[1:], worn=True)
        coat = Piece(3, 234, 19, '123')
        full = outfit([original, None, None, coat], 0, 2)
        same = outfit([original, None, None, None], 0, 0)
        sets = [None, full, same, None, outfit([alt, None, None, None], 1, 1)]
        self.assertEqual(indexed_rows(sets, [alt]), [None, (0, 3), (0,), None, ()])
        self.assertEqual(indexed_rows(sets, [original, original, original, coat]), [None, (0,), (0,), None, (0,)])
        self.assertEqual(indexed_rows(sets, [replace(original, valid=False), coat]), [None, (0,), (0,), None, (0,)])
        self.assertEqual(indexed_rows(sets, [alt, coat, original]), [None, (), (), None, ()])
        self.assertEqual(indexed_rows(sets, []), [None, (0, 3), (0,), None, (0,)])
        bag = [Piece(i % 4, 300 + i, 400 + i, str(2**64 - 1 - i)) for i in range(600)]
        sets = [outfit(bag[i:i + 4], 0, 1) for i in (0, 4, 8, 12, 596)]
        self.assertEqual(indexed_rows(sets, bag[::-1]), [()] * 5)
        bag[-1] = replace(bag[0], item=999)
        self.assertEqual(indexed_rows(sets, bag), [(0,), (), (), (), (3,)])


if __name__ == '__main__':
    unittest.main()
