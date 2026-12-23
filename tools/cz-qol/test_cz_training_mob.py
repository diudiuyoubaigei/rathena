#!/usr/bin/env python3
"""Offline Renewal fixtures and paired rolls, not measured play time or income."""
from pathlib import Path
import unittest

import yaml

ROOT = Path(__file__).resolve().parents[2]


def table(name):
    with (ROOT / 'db/re' / (name + '.yml')).open('rb') as stream:
        return yaml.load(stream, Loader=getattr(yaml, 'CSafeLoader', yaml.SafeLoader))['Body']


def field_spawns():
    """Public persistent field/dungeon spawn lines, not script-created monsters."""
    for line in (ROOT / 'npc/re/scripts_monsters.conf').read_text().splitlines():
        if not line.startswith(('npc: npc/re/mobs/fields/', 'npc: npc/re/mobs/dungeons/', 'npc: npc/re/mobs/verus.txt')):
            continue
        path = line.split()[1]
        if Path(path).name.startswith(('gld_', 'teg_dun')):
            continue
        for row in (ROOT / path).read_text(encoding='latin1').splitlines():
            parts = row.partition('//')[0].split('	')
            if len(parts) >= 4 and parts[1] == 'monster':
                fields = parts[3].split(',')
                if len(fields) <= 4 or fields[4] in ('', '0'):
                    yield path, parts[0].split(',')[0], fields[0].strip()


# Reviewed exclusions among current regular Drops, not a runtime denylist. An unknown
# item must be reviewed before adding it to the server's closed set of intervals.
NON_MATERIAL = {
    714, 734, 736, 737, 739, 740, 742, 743, 746, 747, 752, 753, 754, 969,  # valuables / dolls
    1004, 1005, 1006, 1007, 1009, 1065, 6426, 6689, 6691, 6753,  # job tokens, tools, restricted
    7026, 7027, 7187, 7206, 7212, 7225, 7277, 7347,  # access keys / collectibles / quest
    7444, 7477, 7478, 7479, 7480, 7940, 11002, 11003,  # treasure, books, traps
    25159, 25257, 25618, 25669, 25723, 1000225,  # seals / letters / episode and event items
}


def reviewed_drops(mobs, items):
    ids = {key for _, _, key in field_spawns()}
    drops = set()
    for mob in mobs:
        if str(mob['Id']) not in ids and mob['AegisName'] not in ids:
            continue
        modes = mob.get('Modes', {})
        if (mob.get('Class', 'Normal') != 'Normal' or mob.get('MvpExp') or mob.get('MvpDrops')
                or not (mob.get('BaseExp') or mob.get('JobExp')) or mob.get('RaceGroups', {}).get('Treasure')
                or any(modes.get(k) for k in ('Mvp', 'StatusImmune', 'SkillImmune', 'FixedItemDrop'))
                or all(modes.get(k) for k in ('IgnoreMelee', 'IgnoreMagic', 'IgnoreRanged', 'IgnoreMisc'))):
            continue
        drops.update(d['Item'] for d in mob.get('Drops', []))
    cards, materials = set(), set()
    for item in items:
        if item['AegisName'] not in drops:
            continue
        if (item.get('Type') == 'Card' and item.get('SubType', 'Normal') == 'Normal'
                and item.get('Locations') and item['AegisName'].endswith('_Card')):
            cards.add(item['Id'])
        if item.get('Type', 'Etc') == 'Etc' and item['Id'] not in NON_MATERIAL:
            materials.add(item['Id'])
    return cards, materials
