#!/usr/bin/env python3
"""Offline: compile the real stopwatch, ownership walk, HP hook and two builtins.
Synthetic map objects and timer slots; no server, database, packets or script VM.
"""
import os
from pathlib import Path
import subprocess
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[2]
MAP = ROOT / 'src/map'
NPC = (ROOT / 'npc/custom/cz/cz_adventure.txt').read_text(encoding='utf8')
PUBLIC, DESK = NPC.split('-\tscript\tcz_dummy\t', 1)[1].split('::cz_dummy_info\t', 1)
PERSONAL = DESK.split('L_Trial:', 1)[1].split('L_Status:', 1)[0]
SCRIPT = (MAP / 'script.cpp').read_text(encoding='utf8')


def section(text, start, end):
    begin = text.index(start)
    return text[begin:text.index(end, begin)]


STUBS = r'''
#include "cz_dummy.hpp"
#include <cassert>
#include <climits>
#include <cstdlib>
#include <map>
#include <string>
using int64 = int64_t; using int32 = int32_t; using uint32 = uint32_t;
enum Type { BL_PC,BL_MOB,BL_PET,BL_HOM,BL_MER,BL_ELEM,BL_SKILL };
struct block_list { Type type; int id; int m=7, x=169, y=170; bool prev=true; };
struct TBL_PC : block_list {
    struct { bool active=true, autotrade=false, warping=false; } state;
    struct { bool locked=false; bool frozen() const {return locked;} } checkpoint;
    int fd=1, npc_id=100, timer=0; bool dead=false, full=false;
    cz_dummy::Trial dummy_trial;
};
struct HP { uint32 hp=2000000000, sp=10, ap=0; };
struct TBL_MOB : block_list {
    HP status; int mob_id=21064,master_id=0;
    const char* npc_event="cz_dummy::OnDead";
};
struct Pet : block_list { TBL_PC* master; };
using TBL_PET=Pet; using TBL_HOM=Pet; using TBL_MER=Pet; using TBL_ELEM=Pet;
struct Group {int src_id;}; struct TBL_SKILL : block_list {Group* group;};
struct Desk : block_list {const char* exname="cz_dummy_info";};
Desk desk{{BL_PC,100}};
std::map<int,block_list*> units;
block_list* map_id2bl(int id){auto it=units.find(id);return it==units.end()?nullptr:it->second;}
#define BL_CAST(kind,p) ((p) && (p)->type==kind ? static_cast<T##kind*>(p) : nullptr)
TBL_PC* map_id2sd(int id){auto* b=map_id2bl(id);return BL_CAST(BL_PC,b);}
TBL_MOB* map_id2md(int id){auto* b=map_id2bl(id);return BL_CAST(BL_MOB,b);}
Desk* map_id2nd(int id){return desk.id==id?&desk:nullptr;}
int map_mapname2mapid(std::string name){assert(name=="prontera");return 7;}
int64 tick=0; int64 gettick(){return tick;}
bool session_isActive(int fd){return fd>0;}
bool pc_isdead(TBL_PC* p){return p->dead;}
void pc_deleventtimer(TBL_PC* p,std::string ev){assert(ev=="cz_dummy_info::OnSplit");p->timer=0;}
bool pc_addeventtimer(TBL_PC* p,int ms,std::string ev){
    assert(ms>0 && ev=="cz_dummy_info::OnSplit"); if(p->full)return false;
    assert(!p->timer); p->timer=ms;return true;
}
int party_calls=0;
void party_record_damage(block_list&, block_list&){++party_calls;}
struct State {int rid,oid=100; int64 a=0,b=0,ret=-99; std::map<std::string,int64> vars;};
#define BUILDIN_FUNC(f) int f(State* st)
#define SCRIPT_CMD_SUCCESS 1
void script_pushint(State* st,int v){st->ret=v;}
int64 script_getnum64(State* st,int n){return n==2?st->a:st->b;}
void setd_sub_num(State* st,void*,std::string key,int i,int64 v,void*){
    assert(key.substr(0,2)==".@");st->vars[key+std::to_string(i)]=v;
}
'''

