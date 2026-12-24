#!/usr/bin/env python3
"""@czinstance, instance_guide.json, the engine hooks and the four entrances with a daily order."""
import json
from pathlib import Path
import re
from types import SimpleNamespace as Rule
import unittest

ROOT = Path(__file__).resolve().parents[2]


def read(path):
    return (ROOT / path).read_text(encoding='utf-8')


def source(path):
    return re.sub(r'//[^\n]*|/\*.*?\*/', '', read(path), flags=re.S)


def block(text, marker):
    return ' '.join(text.split(marker, 1)[1].split('\n}', 1)[0].split())


def npc(text, name):
    return block(text, '\tscript\t' + name + '\t')


ADVENTURE = source('npc/custom/cz/cz_adventure.txt')
OPENED, COMMAND = npc(ADVENTURE, 'cz_instance_check').split('OnCheck:')
INIT = OPENED.split('OnOpened:')[0]
CHECK, ROW = COMMAND.split('S_Check:')
CLEAR = npc(source('npc/custom/cz/cz_functions.txt'), 'F_CzDayClear')
BOARD = source('npc/custom/cz/cz_board.txt')
STATUS, KIND = (npc(BOARD, name) for name in ('F_CzOrderStatus', 'F_CzDayKind'))
RULES = [Rule(script='PoringVillage', entrance='prt_fild05,145,235', levels=(30, 60), cooldown=12417),
         Rule(script='SaraMemory', entrance='dali,139,118', levels=(99, 0), cooldown=15002),
         Rule(script='GhostPalace', entrance='dali02,43,129', levels=(120, 0), cooldown=1261),
         Rule(script='OldGlastHeim', entrance='glast_01,204,273', levels=(130, 0), cooldown=12317)]
GUIDE = {d['id']: d for d in json.loads(read('tools/cz-qol/instance_guide.json'))}
CONNECTED = {i for i, d in GUIDE.items() if d['friends']}
BOOKS = {d.script: source(f'npc/re/instances/{d.script}.txt') for d in RULES}
PORING, SARA, GHOST, GLAST = (BOOKS[name] for name in ('PoringVillage', 'SaraMemory', 'GhostPalace', 'OldGlastHeim'))
SCRIPT = source('src/map/script.cpp')
INSTANCE = source('src/map/cz_instance.inc')
QUEST = source('src/map/quest.cpp')


