#!/usr/bin/env python3
"""Offline checks for the cz Renewal garden. Run with Python 3 + PyYAML; no server or client needed."""
import re
import struct
import zlib
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[2]
LOADER = getattr(yaml, 'CSafeLoader', yaml.SafeLoader)
SEASONS = ('Spring', 'Summer', 'Autumn', 'Winter')
STATS = ('Pow', 'Con', 'Spl', 'Crt', 'Sta', 'Wis')
CUSTOM = 'npc/custom/cz/cz_garden.txt'
QUEST = 'npc/re/quests/garden_of_time.txt'
BARTER = 'npc/re/merchants/barters/'


def require(condition, message):
    if not condition:
        raise ValueError(message)


def body(path):
    return yaml.load((ROOT / path).read_bytes(), Loader=LOADER)['Body']


def indexed(rows, key):
    result = {}
    for row in rows:
        require(row[key] not in result, f'duplicate {key}: {row[key]}')
        result[row[key]] = row
    return result


def script(path):
    # An upstream comment in garden_of_time.txt contains non-UTF-8 bytes.
    text = (ROOT / path).read_text(encoding='utf-8', errors='replace' if path == QUEST else 'strict')
    return re.sub(r'/\*.*?\*/|//[^\n]*', '', text, flags=re.S)


def hook(conf, path):
    lines = re.findall(r'^\s*npc:\s*(\S+)', script(conf), re.M)
    require(lines.count(path) == 1, f'{conf}: expected one active npc: {path}')


def check_hooks(npc, quest):
    hook('npc/scripts_custom.conf', CUSTOM)
    hook('npc/re/scripts_athena.conf', QUEST)
    hook('npc/re/scripts_athena.conf', 'npc/re/merchants/refine.txt')
    for parent, child in [('npc/barters.yml', 'npc/re/merchants/barters.yml'),
                          ('npc/re/merchants/barters.yml', BARTER + 'garden_of_time.yml'),
                          ('npc/re/merchants/barters.yml', BARTER + 'refine.yml'),
                          ('db/item_enchant.yml', 'db/re/item_enchant.yml'),
                          ('db/item_reform.yml', 'db/re/item_reform.yml'),
                          ('db/map_drops.yml', 'db/re/map_drops.yml')]:
        imports = yaml.load((ROOT / parent).read_bytes(), Loader=LOADER)['Footer']['Imports']
        require(any(x['Path'] == child and x.get('Mode', 'Renewal') == 'Renewal' for x in imports), child)
    for qid in (12592, 12595, 12596, 12620):
        require(f'completequest {qid};' in quest and f'isbegin_quest({qid}) != 2' in npc, f'quest gate {qid}')
    require('BaseLevel < 250' in npc and not re.search(r'^\s*On\w+:', npc, re.M), 'manual level-250 NPC only')
    for machine, ids in [(3, [117, 119, 121, 123]), (4, [142, 118, 120, 122, 124])]:
        block = quest.split(f'\tSubspace vending machine#{machine}\t')[1].split('OnInit:')[0]
        require('isbegin_quest(12620) != 2' in block and enchant_ids(block) == ids, f'machine #{machine}')
    require(enchant_ids(npc) == [142, 118, 120, 122, 124], 'manual access to hidden machine #4')
    require('item_reform("Season_H_Upgrade")' in quest, 'missing cloak reform hook')
    require(all(f'callshop( "barter_t_garden_{i}" )' in quest for i in (4, 5)), 'missing garden equipment shop')
    refine = script('npc/re/merchants/refine.txt')
    require(all(f'callshop "barter_refine_{i}"' in refine for i in (1, 2, 3)), 'missing refine shop')
    # The common map cache uses a padded 8-byte header, then 20-byte entries (src/map/map.cpp).
    raw = (ROOT / 'db/map_cache.dat').read_bytes()
    offset = 8
    for _ in range(struct.unpack_from('<H', raw, 4)[0]):
        name, w, h, size = struct.unpack_from('<12shhi', raw, offset)
        offset += 20
        if name.rstrip(b'\0') == b't_garden':
            cells = zlib.decompress(raw[offset:offset + size])
            break
        offset += size
    else:
        raise ValueError('missing t_garden in db/map_cache.dat')
    path = [(118, 79)]
    seen = set(path)
    for x, y in path:
        for a, b in ((x-1, y), (x+1, y), (x, y-1), (x, y+1)):
            if (a, b) not in seen and 0 <= a < w and 0 <= b < h and cells[b*w+a] in (0, 2, 3, 4, 6):
                seen.add((a, b))
                path.append((a, b))
    require('t_garden,141,111,4\tscript\t四季物资官::cz_garden\t' in npc and 't_garden,141,111,' not in quest
            and {(141, 111), (105, 118), (126, 126), (132, 120), (135, 117)} <= seen, 'garden access')


