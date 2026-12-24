#!/usr/bin/env python3
"""Guild hall and rally: the numbers and lists in the scripts against the game data."""
from pathlib import Path
import json
import re
import unittest
import zlib

import yaml

ROOT = Path(__file__).resolve().parents[2]
HALL = (ROOT / 'npc/custom/cz/cz_guild_hall.txt').read_text(encoding='utf-8')
RALLY = (ROOT / 'npc/custom/cz/cz_guild.txt').read_text(encoding='utf-8')
CODE = (ROOT / 'src/map/cz_guild.inc').read_text(encoding='utf-8')


def data(path):
    return yaml.load((ROOT / path).read_text(encoding='utf-8'), Loader=yaml.CSafeLoader)['Body']


def array(name):
    out = []
    for at, body in re.findall(r'setarray ' + re.escape(name) + r'\[(\d+)\],([^;]+);', HALL):
        cells = re.findall(r'"([^"]*)"|(-?\d+)', body)
        assert int(at) in (len(out), 1), name
        out += [text or int(number) for text, number in cells]
    return out


def floors(names):
    """name -> (width, walkable cells) out of the map cache"""
    found = {}
    for path in ('db/map_cache.dat', 'db/re/map_cache.dat'):
        raw = (ROOT / path).read_bytes()
        at = 8
        for _ in range(int.from_bytes(raw[4:6], 'little')):
            name = raw[at:at + 12].split(b'\0')[0].decode()
            width = int.from_bytes(raw[at + 12:at + 14], 'little')
            size = int.from_bytes(raw[at + 16:at + 20], 'little')
            if name in names:
                found[name] = width, zlib.decompress(raw[at + 20:at + 20 + size])
            at += 20 + size
    return found


class GuildHall(unittest.TestCase):
    def test_every_place_can_be_stood_on(self):
        places = [*zip(array('.cmap$'), array('.cx'), array('.cy'), strict=True),
                  *zip(array('.map$'), array('.x'), array('.y'), strict=True),
                  ('job3_rune03', 39, 33), ('prontera', 174, 183)]
        npcs = [(m, int(x), int(y)) for m, x, y in
                re.findall(r'^(job3_rune03|prontera),(\d+),(\d+),\d\tscript', HALL + RALLY, re.M)]
        self.assertEqual(len(npcs), len(set(npcs)))
        cells = floors({p[0] for p in places + npcs})
        for name, x, y in places + npcs:
            width, floor = cells[name]
            self.assertNotIn(floor[x + y * width], (1, 5), (name, x, y))

    def test_training_places_go_up_in_level(self):
        level = array('.lv')
        self.assertEqual(level, sorted(level))
        self.assertEqual(len(level), len(array('.map$')))
        self.assertEqual(len(level), len(array('.name$')))

    def test_levels_and_total_price(self):
        cost = array('.cost')
        self.assertEqual([len(cost), len(array('.perk$')), len(array('.more$'))], [5, 5, 5])
        self.assertEqual(cost, sorted(cost))
        self.assertLessEqual(sum(cost), 5000000)

    def test_nothing_on_the_gift_list_is_cheaper_in_a_shop(self):
        price, sold = {}, set()
        for name in ('equip', 'etc', 'usable'):
            for row in data(f'db/re/item_db_{name}.yml'):
                price[row['Id']] = row.get('Buy') or row.get('Sell', 0) * 2
        for path in [*(ROOT / 'npc').glob('merchants/*.txt'), *(ROOT / 'npc/re').glob('merchants/*.txt')]:
            for line in path.read_text(encoding='utf-8', errors='replace').splitlines():
                if re.match(r'[^/\t]+\tshop(\(\w+\))?\t', line):
                    sold.update(map(int, re.findall(r',(\d+):-1', line)))
        for item, value in zip(array('.item'), array('.value'), strict=True):
            self.assertIn(item, price)
            self.assertNotIn(item, sold)
        # The hall's own shops sell nothing that can be given back to the guild
        shop = {int(n) for line in re.findall(r'\tshop\t.*', HALL) for n in re.findall(r',(\d+):-1', line)}
        self.assertFalse(shop & set(array('.item')))
        self.assertTrue(shop <= set(price))

    def test_last_bosses_exist(self):
        rooms = {row['Id'] for row in data('db/re/instance_db.yml')}
        mobs = {row['Id'] for row in data('db/re/mob_db.yml')}
        finals = [(int(a), int(b)) for a, b in re.findall(r'\{(\d+),(\d+)\}', CODE.split('finals[] = {')[1].split('};')[0])]
        lab = (ROOT / 'npc/re/instances/CentralLaboratory.txt').read_text(encoding='utf-8')
        self.assertIn('"#npc_con10"', CODE)
        self.assertIn('instance_npcname("#npc_con10") + "::OnMyMobDead";', lab)
        self.assertGreater(len(finals), 40)
        self.assertEqual(len(finals), len(set(finals)))
        for room, mob in finals:
            self.assertIn(room, rooms)
            self.assertIn(mob, mobs)
        hall = next(row for row in data('db/re/instance_db.yml') if row['Name'] == 'CZ Guild Hall')
        self.assertIn(f'hall_instance = {hall["Id"]};', (ROOT / 'src/map/cz_guild.hpp').read_text())

    def test_tables_go_away_with_the_guild(self):
        tables = set(re.findall(r'CREATE TABLE IF NOT EXISTS `(\w+)`',
                                (ROOT / 'sql-files/cz_updates/30_guild_hall.sql').read_text()))
        gone = (ROOT / 'src/char/int_guild.cpp').read_text(encoding='utf-8').split('int32 mapif_parse_BreakGuild(')[1].split('\n}')[0]
        for table in tables:
            self.assertIn(f'"{table}"', gone)

    def test_every_achievement_has_a_chinese_name(self):
        names = json.loads((ROOT / 'tools/cz-i18n/data/achievement_zh.json').read_text(encoding='utf-8'))
        self.assertEqual(set(map(int, names)), {row['Id'] for row in data('db/re/achievement_db.yml')})
        for name in names.values():
            self.assertEqual(name.encode('gbk').decode('gbk'), name)
            self.assertRegex(name, '[\u4e00-\u9fff]')

    def test_text_fits_the_client(self):
        for text in (HALL, RALLY):
            self.assertEqual(text.encode('gbk').decode('gbk'), text)
        self.assertLess(sum(len(f'{n}（怪物 250 级起）:'.encode('gbk')) for n in array('.name$')), 1900)
        self.assertLess(len(':'.join(array('.city$')).encode('gbk')), 250)


if __name__ == '__main__':
    unittest.main()
