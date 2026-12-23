#!/usr/bin/env python3
"""Check the reviewed Renewal instance inventory. Default: C++ to stdout; --check never writes."""
import argparse
from dataclasses import asdict, dataclass
import json
from pathlib import Path
import re

import yaml

ROOT = Path(__file__).resolve().parents[2]
OUT = ROOT / 'src/map/cz_instance_rules.inc'


@dataclass(frozen=True)
class Dungeon:
    db_id: int
    name: str
    script: str
    entrance: str
    destination: tuple
    levels: tuple                       # inclusive, 0 = no scripted upper bound
    cooldown: int                       # set on IE_OK; 4h means next server 04:00, not +4h
    prerequisites: str
    progression: str
    exit: tuple
    stages: tuple                       # one tuple of actual spawn controllers per lock; empty = audit only
    guards: tuple
    leader_only: bool = False
    native_mode: tuple = ('', 0)
    party_min: int = 1
    time_limit: int = 3600
    idle_timeout: int = 300


DUNGEONS = (
    Dungeon(47, 'Poring Village', 'PoringVillage', 'prt_fild05,145,235', ('1@begi', 100, 22),
            (30, 60), 12417, 'Emily: contract 12416; first visit 12418. Party leader creates.',
            'One player can trigger all three waves; remaining mob thresholds 3/4/4, then bosses. '
            'Keep the blue column transformation; no separate mode selector.',
            ('prt_fild05', 149, 238), tuple((f'poring_village_{i}',) for i in range(1, 4)),
            ('if (BaseLevel > 60)', 'if (isbegin_quest(12416) == 0)', 'completequest 12416;',
             'setquest 12418;', 'if (getcharid(1) < 1)', 'transform 1629,60000;',
             '"MD_KING_PORING"', 'instance_id(IM_PARTY)')),
    Dungeon(14, "Sara's Memories", 'SaraMemory', 'dali,139,118', ('1@sara', 250, 155),
            (99, 0), 15002, 'Leon 15003; saramemory normally 1 or 4; rejects <1, 2, 3, 5.',
            'Leader advances dialogue; waves 58/16/45/43, eight guards and Irene; no second player gate.',
            ('dali', 134, 111), tuple((f'#MobsSara0{i}',) for i in range(1, 5)) +
            (('#BossSara01',), ('#BossSara02',)),
            ('setquest 15003;', 'if ((saramemory < 1) || (saramemory == 2) || (saramemory == 3) || (saramemory == 5))',
             'if (!.@party_id)', 'if (.@ins_sara_time == -1)',
             'if (saramemory == 1 || saramemory == 4) { set saramemory, saramemory + 1;'
             ' if (cz_day_instance) callfunc "F_CzDayClear", 2; }',
             *(f"set 'Sara_Mobs,{n};" for n in (58, 16, 45, 43, 8)))),
    Dungeon(18, 'Ghost Palace', 'GhostPalace', 'dali02,40,134', ('1@spa', 42, 196),
            (120, 0), 1261, 'Guard at dali02,43,129 creates; both creation and entry require the party leader.',
            'Leader only, not IM_CHAR. Five floors on one map; retain double spawn, overlapping '
            'controllers 3/4 and scripted execution of 2961.', ('dali02', 46, 129),
            (('#gp_control_1',), ('#gp_control_2',), ('#gp_control_3', '#gp_control_4'),
             ('#gp_control_5',), ('#gp_control_6',)),
            ('dali02,43,129,5', 'instance_create("Ghost Palace")', "'bool_double_spawn = 1;",
             '"::OnMyMobDead4"', 'completequest 1263;'), leader_only=True),
    Dungeon(12, 'Old Glast Heim', 'OldGlastHeim', 'glast_01,204,273', ('1@gl_k', 150, 20),
            (130, 0), 12317, 'Hugin 12316; instance_check_party defaults to one, despite dialogue. Hunt 12318.',
            'Leader rescue steps; first-floor reward before 2@gl_k, commanders then Amdarais. '
            "Only 'mode=1; 12321 unlocks fast 'mode=2 (skip three sectors, different commander odds, no treasure).",
            ('glast_01', 204, 270), tuple((f'#ghmemorialmob0{i}',) for i in range(1, 7)) +
            (('#ghmemorialmob07', '#ghmemorialmob08'),),
            ('completequest 12316;', 'if (!instance_check_party(.@party_id))', 'setquest 12318;',
             'if (isbegin_quest(12321) == 2)', "'mode = 1;", "'mode = 2;", "'mode = 0;",
             'if (checkquest(12318,HUNTING) == 2)', "warp 'map_name$[1],150,46;",
             '"阿姆达莱斯",2476,1,instance_npcname("#ghmemorialmob07") + "::OnMyMobDead";'),
            native_mode=("'mode", 1)),
    Dungeon(73, 'Villa of Deception Advanced', 'VillaofDeception', 'wolfvill,79,260', ('1@advs', 111, 19),
            (200, 0), 12522, 'ep18_main >= 57; leader consumes 1000471 on creation. 12521 on entry. '
            'Not shared-map normal ID 72 (170+).',
            'Audit only: pre-entry spawn, two distant switches within 3s (no explicit distinct-player check), '
            'leader boss gates, 80/70/80 kills, RELIEVE 10, scripted HP/SP traps. No scaling or bypass.',
            ('wolfvill', 77, 258), (),
            ('if (ep18_main < 57)', 'if (countitem(1000471) < 1)', 'delitem 1000471,1;',
             'instance_create(.@md_name_hard$)', '.@enter_to$ = .@md_name_hard$;', 'setquest 12521;',
             "'advs_difficult = 1;", "'monster_relieve = 10;", "'monster_relieve = 9;",
             "'total_monster_step_1 = 80;", "'total_monster_step_2 = 70;", "'total_monster_step_3 = 80;",
             'instance_npcname("#advs_step_1") + "::OnStart"', 'OnTimer3000:',
             "if ('sw[0] != 1 || 'sw[1] != 1)", 'heal -((MaxHp*50)/100),0;', 'percentheal -10,0;'),
            native_mode=("'advs_difficult", 1)),
)