class InstanceGuide(unittest.TestCase):
    def ordered(self, text, *steps):
        start = 0
        for step in steps:
            pos = text.find(step, start)
            self.assertNotEqual(pos, -1, f'missing or out of order: {step}')
            start = pos + len(step)

    def test_bound_to_self_without_arguments(self):
        self.assertEqual(INIT.count('bindatcmd "czinstance", strnpcinfo(3) + "::OnCheck", 0, 100;'), 1)
        self.assertRegex(CHECK, r'^\s*if \(charat\(\.@atcmd_command\$, 0\) != "@"\) end; '
                         r'if \(\.@atcmd_numparameters\) \{ dispbottom "[^"]*"; end; \}')
        self.assertNotIn('atcmd_parameters', COMMAND)
        for output in re.findall(r'dispbottom ([^;]+);', re.sub(r'"[^"]*"', '""', COMMAND)):
            self.assertNotIn(',', re.sub(r'\([^()]*\)', '', output))  # no explicit output target
        self.assertNotRegex(COMMAND, r'(?:getcharid|isbegin_quest|is_party_leader)\([^)]*,|PLAYTIME\s*,')

    def test_four_rows_match_entrances_and_clear_ids(self):
        rows = re.findall(r'callsub S_Check, "([^"]+)", (\d+), (\d+), (\d+), ([^;]+);', CHECK)
        self.assertEqual([(*d.levels, d.cooldown) for d in RULES],
                         [(30, 60, 12417), (99, 0, 15002), (120, 0, 1261), (130, 0, 12317)])
        self.assertEqual([tuple(map(int, r[1:4])) for r in rows], [(*d.levels, d.cooldown) for d in RULES])
        names = CLEAR.split('setarray .@name$[1], ', 1)[1].split(';', 1)[0]
        self.assertEqual([r[0] for r in rows], re.findall(r'"([^"]+)"', names))
        for row, hint, rule in zip(rows, ('.@emily$', '.@leon$', '仅队长', '.@hugin$'), RULES):
            self.assertIn(hint, row[4])
            entry = block(BOOKS[rule.script], rule.entrance + ',')
            self.assertIn(f'if (BaseLevel < {rule.levels[0]})', entry)
            self.assertIn(f'checkquest({rule.cooldown},PLAYTIME)', entry)
        self.ordered(ROW, '.@min = getarg(1);', '.@max = getarg(2);', '.@time = checkquest(getarg(3), PLAYTIME);',
                     'if (BaseLevel < .@min)', '(.@min - BaseLevel)', 'if (.@max && BaseLevel > .@max)',
                     'dispbottom', 'getarg(0)', '.@level$', '.@cd$', 'getarg(4)')

    def test_prerequisites_and_party_gates(self):
        for entry, var, qid in ((npc(PORING, 'Emily#0'), 'emily', 12416), (npc(GLAST, 'Hugin'), 'hugin', 12316)):
            self.assertIn(f'.@{var}$ = isbegin_quest({qid}) == 0 ?', CHECK)
            self.ordered(entry, f'if (isbegin_quest({qid}) == 0)', f'setquest {qid};', f'completequest {qid};', 'instance_create(')
        self.ordered(npc(PORING, 'Emily#0'), 'if (BaseLevel > 60)', 'close;', 'if (isbegin_quest(12418) == 0) setquest 12418;',
                     'if (getcharid(1) < 1)', 'close;', 'if (is_party_leader()) .@menu$[0]', 'instance_create(')
        self.ordered(npc(GLAST, 'Hugin'), 'if (!instance_check_party(.@party_id))', 'close;',
                     'if (is_party_leader() == true) .@menu$', 'if (isbegin_quest(12318) == 0) setquest 12318;', 'instance_create(')
        self.assertIn('if (!script_hasdata(st, 3)) amount = 1;', block(SCRIPT, 'BUILDIN_FUNC(instance_check_party)'))
        self.assertIn('script_pushint(st, i + (i < 1));', block(SCRIPT, 'BUILDIN_FUNC(isbegin_quest)'))

    def test_playtime_absent_active_completed_expired(self):
        self.assertIn('quest_check(sd, script_getnum(st, 2), type)', block(SCRIPT, 'BUILDIN_FUNC(checkquest)'))
        check = block(QUEST, 'int32 quest_check(')
        self.ordered(check, 'if (i == sd->num_quests) return -1;', 'case PLAYTIME:',
                     'sd->quest_log[i].time < (uint32)time(nullptr) ? 2 : sd->quest_log[i].state == Q_COMPLETE ? 1 : 0')
        self.assertRegex(ROW, r'if \(\.@time == -1\) \.@cd\$ = "无冷却记录"; else if \(\.@time == 2\) '
                         r'\.@cd\$ = "已到期[^";]*入口[^";]*"; else \.@cd\$ = "冷却中";')
        for text, name, qid in ((PORING, 'Emily#0', 12417), (GLAST, 'Hugin', 12317),
                                (GHOST, 'Unpleasant Royal Guard#', 1261), (GHOST, 'Interdimensional Device#dk', 1261)):
            self.ordered(npc(text, name), f'switch( checkquest({qid},PLAYTIME) ) {{ case -1:',
                         'case 0: case 1:', 'close; case 2:', f'erasequest {qid}; close;')

    def test_next_server_four_not_four_hours_elapsed(self):
        # Read only the static Renewal rows; don't invoke the generator's wider inventory check.
        quests = read('db/re/quest_db.yml')
        for rule in RULES:
            row = quests.split(f'  - Id: {rule.cooldown}\n', 1)[1].split('\n  - Id:', 1)[0]
            self.assertRegex(row, r'(?m)^    TimeLimit: 4h$')
        self.ordered(QUEST, 'if (time.find("+") != std::string::npos)', 'solve_time(', 'else {',
                     'split_exact_quest_time(', 'quest->time_at = true;')
        # At exactly 04:00 a new timer rolls over; an existing one expires only on strict < above.
        self.ordered(block(QUEST, 'static time_t quest_time('), 'else if (qi->time_at)', 'localtime(&t)',
                     'time_today = lt->tm_hour * 3600 + lt->tm_min * 60 + lt->tm_sec;',
                     'day_shift = 0;', 'if (time_today >= (qi->time % 86400)) day_shift = 1;',
                     't + (day_shift * 86400) + qi->time - time_today')
        self.assertIn('sd->quest_log[n].time = (uint32)quest_time(qi);', block(QUEST, 'int32 quest_add('))

    def test_cooldown_only_on_successful_entry(self):
        for d in RULES:
            with self.subTest(dungeon=d.script):
                text = ' '.join(BOOKS[d.script].split())
                switch = re.search(r'switch\(\s*instance_enter\(\.@md_name\$\)\s*\) \{ ([^{}]+)\}', text)[1]
                cases = dict(re.findall(r'case (IE_\w+): (.*?)(?=case |$)', switch))
                self.assertEqual(set(cases), {'IE_OTHER', 'IE_NOINSTANCE', 'IE_NOMEMBER', 'IE_OK'})
                for error in ('IE_OTHER', 'IE_NOINSTANCE', 'IE_NOMEMBER'):
                    self.assertRegex(cases[error], r'(?:close|end);\s*$')
                self.assertEqual(len(re.findall(rf'\bsetquest\s*\(?\s*{d.cooldown}\b', text)), 1)
                self.assertIn(f'setquest {d.cooldown}; end;', cases['IE_OK'])

    def test_single_daily_credit_only_at_four_settlements(self):
        self.assertIn('if (cz_day_instance && cz_day_instance == gettime(DT_YYYYMMDD) && !cz_day_hits) { cz_day_hits = 1;', CLEAR)
        self.assertIn('.@name$[getarg(0)]', CLEAR)
        for n, (script, name, before, after) in enumerate((
                (PORING, '#gift', 'getitem 23302,1;', 'warp "prt_fild05",149,238;'),
                (SARA, '#sara_warp07', 'set saramemory, saramemory + 1;', '} warp "dali",134,111;'),
                (GHOST, 'Way out of Palace', 'getitem 6672,2; }', 'warp "dali02",46,129;'),
                (GLAST, 'Hugin#21', 'getitem 6608,1; }', 'next;')), 1):
            with self.subTest(npc=name):
                self.assertEqual(script.count('"F_CzDayClear"'), 1)
                self.assertIn(f'{before} if (cz_day_instance) callfunc "F_CzDayClear", {n}; {after}', npc(script, name))

    def test_ghost_leader_only_for_creation_and_entry(self):
        for name, action in (('Unpleasant Royal Guard#', 'instance_create('), ('Interdimensional Device#dk', 'instance_enter(')):
            self.ordered(npc(GHOST, name), 'if (BaseLevel < 120)', 'close;', '.@party_id = getcharid(1);',
                         'if (is_party_leader() == false || .@party_id < 1) {', 'close; }', action)

    def test_sara_leon_progress_and_exit_only_from_one_or_four(self):
        leon = npc(SARA, 'Adventurer Leon')
        for start in (1, 4):
            self.assertIn(f'set saramemory,{start}; setquest 15003;', leon)
            self.ordered(leon, f'if (saramemory == {start + 1})', 'set saramemory,3; erasequest 15003;')
        self.ordered(CHECK, 'if (saramemory == 1 || saramemory == 4) .@leon$ =', '139,118',
                     'else if (saramemory == 2 || saramemory == 5) .@leon$ =', '报告', 'else .@leon$ =', '130,107')
        self.ordered(npc(SARA, 'Dimensional Device#sara'),
                     'if ((saramemory < 1) || (saramemory == 2) || (saramemory == 3) || (saramemory == 5))',
                     'close;', 'set .@ins_sara_time,checkquest(15002,PLAYTIME); if (.@ins_sara_time == -1)',
                     'if (!.@party_id)', 'close;', 'instance_enter(', 'else if (.@ins_sara_time == 0 || .@ins_sara_time == 1)',
                     'close; } else { erasequest 15002;')
        self.assertIn('OnTouch: if (saramemory == 1 || saramemory == 4) { set saramemory, saramemory + 1; '
                      'if (cz_day_instance) callfunc "F_CzDayClear", 2; } warp', npc(SARA, '#sara_warp07'))

    def test_sara_member_keeps_empty_creation_slot(self):
        device = npc(SARA, 'Dimensional Device#sara')
        leader, member = re.search(r'if \(is_party_leader\(\) == true\) set \.@menu\$, "([^"]+)"; '
                                   r'else set \.@menu\$, "([^"]+)";', device).groups()
        slots = leader.split(':')
        self.assertTrue(len(slots) == 3 and all(slots))
        self.assertEqual(member.split(':'), ['', *slots[1:]])
        self.ordered(device, 'switch(select(.@menu$)) { case 1:', 'instance_create(', 'close; case 2:', 'instance_enter(')
        self.assertIn("while( *str == ':' ) { ++str; ++(*total); }", block(SCRIPT, 'static int32 menu_countoptions('))
        self.ordered(block(SCRIPT, 'BUILDIN_FUNC(select)'), 'menu_countoptions(text, sd->npc_menu, &menu)', 'script_pushint(st, menu);')

    def test_glast_first_reward_before_second_floor_then_hugin(self):
        self.ordered(npc(GLAST, 'Varmundt#2'), "if ('step < 6) end;", 'if (checkweight(6607,1, 6608,1) == 0)', 'close;',
                     'if (checkquest(12318,HUNTING) != 2)', 'close3; } erasequest 12318;',
                     'if (isbegin_quest(12319) == 0) setquest 12319;', 'getitem 6607,1; getitem 6608,1;')
        self.ordered(npc(GLAST, '#2F Entrance'), 'if (checkquest(12318,HUNTING) == 2)',
                     "warp 'map_name$[0],156,256; end; } warp 'map_name$[1],150,46;")
        self.ordered(npc(GLAST, '#ghmemorialmob07'), 'OnStart:',
                     'monster \'map_name$[1],158,255,"阿姆达莱斯",2476,1,instance_npcname("#ghmemorialmob07") + "::OnMyMobDead";',
                     'OnMyMobDead:', 'enablenpc instance_npcname("Hugin#21");')
        self.ordered(npc(GLAST, 'Hugin#21'), "if ('step != 9) end;", 'if (checkquest(12319,HUNTING) == 2) {',
                     'if (checkweight(6607,5, 6608,5) == 0)', 'close;', 'erasequest 12319; setquest 12322;',
                     'if (isbegin_quest(12321) == 0) { setquest 12321; completequest 12321;', 'getitem 6607,5; getitem 6608,5;',
                     'else { getitem 6607,1; getitem 6608,1; }', 'callfunc "F_CzDayClear", 4;', "warp 'map_name$[1],158,244; end; }")


    # --- friends mode ---

    def test_guide_lists_every_instance_once(self):
        zh = json.loads(read('tools/cz-i18n/data/instance_zh.json'))
        names = dict(re.findall(r'(?m)^  - Id: (\d+)\n    Name: (.*)$', read('db/re/instance_db.yml')))
        self.assertEqual({int(i): zh[name] for i, name in names.items()},
                         {i: d['name'] for i, d in GUIDE.items()})
        for i, d in GUIDE.items():
            with self.subTest(id=i):
                self.assertTrue(d['friends'] or d['reason'])
                self.assertTrue(d['open'] or not d['friends'])
                self.assertIn('tip' if d['kind'] == '机关' else 'kind', d)

    def test_open_means_a_loaded_script_creates_it(self):
        names = {name: int(i) for i, name in re.findall(r'(?m)^  - Id: (\d+)\n    Name: (.*)$', read('db/re/instance_db.yml'))}
        loaded = set(re.findall(r'(?m)^npc:\s*(\S+)', ''.join(
            path.read_text(encoding='utf-8') for folder in ('npc', 'npc/re') for path in (ROOT / folder).glob('scripts_*.conf'))))
        created = set()
        for path in loaded:
            text = re.sub(r'//[^\n]*', '', (ROOT / path).read_text(encoding='utf-8', errors='replace'))
            if 'instance_create' not in text:
                continue
            self.assertNotRegex(text, r'instance_check_party\([^,()]*(?:\([^()]*\))?,\s*(?:[2-9]|1\d)', path)  # one player may open it
            created |= {names[n] for n in re.findall(r'"([^"\n]+)"', text) if n in names}
        self.assertEqual({i for i, d in GUIDE.items() if d['open'] and i < 900}, created - {900, 901})

    def test_entrances_and_cooldowns_exist(self):
        spots = set()
        for path in (ROOT / 'npc').rglob('*.txt'):
            if 'pre-re' not in path.parts:
                spots |= set(re.findall(r'(?m)^(\w+),(\d+),(\d+),\d+\t(?:script|duplicate)', path.read_text(encoding='utf-8', errors='replace')))
        limits = dict(re.findall(r'(?m)^  - Id: (\d+)\n(?:    .*\n)*?    TimeLimit: (.*)$', read('db/re/quest_db.yml')))
        for i, d in GUIDE.items():
            for e in d.get('entrances', ()):
                self.assertIn((e['map'], str(e['x']), str(e['y'])), spots, d['name'])
            if d.get('cooldown'):
                self.assertIn(str(d['cooldown']['quest']), limits, d['name'])
            if d['open'] and i < 900:
                self.assertTrue(d['entrances'] and d['party']['min'] == 1)

    def test_engine_connects_exactly_the_marked_ones(self):
        excluded = {int(i) for i in re.search(r'excluded\[\] = \{([^}]*)\}', INSTANCE)[1].split(',')}
        self.assertEqual(excluded, {i for i, d in GUIDE.items() if not d['friends'] and d['kind'] != '未开放'})
        self.assertFalse(excluded & CONNECTED)
        self.assertIn('cz_instance::ask(st->rid, instance_id);', block(SCRIPT, 'BUILDIN_FUNC(instance_create)'))
        self.assertIn('"cz_instance_check::OnOpened"', INSTANCE)
        self.ordered(OPENED, 'OnOpened:', 'instance_id(IM_PARTY)', 'S_Choose:', 'select("亲友模式:原难度")')
        self.ordered(source('src/map/mob.cpp'), 'status_calc_mob(md, SCO_FIRST);\n	cz_instance::on_spawn(*md);',
                     'status_calc_mob(md,SCO_FIRST);\n	cz_instance::on_recalc(*md);')
        damage = source('src/map/status.cpp').split('int32 status_damage(', 1)[1]
        self.ordered(damage, 'cz_instance::on_contact(', 'if ((uint32)hp >= status->hp)')
        self.assertIn('(flag & (BF_WEAPONMASK | BF_SKILLMASK)) == (BF_WEAPON | BF_NORMAL))\n		damage = cz_instance::normal_damage(',
                      source('src/map/battle.cpp'))

    def test_no_script_keeps_its_own_difficulty(self):
        for path in (ROOT / 'npc').rglob('*.txt'):
            text = path.read_text(encoding='utf-8', errors='replace')
            for old in ('F_CzInstanceMode', 'cz_instance_legacy_members', 'cz_instance_scale'):
                self.assertNotIn(old, text, path)

    def test_displayed_rates_match_the_engine(self):
        actual = re.findall(r'case (\d+): return \{(\d+), (\d+)\};', source('src/map/cz_instance.hpp'))
        self.assertEqual(actual, [('1', '55', '75'), ('2', '70', '85'), ('3', '85', '95')])
        self.assertEqual(re.findall(r'(\d+) 人：血量 (\d+)%，攻击 (\d+)%', OPENED), actual)

    def test_cooling_list_matches_the_guide(self):
        def values(name):
            return [v for row in re.findall(rf'setarray \.{name}\[\d+\], ([^;]+);', INIT) for v in row.split(', ')]
        listed = dict(zip(map(int, values('quest')), (n.strip('"') for n in values(r'name\$'))))
        rules = {rule.cooldown for rule in RULES}
        guide = {}
        for d in GUIDE.values():
            if d.get('cooldown') and d['cooldown']['quest'] not in rules:
                guide.setdefault(d['cooldown']['quest'], d['name'])
        self.assertEqual(listed, guide)
        for n, size in (('quest', 16), (r'name\$', 8)):
            starts = [int(v) for v in re.findall(rf'setarray \.{n}\[(\d+)\]', INIT)]
            self.assertEqual(starts, list(range(0, len(listed), size)))

    def test_solo_help_only_in_friends_mode(self):
        villa = source('npc/re/instances/VillaofDeception.txt')
        self.ordered(npc(villa, '#sw_timer'), 'if (cz_instance_people() == 1)', "setarray 'sw[0], 1, 1;", 'initnpctimer;')
        seal = npc(source('npc/instances/SealedShrine.txt'), 'Magical Seal#SS')
        self.ordered(seal, '.@people = cz_instance_people();', '.@people >= 1 && .@people <= 3', 'if (!.@few)', 'setquest 3041;')


if __name__ == '__main__':
    unittest.main()
