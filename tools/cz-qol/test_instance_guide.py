#!/usr/bin/env python3
"""Offline source contracts for @czinstance, the four entrances and their clear points."""
import re
import unittest

from instance_rules import DUNGEONS, read


def source(path):
    return re.sub(r'//[^\n]*|/\*.*?\*/', '', read(path), flags=re.S)


def block(text, marker):
    return ' '.join(text.split(marker, 1)[1].split('\n}', 1)[0].split())


def npc(text, name):
    return block(text, '\tscript\t' + name + '\t')


ADVENTURE = source('npc/custom/cz/cz_adventure.txt')
MODE = npc(ADVENTURE, 'F_CzInstanceMode')
INIT, COMMAND = npc(ADVENTURE, 'cz_instance_check').split('OnCheck:')
CHECK, ROW = COMMAND.split('S_Check:')
CLEAR = npc(source('npc/custom/cz/cz_functions.txt'), 'F_CzDayClear')
BOARD = source('npc/custom/cz/cz_board.txt')
STATUS, KIND = (npc(BOARD, name) for name in ('F_CzOrderStatus', 'F_CzDayKind'))
RULES = [d for d in DUNGEONS if d.stages]  # exclude audit-only routes
BOOKS = {d.script: source(f'npc/re/instances/{d.script}.txt') for d in RULES}
PORING, SARA, GHOST, GLAST = (BOOKS[name] for name in ('PoringVillage', 'SaraMemory', 'GhostPalace', 'OldGlastHeim'))
SCRIPT = source('src/map/script.cpp')
INSTANCE = source('src/map/instance.cpp')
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
        self.ordered(CHECK, '.@party = getcharid(1);', '.@role$ = !.@party ?', 'is_party_leader() ?',
                     'getbattleflag("feature.cz_instance_friends") == 1', '+ BaseLevel +', '+ .@role$ +', '+ .@switch$')

    def test_read_only_report_and_order_helpers(self):
        # Inspect writes and known side effects, not a closed list of permitted queries.
        report = COMMAND + STATUS + KIND
        code = re.sub(r'"[^"]*"', '""', report)
        writes = re.findall(r"([.@#$']*\w+\$?)(?:\[[^\]]+\])?\s*(?:[-+*/%|&^]?=(?!=)|\+\+|--)", code)
        writes += re.findall(r"\b(?:set|setarray|copyarray|cleararray)\s+([.@#$']*\w+\$?)", code)
        self.assertTrue(writes and all(name.startswith('.@') for name in writes), writes)
        self.assertNotRegex(code, r'\b(?:attachrid|detachrid|addrid|setd|query_sql|atcommand|donpcevent|announce|'
                            r'mapannounce|partyannounce|warp|getitem|delitem|getexp|setquest|erasequest|changequest|'
                            r'completequest|instance_create|instance_enter|instance_destroy|cz_instance_mode|'
                            r'cz_instance_legacy_members|select|input|sleep2?)\b')
        self.assertNotRegex(report, r'F_Cz(?:DayClear|DayReset|DayLife|DailyLeft|DailyUse|Give)\b')
        self.assertIn('+ callfunc("F_CzOrderStatus");', CHECK)
        self.ordered(STATUS, '.@day = gettime(DT_YYYYMMDD);', 'if (#cz_board_paid >= .@day) return',
                     '.@kind = callfunc("F_CzDayKind", .@day);', 'if (!.@kind) return',
                     'setarray .@need[1], 12, 3, 1;', 'cz_day_hits >= .@need[.@kind]')
        self.assertIn('if (cz_day_instance == .@today) return 3;', KIND)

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
                extra = ', 1' if d.script == 'OldGlastHeim' else ''
                self.ordered(text, 'instance_create(', f'callfunc "F_CzInstanceMode", .@instance{extra};', 'instance_enter(')

    def test_leader_original_one_friends_two_lock_on_choice_or_entry(self):
        self.ordered(MODE, '.@id = getarg(0);', 'if (!cz_instance_mode(.@id)) return;',
                     '.@choice = select("原难度:亲友模式");', 'if (!cz_instance_mode(.@id, .@choice))', 'else if (.@choice == 2)')
        self.ordered(block(SCRIPT, 'BUILDIN_FUNC(cz_instance_mode)'), 'if (!script_hasdata(st, 3))',
                     'cz_instance::can_select(*sd, instance_id)', 'choice = script_getnum(st, 3);',
                     '(choice == 1 || choice == 2) && cz_instance::select_friends(*sd, instance_id, choice == 2)')
        self.ordered(block(INSTANCE, 'bool can_select('), 'battle_get_value("feature.cz_instance_friends") != 1',
                     'data->difficulty_locked || data->owner_id != leader.status.party_id', 'rule_for(*data, true)',
                     'party->instance_id != instance_id', '&& party->party.member[i].leader;')
        self.ordered(block(INSTANCE, 'bool select_friends('), 'if (!can_select(leader, instance_id)) return false;',
                     'if (friends) data->friends = std::make_shared<Run>();', 'data->difficulty_locked = true;')
        self.assertIn('data.difficulty_locked = true; expire_legacy(sd);', block(INSTANCE, 'static void arrived('))
        self.assertRegex(INSTANCE, r'cz_instance::arrived\(\*idata, \*sd\);\s*return IE_OK;')

    def test_displayed_rates_match_stage_hp_and_normal_attacks(self):
        rates = block(source('src/map/cz_instance.hpp'), 'constexpr Rates rates(')
        actual = re.findall(r'case (\d+): return \{(\d+), (\d+)\};', rates)
        self.assertEqual(actual, [('1', '55', '75'), ('2', '70', '85'), ('3', '85', '95')])
        self.assertEqual(re.findall(r'(\d+) 人：(\d+)% / (\d+)%', MODE), actual)
        self.assertIn('default: return {100, 100};', rates)
        self.assertIn('4 人及以上：原值', MODE)
        self.ordered(block(INSTANCE, 'void on_spawn('), '!rule_for(*data)', 'spawn_stage(', 'run.stages.try_emplace(stage, 0)',
                     'if (first)', 'lock->second = count_members(*party, &run);', 'rates(lock->second)',
                     'scale(md.status.max_hp, rate.hp)', 'scale(md.status.hp, rate.hp)', 'run.damage.emplace(md.id, rate.damage)')
        self.ordered(block(INSTANCE, 'std::int64_t normal_damage('), 'data->friends->damage', 'percentages.find(md.id)',
                     'it == percentages.end() ? damage : scale(damage, it->second)')
        self.assertIn('if (sd && src->type == BL_MOB && !skill_id && !skill_lv && !d->isspdamage && '
                      '(flag & (BF_WEAPONMASK | BF_SKILLMASK)) == (BF_WEAPON | BF_NORMAL)) damage = cz_instance::normal_damage(',
                      ' '.join(source('src/map/battle.cpp').split()))
        self.assertIn('if (!data || data->friends || data->owner_id != sd.status.party_id) return 0;',
                      block(INSTANCE, 'unsigned legacy_members('))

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
        self.assertIn('(!rule.leader_only || party_isleader(&sd))', block(INSTANCE, 'static bool eligible('))
        self.assertIn('{18, "Ghost Palace", 120, 0, true, "", 0}', read('src/map/cz_instance_rules.inc'))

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

    def test_glast_full_route_only_not_unlocked_shortcut(self):
        self.ordered(npc(GLAST, 'Varmundt#0'), 'if (is_party_leader() == false)', 'close3;', 'if (isbegin_quest(12321) == 2)',
                     'select( "快速路线（原难度）", "完整剧情" ) == 1', "'mode = 2;", 'end; } }', "'mode = 1;")
        self.ordered(npc(GLAST, 'Heinrich#1'), "if ('mode == 2)", 'instance_npcname("#talkinstance2")', 'end; }',
                     'instance_npcname("#talkinstance1")')
        self.assertIn('instance_npcname("#ghmemorialmob01") + "::OnStart"', npc(GLAST, '#talkinstance1'))
        self.assertIn("'step = 4;", npc(GLAST, '#talkinstance2'))
        self.assertIn("{12, \"Old Glast Heim\", 130, 0, false, \"'mode\", 1}", read('src/map/cz_instance_rules.inc'))
        route = block(INSTANCE, 'static const Rule* rule_for(').replace('rule->', 'rule.')
        self.assertIn('if (mode != rule.native_mode && !(choosing && mode == 0)) return nullptr;', route)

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


if __name__ == '__main__':
    unittest.main()
