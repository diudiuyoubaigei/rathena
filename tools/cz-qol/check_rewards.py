#!/usr/bin/env python3
"""Offline checks for the Renewal point shop, login grant and native attendance mail."""
from datetime import datetime, timedelta
from pathlib import Path
import re
import json
import sys

import yaml

ROOT = Path(__file__).resolve().parents[2]
LOADER = getattr(yaml, 'CSafeLoader', yaml.SafeLoader)


def load(path):
    with (ROOT / path).open(encoding='utf-8') as stream:
        return yaml.load(stream, Loader=LOADER)


def check_grant():
    name = 'npc/custom/cz/cz_rewards.txt'
    script = (ROOT / name).read_text(encoding='utf-8')
    assert script.encode('gbk').decode('gbk') == script, 'login script must survive GBK conversion'
    config = (ROOT / 'npc/scripts_custom.conf').read_bytes().splitlines()
    assert config.count(('npc: ' + name).encode()) == 1, 'enable the login grant exactly once'
    constants = (ROOT / 'src/map/script_constants.hpp').read_text()
    assert 'export_parameter(CASHPOINT_VAR, SP_CASHPOINTS)' in constants
    assert 'export_constant(DT_YYYYMMDD)' in constants
    assert '#define CASHPOINT_VAR "#CASHPOINTS"' in (ROOT / 'src/map/pc.hpp').read_text()
    # Keep the login handler synchronous: account day guard before credit; no redemption or timer.
    body = ' '.join(re.sub(r'//[^\n]*', '', script).split())
    grant = ('OnPCLoginEvent: .@today = gettime(DT_YYYYMMDD); if (#cz_shop_day >= .@today) end; '
             '.@grant = min(40, 2147483647 - #CASHPOINTS); if (.@grant <= 0) end; '
             '#cz_shop_day = .@today; #CASHPOINTS += .@grant;')
    assert body.count('OnPCLoginEvent:') == 1 and grant in body, 'check account day guard, cap or grant'
    assert body.count('#CASHPOINTS') == 3 and body.count('#cz_shop_day') == 2
    assert not re.search(r'\b(?:addtimer|sleep2?|getitem|delitem|Zeny|OnTimer\w*)\b', body, re.I)


