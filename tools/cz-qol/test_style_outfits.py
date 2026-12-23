#!/usr/bin/env python3
"""Offline checks for the mirror's script/engine contract and reference-only outfits."""
import re
import unittest
from dataclasses import dataclass, replace
from pathlib import Path


ROOT = Path(__file__).resolve().parents[2]
SOURCE = (ROOT / 'npc/custom/cz/cz_style.txt').read_text(encoding='utf-8')
NPC = re.sub(r'//.*', '', SOURCE)
ENGINE = (ROOT / 'src/map/script.cpp').read_text(encoding='utf-8')
CONSTANTS = (ROOT / 'src/map/script_constants.hpp').read_text(encoding='utf-8')


def section(start, end):
    return NPC.split(start, 1)[1].split(end, 1)[0]


def builtin(name):
    return ENGINE.split(f'BUILDIN_FUNC({name})', 1)[1].split('\n}', 1)[0]


@dataclass(frozen=True)
class Piece:
    slot: int
    item: int
    view: int
    uid: str
    worn: bool = False
    valid: bool = True

    def record(self):
        return f'{self.slot},{self.item},{self.view},{self.uid}'


def resolve(record, part, inventory, uid_list=True):
    """Reference policy: rows are a new inventory snapshot, never saved bag indices."""
    slot, item, view, uid = record.split(',')
    if uid in ('', '0') or int(slot) not in (part, part + 4):
        return None
    matches = [row for row in inventory if row.uid == uid and (uid_list or row.worn)]
    if len(matches) != 1 or not matches[0].valid or matches[0].record() != record:
        return None
    return int(view) if int(item) > 0 and int(view) > 0 else None


def preview(records, inventory, current):
    target = list(current)
    for part, record in enumerate(records):
        if record == '-':
            continue
        view = resolve(record, part, inventory)
        if not view:
            return None
        target[part] = view
    heads = [v for v in target[:3] if v]
    return target if len(set(heads)) == len(heads) else None