def read(path):
    return (ROOT / path).read_text(encoding='utf-8')


def check_script(d, text):
    # Ignore comments and whitespace, not just NPC dialogue or a claimed level in the header.
    code = re.sub(r'\s+', '', re.sub(r'//[^\n]*', '', text))
    target, x, y = d.exit
    required = (d.entrance + ',', f'"{d.name}"', 'is_party_leader()', 'instance_create(', 'instance_enter(',
                'case IE_OK:', f'checkquest({d.cooldown},PLAYTIME)', f'setquest {d.cooldown};',
                f'warp "{target}",{x},{y};', *d.guards)
    for needle in required:
        if re.sub(r'\s+', '', needle) not in code:
            raise ValueError(f'{d.script}: missing reviewed condition {needle}')
    minimum = f'if(BaseLevel<{d.levels[0]})'
    if code.count(minimum) != (2 if d.db_id in (14, 18, 73) else 1):
        raise ValueError(f'{d.script}: review creation and entry levels')
    if d.leader_only and code.count('if(is_party_leader()==false||.@party_id<1)') != 2:
        raise ValueError(f'{d.script}: changed leader-only check')
    if code.count('instance_check_party(') != int(d.db_id == 12) or re.search(
            r'(getmapusers|getareausers|getpartymember|getpartysize|getunits|getareaunits)\(', code):
        raise ValueError(f'{d.script}: review party or stage gates')
    for stage in d.stages:
        for npc in stage:
            if f'script{npc}' not in code or f'instance_npcname("{npc}")' not in code:
                raise ValueError(f'{d.script}: review controller {npc}')


def check_sources():
    def rows(filename):
        body = yaml.safe_load(read('db/re/' + filename))['Body']
        by_id = {row['Id']: row for row in body}
        if len(by_id) != len(body):
            raise ValueError(f'{filename}: duplicate ID')
        return by_id

    db, quests = rows('instance_db.yml'), rows('quest_db.yml')
    loaded = read('npc/re/scripts_athena.conf').splitlines()
    party_check = read('src/map/script.cpp').split('BUILDIN_FUNC(instance_check_party)', 1)[1].split('\n}', 1)[0]
    if not re.search(r'if\s*\(!script_hasdata\(st, 3\)\)\s*amount = 1;', party_check):
        raise ValueError('review instance_check_party default size')
    if db[72]['Name'] != 'Villa of Deception' or db[72]['Enter'] != db[73]['Enter']:
        raise ValueError('review Villa of Deception mode split')
    for d in DUNGEONS:
        row = db[d.db_id]
        entry = dict(zip(('Map', 'X', 'Y'), d.destination))
        if (row['Name'] != d.name or row['Enter'] != entry or
                row.get('AdditionalMaps', {}) != ({'2@gl_k': True} if d.db_id == 12 else {}) or
                row.get('TimeLimit', 3600) != d.time_limit or row.get('IdleTimeOut', 300) != d.idle_timeout or
                row.get('NoNpc', False) or quests[d.cooldown]['TimeLimit'] != '4h'):
            raise ValueError(f'{d.name}: review identity, maps, timers or quest reset')
        path = f'npc/re/instances/{d.script}.txt'
        if f'npc: {path}' not in loaded:
            raise ValueError(f'{path} not enabled')
        check_script(d, read(path))


def render():
    check_sources()
    lines = ['// Generated by tools/cz-qol/instance_rules.py; only reviewed combat routes.',
             'constexpr Rule rules[] = {']
    stages = ['constexpr Controller controllers[] = {']
    for d in DUNGEONS:
        if not d.stages:
            continue
        var, mode = d.native_mode
        low, high = d.levels
        lines.append(f'\t{{{d.db_id}, "{d.name}", {low}, {high}, {str(d.leader_only).lower()}, "{var}", {mode}}},')
        for phase, group in enumerate(d.stages, 1):
            for name in group:
                stages.append(f'\t{{{d.db_id}, {phase}, "{name}"}},')
    return '\n'.join([*lines, '};', '', *stages, '};', ''])


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument('--check', action='store_true')
    mode.add_argument('--write', action='store_true')
    mode.add_argument('--inventory', action='store_true', help='print all five reviewed entries, including audit-only')
    args = parser.parse_args()
    output = render()
    if args.check:
        if OUT.read_bytes() != output.encode('utf-8'):
            raise SystemExit('cz_instance_rules.inc differs; review before using --write')
    elif args.write:
        OUT.write_bytes(output.encode('utf-8'))
    elif args.inventory:
        print(json.dumps([asdict(d) for d in DUNGEONS], indent=2))
    else:
        print(output, end='')
