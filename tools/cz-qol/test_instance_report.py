#!/usr/bin/env python3
"""Compile the actual instance report, stage lock and script bridge with synthetic members.
No map server, database, game sockets or NPC VM.
"""
import os
from pathlib import Path
import subprocess
import tempfile
import unittest

HERE = Path(__file__).resolve().parent
MAP = HERE.parents[1] / 'src/map'
INSTANCE = (MAP / 'instance.cpp').read_text(encoding='utf8')
SCRIPT = (MAP / 'script.cpp').read_text(encoding='utf8')


def extract(source, start, stop):
    a = source.index(start)
    return source[a:source.index(stop, a)]


STUBS = r'''
#include "cz_instance.hpp"
#include <cassert>
#include <cstring>
#include <memory>
#include <string>
#include <unordered_map>
#include <vector>
#define RENEWAL
using int32=int32_t; using uint32=uint32_t; using int64=int64_t; using int16=int16_t;
using uint8=uint8_t; using t_tick=int64;
enum {BL_PC=1, IM_PARTY=2, INSTANCE_BUSY=3, AI_NONE=0};
class map_session_data { public:
    int m=5, type=BL_PC, fd=1; bool prev=true;
    struct {bool active=true,autotrade=false,warping=false;}state;
    struct {int party_id=7, account_id=10; uint32 char_id=11;}status;
} pc;
struct party_data {
    struct {int party_id=7; struct {int account_id=10;uint32 char_id=11;bool online=true;}member[1];}party;
    struct {map_session_data* sd=&pc;}data[1]; int instance_id=61;
} group;
const party_data* party_search(int p){return p==7?&group:nullptr;}
int party_getmemberid(const party_data*,const map_session_data* p){return p==&pc?0:-1;}
struct Connection {void* session_data=&pc;} conn, *session[]={nullptr,&conn};
bool session_isActive(int fd){return fd==1;}
struct Map {int instance_id=61;} field;
Map* map_getmapdata(int16 m){return m==5?&field:nullptr;}
struct Db {std::string name="Old Glast Heim";std::vector<int> maplist{9};Db* find(int){return this;}}instance_db;
int route=0;
int add_str(const char* s){assert(std::string(s)=="'mode");return 1;}
int reference_uid(int i,int){return i;}
int64 i64db_i64get(int* v,int){return *v;}
namespace cz_instance {struct Run;}
struct s_instance_data {
    int id=12,mode=IM_PARTY,state=INSTANCE_BUSY,owner_id=7;bool nonpc=false,difficulty_locked=false;
    struct {int* vars=&route;}regs; std::vector<int> map{5,9};
    std::shared_ptr<cz_instance::Run> friends;
};
std::unordered_map<int,std::shared_ptr<s_instance_data>> instances;
namespace util {auto umap_find(const decltype(instances)& db,int key){auto it=db.find(key);return it==db.end()?nullptr:it->second;}}
struct script_state {int rid=10, result=-1;std::unordered_map<std::string,int> vars;};
#define BUILDIN_FUNC(f) int f(script_state* st)
#define SCRIPT_CMD_SUCCESS 1
map_session_data* map_id2sd(int id){return id==10?&pc:nullptr;}
void script_pushint(script_state* st,int n){st->result=n;}
void setd_sub_num(script_state* st,void*,std::string key,int i,int v,void*){assert(!i && key.substr(0,2)==".@");st->vars[key]=v;}
namespace cz_instance {
'''