def enchant_ids(text):
    return [int(x) for x in re.findall(r'item_enchant\((\d+)\)', text)]


def sources(quest):
    # Only count actual spawns in enabled scripts. A mob/item definition alone is not a source.
    mobs = indexed(body('db/re/mob_db.yml'), 'Id')
    by_name = {m['AegisName']: m for m in mobs.values()}
    spawns = set()
    for field in ('c_tower', 'glastheim', 'nif_dun', 'amicitia', 'for_dun'):
        file = f'npc/re/mobs/dungeons/{field}.txt'
        hook('npc/re/scripts_monsters.conf', file)
        text = script(file)
        for line in text.splitlines():
            cols = line.split('\t')
            if len(cols) < 4 or cols[1] != 'monster':
                continue
            mid, qty = cols[3].split(',')[:2]
            if int(qty) > 0:
                name = mobs[int(mid)]['AegisName'] if mid.isdigit() else mid
                spawns.add((cols[0].split(',')[0], name))
    # for_dun also spawns the contaminated variants by script on alternating maps.
    require('monster .@map$,0,0,"--ja--",.@i,.@amount' in text and 'OnTimer60000:' in text, 'contamination spawns')
    for area, start, end in re.findall(r'callsub\( S_Spawn, "(for_dun0[12])", (\d+), (\d+), [1-9]\d* \)', text):
        spawns.update((area, mobs[mid]['AegisName']) for mid in range(int(start), int(end)+1))
    drops = {d['Item'] for _, name in spawns for d in by_name[name].get('Drops', []) if d.get('Rate', 0) > 0}
    for area in body('db/re/map_drops.yml'):
        for mob in area.get('SpecificDrops', []):
            if (area['Map'], mob['Monster']) in spawns:
                drops.update(d['Item'] for d in mob['Drops'] if d.get('Rate', 0) > 0)
    require({'Etel_Dust', 'Shadowdecon', 'Zelunium', 'MD_Hol_Fragment', 'Contored_Spi_Wrath'} <= drops,
            'missing field or map drops')
    quests = indexed((q for q in body('db/re/quest_db.yml') if 12621 <= q['Id'] <= 12643), 'Id')
    offered = {q for a, b in re.findall(r'rand\((126\d\d),(126\d\d)\)', quest) for q in range(int(a), int(b)+1)}
    require(set(quests) == offered == set(range(12621, 12644)), 'daily quest offers')
    for qid in range(12621, 12639):
        for t in quests[qid]['Targets']:
            if 'Mob' in t:
                ok = any((m, t['Mob']) in spawns for m in ('for_dun01', 'for_dun02'))
            else:
                ok = any(active and (t['Location'], m) in spawns for m, active in t['MapMobTargets'].items())
            require(ok and t['Count'] > 0, f'no hunt target for {qid}')
    calls = re.findall(r'callsub\(\s*S_(Hunt|Gathering),\s*(\d+),\s*"[^"\n]*",\s*([\d,\s]+)\)', quest)
    rewards = {}
    for kind, qid, args in calls:
        nums = [int(x) for x in args.split(',')]
        if kind == 'Gathering':
            require(items[nums[0]] in drops and nums[1] > 0, f'gathering {qid}')
        rewards[int(qid)] = nums[2 if kind == 'Gathering' else 0]
    expected = [1001464]*4 + [1001461]*4 + [1001463]*4 + [1001462]*4 + [1001465]*2 + list(range(1001461, 1001466))
    require(rewards == dict(enumerate(expected, 12621)) and 'getitem getarg(2),1;' in quest
            and 'getitem getarg(4),1;' in quest, 'hunt/gather reward mapping')
    return drops | {items[i] for i in rewards.values()}


def materials(row, key='Materials'):
    field = 'Item' if key == 'RequiredItems' else 'Material'
    return {name: x.get('Amount', 1) for name, x in indexed(row[key], field).items()}