class OutfitScript(unittest.TestCase):
    def test_encoding_labels_and_exports(self):
        self.assertEqual(SOURCE.encode('gbk').decode('gbk'), SOURCE)
        labels = re.findall(r'^(\w+):', NPC, re.M)
        self.assertEqual(len(labels), len(set(labels)))
        for target in re.findall(r'\bcallsub[ (](S_\w+)', NPC):
            self.assertIn(target, labels)
        code = re.sub(r'"[^"\n]*"', '', NPC)
        self.assertNotIn('"', code)
        stack = []
        for char in re.findall(r'[(){}\[\]]', code):
            if char in '({[':
                stack.append(char)
            else:
                self.assertEqual(stack.pop(), {')': '(', '}': '{', ']': '['}[char])
        self.assertFalse(stack)
        for name in set(re.findall(r'\b(?:SC|OPTION|EQI|EQP|ITEMINFO|LOOK|MF|SEX)_\w+', code)):
            self.assertIn(name, CONSTANTS)
        for name in set(re.findall(r'\b(?:cz_style|@inventorylist)\w*\$?', NPC)):
            self.assertLessEqual(len(name), 32)

    def test_engine_authority(self):
        self.assertIn('item->unique_id', builtin('getequipuniqueid'))
        self.assertIn('script_pushstr', builtin('getequipuniqueid'))
        self.assertIn('clif_changelook', builtin('changelook'))
        self.assertNotIn('pc_changelook', builtin('changelook'))
        for key in ('head_top', 'head_mid', 'head_bottom', 'robe', 'hair_color', 'clothes_color'):
            self.assertIn(f'sd->status.{key}', builtin('getlook'))
        inv = builtin('getinventorylist')
        self.assertIn('@inventorylist_uniqueid$', inv)
        self.assertIn('@inventorylist_disguised', inv)
        self.assertIn('sd->disguise != 0', inv)
        self.assertIn('st->rid == sd->id', inv)
        self.assertIn('if (.@worn <= 0) continue;', section('S_Resolve:', 'S_Owned:'))
        self.assertIn('unique_id', inv)
        self.assertIn('pc_setregstr', inv)
        self.assertRegex(inv, r'@inventorylist_uniqueid\$"\s*\)\s*,\s*j\s*\)')

    def test_menu_and_character_record(self):
        self.assertIn('prontera,174,189,4\tscript\t试衣镜::cz_style', NPC)
        for name in ('记下当前穿戴', '试穿记下的款式', '试染发色', '试染衣色', 'EF_FLOWERLEAF, SELF',
                     'feature.stylist', 'Stylist#prontera', '我的搭配'):
            self.assertIn(name, NPC)
        menu = section('} else if (.@pick == 7)', 'S_Ready:')
        self.assertIn('.@set < 0 || .@set >= 5', menu)
        self.assertIn('缺原件或不可用', NPC)
        self.assertIn('if (!.@ok) close;', menu)
        self.assertIn('if (.@act == 2) .@value[.@p] = callsub(S_Palette, .@p);', menu)
        self.assertLess(menu.index('取消:确认删除'), menu.index('cz_style_sets$[.@set] = "";'))
        self.assertLess(menu.index('取消:确认覆盖'), menu.index('.@new$ != callsub(S_Capture)'))
        self.assertLess(menu.index('.@new$ != callsub(S_Capture)'), menu.index('cz_style_sets$[.@set] = .@new$;'))
        self.assertEqual(len(re.findall(r'cz_style_sets\$\[.*?\] = [^=]', NPC)), 2)
        self.assertNotRegex(NPC, r'[#@$]cz_style_sets|\b(?:query_sql|setlook|equip|unequip|setiteminfo|getitem|'
                            r'delitem|rentitem|Zeny|atcommand|setoption|sc_start|disguise|setunitdata|countitem)\b')
        largest = Piece(7, 4294967295, 65535, str(2**64 - 1)).record()
        self.assertLess(len('1:65535,1:65535:65535' + (':' + largest) * 4), 255)

    def test_exact_piece_checks(self):
        sample = section('S_Sample:', 'S_Capture:')
        self.assertIn('getequipuniqueid(.eq[.@s])', sample)
        capture = section('S_Capture:', 'S_Details:')
        self.assertIn('getlook(.look[.@p])', capture)
        self.assertIn('.@s = .@p + 4', capture)
        self.assertIn('ITEMINFO_VIEW) != .@shown', capture)
        self.assertIn('Class + "," + Sex', section('S_Details:', 'S_Resolve:'))
        resolve_piece = section('S_Resolve:', 'S_Owned:')
        self.assertIn('.@s != .@p && .@s != .@p + 4', resolve_piece)
        self.assertIn('ITEMINFO_LOCATIONS) != .pos[.@t]', resolve_piece)
        owned = section('S_Owned:', 'S_Color:')
        for guard in ('.@uid$ == ""', '.@uid$ == "0"', 'inarray(@inventorylist_uniqueid$, .@uid$)',
                      'countinarray(@inventorylist_uniqueid$', '.@hits != 1', '.@i < 0 || .@i >= @inventorylist_count',
                      '@inventorylist_id[.@i] != .@id', 'getequipuniqueid(.eq[.@s]) != .@uid$',
                      '@inventorylist_uniqueid$[.@i] != .@uid$', '@inventorylist_identify', '@inventorylist_expire',
                      '@inventorylist_attribute', 'IT_ARMOR', 'ITEMINFO_LOCATIONS) != .pos[.@s]',
                      'ITEMINFO_VIEW) != .@view', 'SEX_BOTH', 'ITEMINFO_EQUIPLEVELMAX', 'ITEMINFO_EQUIPLEVELMIN'):
            self.assertIn(guard, owned)
        self.assertNotIn('@inventorylist_idx', NPC)
        self.assertNotRegex(NPC, r'atoi\([^)]*(?:uid|\.\@a\$\[3\])')

    def test_guard_recheck_restore(self):
        ready = section('S_Ready:', 'S_Sample:')
        for guard in ('MF_NOCOSTUME', 'MF_PVP', 'MF_GVG', 'MF_BATTLEGROUND', 'distance(', 'isdead()',
                      'OPTION_TRANSFORM', 'OPTION_COSTUME', 'SC_DRESSUP', 'SC_MONSTER_TRANSFORM',
                      'SC_ACTIVE_MONSTER_TRANSFORM', 'SC_SPIRIT', '@inventorylist_disguised'):
            self.assertIn(guard, ready)
        self.assertLess(ready.index('deletearray @inventorylist_uniqueid$'), ready.index('getinventorylist;'))
        loop = NPC.split('close2;')[-1].split('S_Ready:')[0]
        self.assertNotIn('changelook ', NPC.split('close2;')[1])
        for guard in ('callsub(S_Ready)', 'callsub(S_Gear) != .@gear$', 'callsub(S_Resolve, .@plan$',
                      'callsub(S_Color, .@p, .@value[.@p])', 'if (.@p < 6) break;'):
            self.assertLess(loop.index(guard), loop.index('changelook '))
        for guard in ('sleep2 500;', '.@step < 20', 'gettimetick(0) - .@start >= 10000',
                      '@cz_style_serial != .@serial', '@cz_style_tick != .@start', 'callsub S_Restore;'):
            self.assertIn(guard, loop)
        for label in ('OnPCLoadMapEvent:', 'OnPCDieEvent:', 'OnPCLogoutEvent:'):
            self.assertIn(label, NPC)
        restore = section('S_Restore:', 'OnInit:')
        self.assertIn('if (@cz_style_mask & (1 << .@p)) changelook .look[.@p], getlook(.look[.@p]);', restore)
        self.assertIn('@cz_style_mask = 0;', restore)
        self.assertEqual(NPC.count('changelook '), 2)