CASES = r'''
script_state query(int state,int rid=10){script_state s{rid}; assert(cz_instance_status(&s)==1 && s.result==state);
    assert(s.vars.size()==(state==5?4:0));return s;}
int main(){
    auto& d=*(instances[61]=std::make_shared<s_instance_data>());
    query(0);d.difficulty_locked=true;query(1);query(0,99);
    d.friends=std::make_shared<cz_instance::Run>();auto& run=*d.friends;
    query(0);run.seats[11]=0;query(2);route=2;query(3);route=3;query(0);route=1;query(4);
    auto lock=[&](unsigned stage,unsigned n){cz_instance::record(run,stage,n);};
    lock(1,2);lock(1,4);
    auto s=query(5);assert(s.vars.at(".@cz_members")==2 && s.vars.at(".@cz_hp")==70 && s.vars.at(".@cz_normal")==85);
    lock(2,1);lock(1,3);s=query(5);assert(s.vars.at(".@cz_stage")==2 && s.vars.at(".@cz_hp")==55 && s.vars.at(".@cz_normal")==75);
    lock(3,3);s=query(5);assert(s.vars.at(".@cz_hp")==85 && s.vars.at(".@cz_normal")==95);
    lock(4,6);s=query(5);assert(s.vars.at(".@cz_members")==6 && s.vars.at(".@cz_hp")==100 && s.vars.at(".@cz_normal")==100);
    lock(5,0);s=query(5);assert(s.vars.at(".@cz_stage")==5 && !s.vars.at(".@cz_members") && s.vars.at(".@cz_hp")==100);
    route=2;query(3);route=1;
    for(bool* bad:{&pc.state.warping,&pc.state.autotrade,&d.nonpc}){*bad=true;query(0);*bad=false;}
    for(bool* needed:{&pc.state.active,&pc.prev,&group.party.member[0].online}){*needed=false;query(0);*needed=true;}
    for(int* id:{&group.instance_id,&field.instance_id,&group.party.member[0].account_id,&pc.status.party_id,&d.owner_id,&d.id,&pc.m,&pc.fd}){
        int old=*id;*id=0;query(0);*id=old;
    }
    conn.session_data=nullptr;query(0);conn.session_data=&pc;
    group.party.member[0].char_id=12;query(0);group.party.member[0].char_id=11;
    d.regs.vars=nullptr;query(0);d.regs.vars=&route;
    d.id=14;query(0);instance_db.name="Sara's Memories";instance_db.maplist.clear();d.map.pop_back();query(5);
    assert(run.seats.size()==1 && run.seats.at(11)==0 && run.stages.size()==5 && run.stages.at(1)==2);
}
'''


class InstanceReport(unittest.TestCase):
    def test_caller_identity_native_route_and_recorded_multipliers(self):
        cpp = STUBS + extract(INSTANCE, 'struct Rule {', 'static bool eligible(')
        cpp += extract(INSTANCE, 'Report report(', '// The old 15s')
        cpp += '''unsigned n;
        unsigned count_members(const party_data&, Run*){return n;}
        void record(Run& run,unsigned stage,unsigned members){
            n=members; auto data=instances.at(61);int instance_id=61;
        '''
        cpp += extract(INSTANCE, 'auto [lock, first] = run.stages.try_emplace', 'const auto rate = rates(lock->second);')
        cpp += '}}\n' + extract(SCRIPT, 'BUILDIN_FUNC(cz_instance_status)', '// Called only after the two players') + CASES
        with tempfile.TemporaryDirectory(dir=HERE) as folder:
            exe = Path(folder) / 'report'
            subprocess.run(['g++', '-std=c++17', '-fsanitize=undefined', '-fno-sanitize-recover=all', '-I', str(MAP),
                            '-x', 'c++', '-', '-o', str(exe)], cwd=folder, env=dict(os.environ,TMPDIR=folder),
                           input=cpp, text=True, check=True)
            subprocess.run([exe], cwd=folder, check=True)

    def test_script_only_reports_after_explicit_self_check(self):
        self.assertEqual(SCRIPT.count('BUILDIN_DEF(cz_instance_status,"")'), 1)
        text = (HERE.parents[1] / 'npc/custom/cz/cz_adventure.txt').read_text(encoding='utf8')
        body = extract(text, 'cz_instance_check\t-1,{', 'S_Check:')
        self.assertLess(body.index('.@atcmd_numparameters'), body.index('switch (cz_instance_status())'))
        for label, expected in enumerate(('原难度', '确认古城路线', '快速路线', '还没有阶段锁定', '人数未确认'), 1):
            self.assertIn(expected, body.split(f'case {label}:')[1].split('break;')[0])
        for key in ['stage', 'members', 'hp', 'normal']:
            self.assertIn('.@cz_' + key, body)


if __name__ == '__main__':
    unittest.main()