def trades(npc, known):
    # Verify menu keys, yields, currency sinks and the role of each consumed item independently.
    recipes = {}
    for key, raw in re.findall(r'case (\d+): setarray \.@r\[0\], ([\d, ]+); break;', npc):
        out, qty, fee, *args = map(int, raw.split(','))
        cost = dict(zip(args[::2], args[1::2]))
        require(int(key) not in recipes and out not in cost and len(args) == 2*len(cost) and cost, key)
        require(all(etc[items[i]]['Type'] == 'Etc' for i in [out, *cost]), f'non-material in {key}')
        require(0 < fee * 50 <= 10000000 and all(0 < x * 50 <= 30000 for x in [qty, *cost.values()]), key)
        require(qty * etc[items[out]].get('Sell', etc[items[out]].get('Buy', 0)) < fee, f'resale {out}')
        recipes[int(key)] = (out, qty, fee, cost)
    expected = {}
    for i, element in enumerate((3, 1, 4, 2)):
        k, energy, a = (i+1)*10, 1001440+i, (1001426, 1001428, 1001430, 1001424)[i]
        expected[k+1] = (energy, 4, 30000, {1001460+element: 1, a: 6, a+1: 6})
        for j, (part, amount) in enumerate(((a+1, 4), (a, 4), (1001432+element, 1))):
            expected[k+2+j] = (1001444+3*i+j, 1, 25000, {energy: 1, part: amount})
    expected.update({51: (1001457, 5, 30000, {1001462: 1, 1001464: 1}),
                     52: (1001458, 5, 30000, {1001461: 1, 1001463: 1}),
                     53: (1001456, 5, 50000, {1001465: 1, 1000322: 2}),
                     54: (1001600, 2, 50000, dict.fromkeys(range(1001461, 1001465), 1)),
                     55: (1001600, 2, 50000, {1001414: 1, 1000322: 2}),
                     71: (1000322, 5, 50000, {1001414: 1, 1001432: 5}),
                     72: (6635, 3, 120000, {1000322: 2, 25729: 1, 25731: 1})})
    for j, ore in enumerate((25729, 25731, 25729, 25729, 25731, 25731)):
        expected[61+j] = (1000442+j, 5, 30000, {ore: 1, 1000322: 1})
    for j, (result, base) in enumerate(((1000335, 1000331), (1000336, 1000332), (1000371, 1000370), (1000369, 1000368))):
        expected[73+j] = (result, 1, 100000 if j < 2 else 200000, {base: 2 if j < 2 else 1, 25731-2*(j%2): 1+j//2})
    require(recipes == expected, f'wrong recipe keys or costs: {[k for k in recipes.keys() | expected.keys() if recipes.get(k) != expected.get(k)]}')
    menus = re.findall(r'\.@key = (\d+) \+ select\("([^"]+)"\)', npc)
    require({int(k)+i for k, menu in menus for i in range(1, len(menu.split(':')))} == recipes.keys(), 'unreachable recipe')
    checks = ('input(.@n,0,50)', 'select("取消:确认兑换") != 2', 'Zeny < .@fee', 'countitem(.@r[.@i]) <',
              '.@before + .@qty > 30000', '!checkweight(.@out,.@qty)', '!checkweight(1201,1)',
              'getitem .@out,.@qty;', 'countitem(.@out) != .@before + .@qty', 'delitem .@r[.@i]', 'Zeny -= .@fee;')
    pos = 0
    for check in checks:
        pos = npc.index(check, pos) + len(check)
    require(not re.search(r'\b(next|select|input|sleep2?|close2)\b', npc[npc.index('getitem .@out,'):pos]), 'yield during settlement')
    # Add the actual normal ore conversion routes first; no cash items or rare boxes as roots.
    for shop in body(BARTER + 'refine.yml')[:2]:
        for row in shop['Items']:
            if row['Item'] in ('Bradium', 'Carnium', 'Ethernium', 'Etherdeocon', 'Etel_Bradium', 'Etel_Carnium'):
                if materials(row, 'RequiredItems').keys() <= known:
                    known.add(row['Item'])
    for key, (out, _, _, cost) in sorted(recipes.items()):
        missing = {items[i] for i in cost} - known
        require(not missing, f'missing sources for recipe {key}: {missing}')
        known.add(items[out])
    return len(recipes)


def equipment(known):
    gear = {}
    shops = indexed(body(BARTER + 'garden_of_time.yml'), 'Name')
    reforms = next(x['BaseItems'] for x in body('db/re/item_reform.yml') if x['Item'] == 'Season_H_Upgrade')
    for i, season in enumerate(SEASONS):
        parts = {f'{season}_Material_{n}': 3 for n in (1, 2, 3)}
        for shop, base, prefix in ((5, 480345, 'Season_Hood_'), (4, 490483, 'Signet_Of_')):
            name = prefix + season
            row = indexed(shops[f'barter_t_garden_{shop}']['Items'], 'Index')[i]
            cost = dict(parts)
            if shop == 4:
                cost.update(Fruit_Of_Birth=25, Fruit_Of_Extinction=25)
            require(row['Item'] == name and row['Zeny'] == 5000000 and materials(row, 'RequiredItems') == cost
                    and cost.keys() <= known, f'barter {name}')
            gear[name] = base+i
        row = indexed(reforms, 'BaseItem')['Season_Hood_' + season]
        name = 'Circul_Of_Life_' + season
        cost = dict(Circul_Of_Life=30, Fruit_Of_Birth=15, Fruit_Of_Extinction=15)
        for stat in ('Pow Sta Wis', 'Con Spl Sta', 'Spl Crt Wis', 'Crt Con Pow')[i].split():
            cost[stat + '_Meteorite_Fragment'] = 50
        require(row['ResultItem'] == name and materials(row) == cost and cost.keys() <= known, f'reform {name}')
        require(row.get('CardsAllowed', True) and not row.get('ClearSlots', False), f'cannot carry enchants: {name}')
        gear[name] = 480349+i
    found = {row['AegisName']: row for row in body('db/re/item_db_equip.yml') if row['AegisName'] in gear}
    for name, iid in gear.items():
        row = found[name]
        require(row['Id'] == iid and row['Type'] == 'Armor' and row['Slots'] == 1 and row['EquipLevelMin'] == 250, name)
    return gear


def enchants(gear, known):
    groups = indexed(body('db/re/item_enchant.yml'), 'Id')
    count = 0

    def paid(row, price, cost):
        require(row['Price'] == price and materials(row) == cost and cost.keys() <= known, f'enchant {gid}: {row}')

    for gid in (*range(117, 125), 142):
        group = groups[gid]
        ring = gid == 142
        if ring:
            names = ['Signet_Of_' + s for s in SEASONS]
        else:
            season = SEASONS[(gid-117)//2]
            names = [('Season_Hood_' if gid % 2 else 'Circul_Of_Life_') + season]
        require(group['TargetItems'] == dict.fromkeys(names, True) and set(names) <= gear.keys(), f'targets {gid}')
        require(group['Reset']['Chance'] == 100000, f'reset chance {gid}')
        paid(group['Reset'], 500000, {'Energy_Of_Elemental': 1})
        order = [3, 2] if ring else [3, 2, 1]
        slots = indexed(group['Slots'], 'Slot')
        require([s['Slot'] for s in group['Order']] == order == list(slots), f'slot order {gid}')
        for n, slot in slots.items():
            require('Enchants' not in slot, f'unexpected random option {gid}/{n}')
            perfect = indexed(slot['PerfectEnchants'], 'Item')
            upgrades = indexed(slot.get('Upgrades', []), 'Enchant')
            if ring and n == 3:
                chains = [['Token_Of_Life']]
            elif ring:
                chains = [[f'Signet_Of_{stat}{k}' for k in range(1, 6)] for stat in STATS]
            else:
                kind = 'Magical' if season == 'Autumn' else 'Physical'
                family = {3: kind + '_Seed', 2: kind + '_Fruit', 1: 'Life_of_' + season}[n]
                chain = [f'{family}_{k}' for k in (1, 5, 10)]
                if gid % 2 == 0:
                    chain += [kind + '_Leaf_5', kind + '_Flower_5'] if n == 3 else [family + '_15', family + '_20']
                chains = [chain]
            for chain in chains:
                for k, stone in enumerate(chain):
                    affix = etc[stone]
                    require(affix['Type'] == 'Card' and affix['SubType'] == 'Enchant' and affix.get('Script'), stone)
                    row = perfect.pop(stone) if k == 0 else upgrades.pop(chain[k-1])
                    require(k == 0 or row['Upgrade'] == stone, f'upgrade {gid}/{n}: {stone}')
                    if ring and n == 3:
                        paid(row, 1000000, dict(Circul_Of_Life=5, Fruit_Of_Birth=5, Fruit_Of_Extinction=5))
                    elif ring:
                        cost = {'Energy_Of_Elemental': max(1, k)}
                        if k >= 2:
                            cost[stone[-4:-1] + '_Meteorite_Fragment'] = (10, 15, 25)[k-2]
                        paid(row, (500000, 1000000, 1500000, 2000000, 3000000)[k], cost)
                    else:
                        cost = {'Energy_Of_' + season: (4-n, 2, 3, 5, 8)[k]}
                        if k >= 3:
                            cost[('Fruit_Of_Extinction', 'Fruit_Of_Birth', 'Circul_Of_Life')[n-1]] = 5*(k-2)
                        paid(row, (250000-50000*n)*(k+1) if k < 3 else 750000*(k-2), cost)
                    count += 1
            require(not perfect and not upgrades, f'extra options {gid}/{n}')
    return count


if __name__ == '__main__':
    npc, quest = script(CUSTOM), script(QUEST)
    (ROOT / CUSTOM).read_text(encoding='utf-8').encode('gbk')
    check_hooks(npc, quest)
    etc = indexed(body('db/re/item_db_etc.yml'), 'AegisName')
    items = {row['Id']: name for name, row in etc.items()}
    known = sources(quest)
    total = trades(npc, known)
    targets = equipment(known)
    options = enchants(targets, known)
    print(f'OK (offline): t_garden (141,111), hooks/GBK/access, 23 quests, {total} sourced recipes, '
          f'{len(targets)} targets, IDs 117-124 + 142, {options} paid options/upgrades, 9 guaranteed resets')