CASES = r'''
int arm(TBL_PC& p,int64 kind=1,int64 gid=501){
    State s{p.id,100,kind,gid}; assert(cz_dummy_trial(&s)); return s.ret;
}
State report(TBL_PC& p,bool wake=false){
    State s{p.id,100,wake}; assert(cz_dummy_result(&s)); return s;
}
void totals(TBL_PC& p,int64 a,int64 b,int64 c){
    auto s=report(p); assert(s.vars[".@trial_damage0"]==a && s.vars[".@trial_damage1"]==b && s.vars[".@trial_damage2"]==c);
}
// Use the NPC's actual arithmetic, not a second implementation of the formulas.
void compare(int64 sum,int64 base,int64 sec,int64 expected,int64 expected_dps){
    int64 diff, dps;
    /* NPC_DELTA */
    assert(diff == expected && dps == expected_dps);
}
int main(){
    compare(20,19,10,1,1); // dividing the difference would give zero
    compare(29,30,30,-1,-1);
    compare(73,73,60,0,0);
    compare(135000000001LL,1,60,135000000000LL,2250000000LL);
    compare(1,135000000001LL,60,-135000000000LL,-2250000000LL);
    TBL_PC a{{BL_PC,1}}, b{{BL_PC,2}};
    TBL_MOB small{{BL_MOB,501}}, other{{BL_MOB,502}}, summon{{BL_MOB,503}};
    other.mob_id=21065; summon.mob_id=1002; summon.master_id=a.id;
    for(block_list* p: std::initializer_list<block_list*>{&a,&b,&small,&other,&summon}) units[p->id]=p;
    assert(report(a).ret==cz_dummy::Empty);
    assert(arm(a) && arm(b));
    assert(!arm(a,0) && !arm(a,4) && !arm(a,1,502) && !arm(a,1,501+(1LL<<32)));
    a.x+=4; assert(!arm(a)); a.x-=4;
    a.npc_id=0; assert(!arm(a)); a.npc_id=100;
    desk.exname="not_the_desk"; assert(!arm(a)); desk.exname="cz_dummy_info";
    a.checkpoint.locked=true; assert(!arm(a)); a.checkpoint.locked=false;
    a.dead=true; assert(!arm(a)); a.dead=false;
    a.m=6; assert(!arm(a)); a.m=7;
    strike(&a,other,99); strike(&a,small,0); strike(nullptr,small,8); strike(&a,small,5,4);
    assert(report(a).ret==cz_dummy::Waiting && party_calls==1);
    strike(&a,small,100);
    assert(a.timer==1 && !b.timer && report(a).ret==cz_dummy::Running);
    assert(report(a,true).ret==cz_dummy::Running && a.timer==10000);
    assert(report(a,true).ret==-1 && a.timer==10000);
    tick=25; strike(&b,small,40);
    for(auto kind:{BL_PET,BL_HOM,BL_MER,BL_ELEM}){
        Pet helper{{kind,777},&a}; strike(&helper,small,5);
        helper.master=&b; strike(&helper,small,7);
        helper.master=nullptr; strike(&helper,small,99);
    }
    strike(&summon,small,10);
    Group group{summon.id}; TBL_SKILL field{{BL_SKILL,505},&group};
    strike(&field,small,15); group.src_id=999; strike(&field,small,200);
    strike(&small,small,70);
    totals(a,145,145,145); totals(b,68,68,68);
    small.npc_event="someone_else::OnDead";strike(&a,small,999);small.npc_event="cz_dummy::OnDead";
    small.mob_id=1002;strike(&a,small,999);small.mob_id=21064;
    small.m=9;strike(&a,small,999);small.m=7;
    a.m=8;strike(&summon,small,999);a.m=7;
    a.fd=0;strike(&a,small,999);assert(report(a).ret==-1);a.fd=1;
    for(bool* bad:{&a.state.warping,&a.state.autotrade,&a.dead}){*bad=true;strike(&a,small,999);*bad=false;}
    for(bool* good:{&a.state.active,&a.prev}){*good=false;strike(&a,small,999);*good=true;}
    totals(a,145,145,145);
    tick=9999;strike(&a,small,1);assert(report(a).vars[".@trial_closed0"]==0);
    tick=10000;strike(&a,small,2);auto t=report(a,true);assert(t.vars[".@trial_closed0"]==1 && a.timer==20000);
    tick=10001;strike(&a,small,4);totals(a,146,152,152);
    tick=29999;strike(&a,small,8);assert(report(a).vars[".@trial_closed0"]==1);
    tick=30000;strike(&a,small,16);assert(report(a).vars[".@trial_closed0"]==2);
    tick=30001;strike(&a,small,32);totals(a,146,160,208);
    assert(report(a,true).ret==cz_dummy::Running && a.timer==29999);
    tick=59999;strike(&a,small,64);assert(report(a).vars[".@trial_left0"]==1);
    tick=60000;strike(&a,small,128);a.timer=0;assert(report(a,true).ret==cz_dummy::Complete && !a.timer);
    tick=60001;strike(&a,small,256);totals(a,146,160,272);
    assert(report(b).ret==cz_dummy::Running);tick=60025;assert(report(b).ret==cz_dummy::Complete);
    totals(b,68,68,68); // no intermediate hits, no timer delivery
    assert(arm(a,2,502));assert(report(a,true).ret==-1); // an old queued notification
    strike(&a,small,999);assert(report(a).ret==cz_dummy::Waiting);
    tick+=60000;strike(&a,other,100);assert(report(a).ret==cz_dummy::Expired);totals(a,0,0,0);
    assert(arm(a,2,502));tick+=59999;a.full=true;other.status.hp=37;
    strike(&a,other,1000);totals(a,37,37,37);assert(!a.timer && !arm(a,2,502));
    units.erase(502);other.id=506;other.status.hp=500;units[506]=&other;
    strike(&a,other,300);totals(a,37,37,37);assert(!report(a).vars[".@trial_live0"]);
    assert(!arm(a,2,502) && arm(a,2,506));
    other.status.hp=42;strike(&a,other,5,16);totals(a,41,41,41);
    assert(arm(a)); small.status.hp=2000000000;strike(&a,small,1800000000);
    small.status.hp=2000000000;strike(&a,small,1800000000);tick+=60000;
    totals(a,3600000000LL,3600000000LL,3600000000LL);
    auto done=report(a);
    assert(done.ret==cz_dummy::Complete && done.vars[".@trial_kind0"]==1 && done.vars[".@trial_closed0"]==3);
    assert(arm(a,2,506) && report(a).vars[".@trial_kind0"]==2 && report(a).vars[".@trial_closed0"]==0);
    TBL_MOB large{{BL_MOB,507}};large.mob_id=21066;units[507]=&large;
    assert(arm(a,3,507));strike(&a,large,7);tick+=30000;
    auto halfway=report(a);
    assert(halfway.ret==cz_dummy::Running && halfway.vars[".@trial_kind0"]==3 && halfway.vars[".@trial_closed0"]==2);
    TBL_PC replacement{{BL_PC,1}};units[1]=&replacement;
    assert(report(replacement).ret==cz_dummy::Empty && report(replacement,true).ret==-1);
    strike(&replacement,small,500);totals(replacement,0,0,0);
}
'''


