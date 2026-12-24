#!/usr/bin/env python3
"""Treasure hunt rules: reachable spots, a prize fixed with the map, the exchange list and the two items."""
from pathlib import Path
import re
import struct
import unittest
import zlib
from zlib import crc32

import yaml

if __package__:
    from . import make_imports
else:
    import make_imports

ROOT = Path(__file__).resolve().parents[2]
SOURCE = (ROOT / 'npc/custom/cz/cz_adventure.txt').read_text(encoding='utf-8')
CODE = re.sub(r'^\s*//.*', '', SOURCE, flags=re.M)
HOUSE = (ROOT / 'npc/custom/cz/cz_house.txt').read_text(encoding='utf-8')
SITES = re.findall(r'"(\w+),(\d+),(\d+)"', CODE.split('setarray .spot$[0],')[1].split(';')[0])
DIG = CODE.split('\nOnShovel:\n', 1)[1].split('\n}\n', 1)[0]


def function(name):
    return CODE.split(f'function\tscript\t{name}\t', 1)[1].split('\n}', 1)[0]


def numbers(text, name):
    return [int(v) for v in re.search(r'setarray ' + re.escape(name) + r', ([^;]+);', text)[1].split(',')]


def cells(wanted):
    """Walkability straight from the server's map cache."""
    found = {}
    for path in ('db/map_cache.dat', 'db/re/map_cache.dat'):
        data = (ROOT / path).read_bytes()
        at = 8
        for _ in range(struct.unpack_from('<H', data, 4)[0]):
            name = data[at:at + 12].split(b'\0')[0].decode()
            xs, ys, size = struct.unpack_from('<hhi', data, at + 12)
            at += 20
            if name in wanted:
                found[name] = xs, ys, zlib.decompress(data[at:at + size])
            at += size
    return found


class TreasureHunt(unittest.TestCase):
    def test_spots_keep_their_order_and_can_be_walked_to(self):
        self.assertEqual((len(SITES), len(set(SITES)), len({m for m, _, _ in SITES})), (56, 56, 14))
        # The position in this list is a bit in every character's saved footprints.
        self.assertEqual(crc32(';'.join(map(','.join, SITES)).encode()), 0x5ef15553)
        grid = cells({m for m, _, _ in SITES})
        for name, x, y in SITES:
            xs, ys, cell = grid[name]
            self.assertIn(cell[int(y) * xs + int(x)], (0, 3), (name, x, y))
            self.assertEqual((xs, ys), (320 if name == 'moc_fild12' else 400, 400), name)   # F_CzTreClue divides by this

    def test_prize_belongs_to_the_map_and_changes_only_with_it(self):
        self.assertNotIn('cz_tre_gift', function('F_CzTreSpot'))
        self.assertEqual(len(re.findall(r'cz_tre_gift = ', CODE)), 3)   # mimic, item, and gone with the map
        self.assertNotIn('rand(', DIG)
        gift = function('F_CzTreGift')
        items, odds = numbers(gift, '.@item[0]'), numbers(gift, '.@w[0]')
        self.assertEqual((items[0], len(items)), (0, len(odds)))
        self.assertLess(int(re.search(r'rand\(5000, (\d+)\)', gift)[1]), 100000)   # coins must not look like an item

    def test_digging_pays_once_and_keeps_the_map_when_it_cannot(self):
        steps = ['!= 5', '!countitem(6381)', 'callsub(S_Fits)', 'progressbar', '!= .@spot$', 'callsub(S_Fits)',
                 'monster ', '藏宝图还在', 'callfunc "F_CzTreEnd";', 'Zeny += .@gift;', 'getitem .@id', 'cz_tre_pt += .@pt;']
        at = -1
        for step in steps:
            found = DIG.find(step, at + 1)
            self.assertGreater(found, at, step)
            at = found
        self.assertNotRegex(DIG.split('progressbar', 1)[1], r'\b(select|next|sleep2?|input)\b')

    def test_exchange_list(self):
        shop = CODE.split('::cz_treasure\t', 1)[1]
        gifts, need = numbers(shop, '.gift[0]'), numbers(shop, '.need[0]')
        self.assertEqual(len(gifts), len(need))
        self.assertGreaterEqual(len(gifts), 6)
        self.assertGreater(min(need), 0)
        kinds = len(re.search(r'setarray \.name\$\[1\], ([^;]+);', HOUSE)[1].split(','))
        self.assertTrue(all(1 <= g <= kinds for g in gifts if g < 100))
        db = (ROOT / 'db/re/item_db_equip.yml').read_text(encoding='utf-8')
        for item in (g for g in gifts if g >= 100):
            entry = re.search(rf'^  - Id: {item}\n((?:    .*\n)+)', db, re.M)
            self.assertIsNotNone(entry, item)
            self.assertIn('Costume_', entry[1], item)

    def test_same_two_items_everywhere(self):
        header = (ROOT / 'src/map/cz_treasure.hpp').read_text(encoding='utf-8')
        ids = tuple(map(int, re.search(r'map_item = (\d+), shovel = (\d+)', header).groups()))
        changed = {entry['Id']: entry for entry in make_imports.ITEMS}
        self.assertLessEqual(set(ids), set(changed))
        self.assertEqual(changed[ids[0]]['Script'], 'callfunc "F_CzTreOpen";')
        self.assertEqual(changed[ids[1]]['Script'], 'doevent "cz_dig::OnShovel";')
        self.assertIn(f'delitem {ids[0]}, 1;', function('F_CzTreOpen'))
        self.assertIn(f'countitem({ids[1]})', DIG)
        etc = yaml.load((ROOT / 'db/re/item_db_etc.yml').read_text(encoding='utf-8'), Loader=yaml.CSafeLoader)['Body']
        self.assertLessEqual(set(ids), {entry['Id'] for entry in etc})


if __name__ == '__main__':
    unittest.main()