def check_shop():
    shop = load('db/item_cash.yml')
    assert shop['Header'] == {'Type': 'ITEM_CASH_DB', 'Version': 1}
    assert {'Path': 'db/import/item_cash.yml'} in shop['Footer']['Imports']
    assert [row['Tab'] for row in shop['Body']] == ['New', 'Hot', 'Consumables', 'Permanent']
    wanted = {row['Item'] for tab in shop['Body'] for row in tab['Items']}
    definitions = {}
    for kind in ('usable', 'equip'):
        for item in load(f'db/re/item_db_{kind}.yml')['Body']:
            if item['AegisName'] in wanted:
                definitions[item['AegisName']] = item
    assert definitions.keys() == wanted, 'missing Renewal item: ' + str(wanted - definitions.keys())
    seen, supplies, outfits = set(), set(), {}
    slots = {'Costume_Head_Top': 1024, 'Costume_Head_Mid': 2048, 'Costume_Head_Low': 4096, 'Costume_Garment': 8192}
    paired = {part for group in load('db/re/item_combos.yml')['Body'] for parts in group.get('Combos', []) for part in parts['Combo']}
    assert [len(t['Items']) for t in shop['Body']] == [8, 13, 4, 230]
    for tab in shop['Body']:
        assert tab['Items'], tab['Tab']
        for row in tab['Items']:
            name, price = row['Item'], row['Price']
            item = definitions[name]
            assert item['Id'] not in seen, 'repeated shop item: ' + name
            seen.add(item['Id'])
            assert type(price) is int and price > 0, name
            if tab['Tab'] == 'Permanent':
                assert item['Type'] == 'Armor' and item['View'] > 0 and len(item['Locations']) == 1, name
                slot, = item['Locations']
                assert slot in slots and item['Locations'][slot] is True, name
                assert item.get('EquipLevelMin', 0) <= 1 and price in (80,120,160,200), name
                assert name not in paired or item['Id'] in (20135,20136), 'not purely cosmetic: ' + name
                assert item.get('Trade', {}).get('NoSell') or item.get('Sell',item.get('Buy',0)//2) == 0, name
                assert not item.keys() & {'Jobs','Classes','Gender','EquipLevelMax'}, name
                outfits[item['Id']] = [slots[slot], item['View'], int(item.get('Trade', {}).get('NoStorage', False))]
                for key in ('Script', 'EquipScript', 'UnEquipScript', 'Defense', 'Attack', 'MagicAttack', 'Slots', 'Refineable'):
                    assert not item.get(key), (name, key)
            else:
                for key in ('NoTrade', 'NoSell', 'NoDrop', 'NoCart', 'NoMail', 'NoAuction', 'NoGuildStorage'):
                    assert item['Trade'].get(key) is True, (name, key)
                assert item['Type'] in ('Healing', 'Usable') and item['Script'] and price <= 40, name
                assert not item.get('Flags', {}).get('UniqueId'), 'purchase ACK must be per stack: ' + name
                supplies.add(item['Id'])
    assert len(seen) == 255 and len(supplies) == 25 and len(outfits) == 230
    assert len({(slot == 8192,view) for slot,view,_ in outfits.values()}) == 230
    assert {item for item in outfits if item in (20135,20136)} == {20135,20136}
    assert 'item_tmp.bound = BOUND_ACCOUNT;' in (ROOT/'src/map/cashshop.cpp').read_text()
    assert 'msg.type = MAIL_INBOX_ACCOUNT;' in (ROOT/'src/map/pc.cpp').read_text()
    preview = ROOT.parent / '.ro-mobile-build/touch-src/src/UI/Components/CashShop/Costumes.js'
    code = '// Generated by check_rewards.py --preview; no prices or availability. [location, View, noStorage]\nexport default ' + json.dumps(outfits,sort_keys=True,indent=None,separators=(',',':')).replace('],','],\n') + ';\n'
    if sys.argv[1:] == ['--preview']:
        preview.write_text(code,encoding='utf-8')
    elif preview.parent.is_dir():
        assert preview.read_text(encoding='utf-8') == code, 'refresh costume previews'
    assert 'npc: npc/other/CashShop_Functions.txt' in (ROOT / 'npc/re/scripts_main.conf').read_text()
    for name in ('item_cash', 'attendance', 'item_db'):
        path = ROOT / f'db/import/{name}.yml'
        if path.exists():
            rows = load(path).get('Body') or []
            if name == 'item_db':
                rows = [row for row in rows if row['Id'] in seen]
            assert not rows, 'review local reward overrides: ' + str(path)
    return supplies


def check_attendance(supplies):
    assert {'Path': 'db/re/attendance.yml', 'Mode': 'Renewal'} in load('db/attendance.yml')['Footer']['Imports']
    database = load('db/re/attendance.yml')
    assert database['Header'] == {'Type': 'ATTENDANCE_DB', 'Version': 1}
    periods = database['Body']
    assert len(periods) == 120 and periods[0]['Start'] == 20261215 and periods[-1]['End'] == 20361214
    previous = None
    for row in periods:
        start, end = (datetime.strptime(str(row[key]), '%Y%m%d').date() for key in ('Start', 'End'))
        assert previous is None or start == previous + timedelta(days=1), (previous, start)
        assert start.day == 15 and end.day == 14 and 27 <= (end - start).days <= 30, (start, end)
        rewards = row['Rewards']
        assert [reward['Day'] for reward in rewards] == list(range(1, 21)), start
        assert {reward['ItemId'] for reward in rewards} == {11501,11502,12516,12515,12211,12212,12215,12216,12208,12210} <= supplies, 'non-shop or missing reward at ' + str(start)
        for reward in rewards:
            assert type(reward['Amount']) is int and 1 <= reward['Amount'] <= 99, (start, reward)
        previous = end
    assert len({id(row['Rewards']) for row in periods}) == len(periods), 'use explicit lists, not YAML aliases'
    feature = (ROOT / 'conf/battle/feature.conf').read_text()
    assert re.search(r'^feature\.attendance:\s*(?:on|yes|true)\b', feature, re.M)
    players = next(group for group in load('conf/groups.yml')['Body'] if group['Id'] == 0)
    assert players['Permissions']['attendance'] is True
    print(f"OK: daily +40 account points (GBK), 255 goods / 230 costumes, {len(periods)} periods × 20 rewards "
          f"({periods[0]['Start']}–{periods[-1]['End']})")


if __name__ == '__main__':
    check_grant()
    check_attendance(check_shop())