class PersonalDummy(unittest.TestCase):
    def test_real_hook_and_bindings_isolated(self):
        src = (MAP / 'status.cpp').read_text()
        owner = (MAP / 'battle.cpp').read_text()
        cpp = STUBS + section(owner, 'block_list* battle_get_master(block_list *src)',
                              'const block_list* battle_get_master(')
        cpp += section(SCRIPT, 'BUILDIN_FUNC(cz_dummy_trial)', 'BUILDIN_FUNC(cz_can_train)')
        cpp += '''int strike(block_list* src,TBL_MOB& mob,int hp,int flag=0){
            block_list* target=&mob; auto* status=&mob.status; int sp=0, ap=0;
        '''
        normal = src[src.index('int32 status_damage(block_list *src,'):]
        cpp += section(normal, 'if ((uint32)hp >= status->hp)', 'if ((uint32)sp > status->sp)')
        cpp += section(normal, 'const uint32 hp_before_damage', 'if (sc && hp && status->hp)')
        delta = section(PERSONAL, '.@diff = ', '.@msg$ += ').replace('.@sec[.@i]', 'sec').replace('.@', '')
        cpp += 'return 1;}\n' + CASES.replace('/* NPC_DELTA */', delta)
        with tempfile.TemporaryDirectory(dir=Path(__file__).resolve().parent) as folder:
            binary = Path(folder) / 'trial'
            subprocess.run(['g++', '-std=c++17', '-fsanitize=undefined', '-fno-sanitize-recover=all',
                            '-I', str(MAP), '-x', 'c++', '-', '-o', str(binary)], input=cpp, text=True,
                           cwd=folder, env=dict(os.environ, TMPDIR=folder), check=True)
            subprocess.run([binary], cwd=folder, check=True)

    def test_physical_selection_confirm_and_refresh(self):
        self.assertIn('if (.@i == 4)\n\t\tgoto L_Trial;', DESK)
        self.assertIn('.@pick = select("离开:选小型 (160,170):选中型 (163,170):选大型 (166,170):刷新个人成绩:伤害对照");', PERSONAL)
        self.assertIn('if (.@pick == 6) goto L_TrialCompare;', PERSONAL)
        self.assertIn('if (.@pick == 5) goto L_Trial;', PERSONAL)
        steps = ['.@slot = .@pick - 2;', '.@gid = getvariableofnpc(.gid[.@slot]',
                 'select("取消，保留原成绩:确认个人计时") != 2',
                 'getvariableofnpc(.gid[.@slot], "cz_dummy") != .@gid',
                 'cz_dummy_trial(.@slot + 1, .@gid)']
        offsets = [PERSONAL.index(step) for step in steps]
        self.assertEqual(offsets, sorted(offsets))
        self.assertEqual(NPC.count('cz_dummy_trial('), 1)
        self.assertNotRegex(PERSONAL, r'@cz_dummy_base|set getvariableofnpc|setunitdata|Zeny|getitem|attachrid')
        self.assertIn('21064, 21065, 21066', PUBLIC)
        self.assertIn('if (!unitexists(.gid[.@i])) {\n\t\t\tcallsub L_Spawn, .@i;', PUBLIC.split('OnTimer1000:')[1])

    def test_save_requires_the_same_complete_preview(self):
        setup = PERSONAL.split('L_TrialCompare:')[0]
        self.assertLess(setup.index('.@run = @cz_dummy_run;'), setup.index('callsub S_TrialReport, 0;'))
        self.assertLess(setup.index('if (!cz_dummy_trial('), setup.index('@cz_dummy_run++;'))
        compare = section(PERSONAL, 'L_TrialCompare:', 'L_TrialChanged:')
        steps = ['.@phase = cz_dummy_result(0);',
                 '.@ready = .@phase == 3 && .@trial_closed == 3 && .@trial_kind >= 1 && .@trial_kind <= 3;',
                 'if (.@ready) {', '.@kind = .@trial_kind;', '.@pos = (.@kind - 1) * 3;',
                 'copyarray .@shown[0], .@trial_damage[0], 3;', '"覆盖" : "记录"',
                 'if (.@ready && .@pick == 2)', 'if (.@run != @cz_dummy_run) goto L_TrialChanged;',
                 'callfunc("F_InsertComma", .@shown[.@i])', 'if (select("取消:确认" + .@save$) != 2)',
                 '.@phase = cz_dummy_result(0);',
                 'if (.@run != @cz_dummy_run || .@phase != 3 || .@trial_closed != 3 || .@trial_kind != .@kind) goto L_TrialChanged;',
                 'for (.@i = 0; .@i < 3; .@i++)', 'if (.@trial_damage[.@i] != .@shown[.@i]) goto L_TrialChanged;',
                 'copyarray @cz_dummy_damage[.@pos], .@shown[0], 3;']
        for step in steps:
            self.assertIn(step, compare)
            compare = compare.split(step, 1)[1]
        self.assertEqual(PERSONAL.count('copyarray @cz_dummy_damage'), 1)
        self.assertNotIn('@cz_dummy_damage', PUBLIC)

    def test_three_slots_and_confirmed_clear_without_shifting(self):
        compare = section(PERSONAL, 'L_TrialCompare:', 'L_TrialChanged:')
        self.assertIn('for (.@k = 1; .@k <= 3; .@k++)', compare)
        self.assertIn('.@pos = (.@k - 1) * 3;', compare)
        for suffix in ('', ' + 1', ' + 2'):
            self.assertIn(f'callfunc("F_InsertComma", @cz_dummy_damage[.@pos{suffix}])', compare)
        clear = compare.split('.@kind = select("取消:小型:中型:大型") - 1;')[1]
        self.assertIn('if (.@kind < 1 || .@kind > 3) goto L_TrialCompare;', clear)
        self.assertIn('.@pos = (.@kind - 1) * 3;', clear)
        self.assertIn('if (select("取消:确认清除" + .@size$[.@kind] + "伤害基准") != 2) goto L_TrialCompare;\n'
                      '\tcleararray @cz_dummy_damage[.@pos], 0, 3;', clear)
        self.assertNotIn('deletearray', PERSONAL)

    def test_manual_comparison_is_signed_and_closed_only(self):
        report = section(PERSONAL, 'S_TrialReport:', 'S_TrialLine:')
        setup, splits = report.split('for (.@i = 0; .@i < .@trial_closed; .@i++) {', 1)
        self.assertIn('if (.@mode != 2 && .@trial_closed) {\n'
                      '\t\tcopyarray .@ref[1], @cz_dummy_damage[(.@trial_kind - 1) * 3], 3;\n'
                      '\t\t.@compare = .@ref[1] > 0 && .@ref[2] >= .@ref[1] && .@ref[3] >= .@ref[2];', setup)
        self.assertIn('if (.@mode == 2 && .@i + 1 < .@trial_closed) continue;', splits)
        self.assertIn('if (.@mode == 2) .@msg$ = .@tag$ + .@msg$;\n\t\telse if (.@compare) {\n'
                      '\t\t\t.@base = .@ref[.@i + 1];', splits)
        for value in ('.@diff', '.@dps'):
            self.assertIn(f'({value} >= 0 ? "+" : "") + {value}', splits)
        self.assertNotRegex(splits, r'sprintf|F_InsertComma", [.][@](diff|dps)')
        self.assertEqual(PERSONAL.encode('gbk').decode('gbk'), PERSONAL)

    def test_command_and_split_isolation(self):
        query = PERSONAL.split('OnReport:')[1].split('OnSplit:')[0]
        self.assertIn('bindatcmd "czdummy", strnpcinfo(3) + "::OnReport", 0, 100;', PERSONAL)
        self.assertIn('if (charat(.@atcmd_command$, 0) != "@") end;', query)
        self.assertIn('if (.@atcmd_numparameters)', query)
        self.assertIn('callsub S_TrialReport, 1;', query)
        self.assertIn('OnSplit:\n\tcallsub S_TrialReport, 2;', PERSONAL)
        self.assertIn('cz_dummy_result(.@mode == 2)', PERSONAL)
        self.assertIn('setarray .@sec[0], 10, 30, 60;', PERSONAL)
        self.assertIn('.@i < .@trial_closed', PERSONAL)
        self.assertIn('.@sum / .@sec[.@i]', PERSONAL)
        for name, args in [('trial','ii'),('result','i')]:
            self.assertEqual(SCRIPT.count(f'BUILDIN_DEF(cz_dummy_{name},"{args}")'), 1)
        PERSONAL.encode('gbk')


if __name__ == '__main__':
    unittest.main()