class OutfitReference(unittest.TestCase):
    def test_uid_and_relogin(self):
        original = Piece(4, 123, 42, str(2**64 - 1))
        other = replace(original, uid=str(2**64 - 2))
        record = original.record()
        for inv in ([], [other], [replace(other, worn=True)], [replace(original, uid='0')],
                    [replace(original, uid='')], [replace(original, item=124)], [replace(original, view=45)],
                    [replace(original, slot=0)], [replace(original, valid=False)], [original, original]):
            self.assertIsNone(resolve(record, 0, inv))
        self.assertEqual(resolve(record, 0, [other, original]), 42)
        self.assertEqual(resolve(record, 0, [original, other]), 42)
        self.assertIsNone(resolve(record, 0, [original], uid_list=False))
        self.assertEqual(resolve(record, 0, [replace(original, worn=True)], uid_list=False), 42)
        for uid in ('0', ''):
            bad = replace(original, uid=uid, worn=True)
            self.assertIsNone(resolve(bad.record(), 0, [bad]))

    def test_all_or_nothing_and_overlap(self):
        pieces = [Piece(i + 4, 200 + i, 300 + i, str(i + 1)) for i in range(4)]
        records = [p.record() for p in pieces]
        current = [1, 2, 3, 4]
        self.assertEqual(preview(records, list(reversed(pieces)), current), [300, 301, 302, 303])
        for part in range(4):
            self.assertIsNone(preview(records, pieces[:part] + pieces[part + 1:], current))
        self.assertIsNone(preview(records[::-1], pieces, current))
        records[1] = '-'
        self.assertEqual(preview(records, pieces, current), [300, 2, 302, 303])
        self.assertIsNone(preview(records, pieces, [1, 300, 3, 4]))
        self.assertEqual(current, [1, 2, 3, 4])


if __name__ == '__main__':
    unittest.main()
