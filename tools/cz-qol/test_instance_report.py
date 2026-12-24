#!/usr/bin/env python3
"""Compile src/map/cz_instance.inc with small stand-ins and play through a dungeon run:
who counts, when a new head count is taken, and what a dungeon script sees.
"""
import os
from pathlib import Path
import subprocess
import tempfile
import unittest

HERE = Path(__file__).resolve().parent
MAP = HERE.parents[1] / 'src/map'

STUBS = r'''
#include <algorithm>
#include <cassert>
#include <cctype>
#include <cstring>
#include <cstdarg>
#include <cstdlib>
#include <iterator>
#include <memory>
#include <unordered_map>
#include <vector>
#include "cz_instance.hpp"
using int32=int32_t; using uint32=uint32_t; using int16=int16_t; using t_tick=int64_t;
#define DIFF_TICK(a,b) ((a)-(b))
enum {IM_PARTY=2, INSTANCE_BUSY=3, AI_NONE=0, BL_MOB=2, MAX_PARTY=12};
struct block_list {int m=5;};
class map_session_data : public block_list { public:
    int fd=0, id=0; bool prev=true, leader=false;
    struct {bool active=true, autotrade=false, warping=false;} state;
    struct {int party_id=7; uint32 char_id=0;} status;
};
struct status_data {uint32 hp=1000, max_hp=1000;};
struct Db {status_data status;};
struct mob_data : public block_list {
    status_data status, *base_status=nullptr; std::shared_ptr<Db> db=std::make_shared<Db>();
    struct {int ai=AI_NONE; bool clone=false;} special_state;
    void* guardian_data=nullptr; int bg_id=0; cz_instance::Rates cz_rate={};
};
struct npc_data {int instance_id;};
struct party_data {struct {struct {uint32 char_id=0;} member[MAX_PARTY];} party;
    struct {map_session_data* sd=nullptr;} data[MAX_PARTY]; int instance_id=61;} group;
party_data* party_search(int p){return p==7?&group:nullptr;}
bool party_isleader(const map_session_data* sd){return sd->leader;}
struct Connection {void* session_data=nullptr;} *session[8];
bool session_isActive(int fd){return session[fd]!=nullptr;}
struct Map {int instance_id;} inside{61}, other{61}, town{0};
Map* map_getmapdata(int16 m){return m==5?&inside:m==6?&other:&town;}
t_tick now=1000000; t_tick gettick(){return now;}
struct {int override_mob_names=2;} battle_config;
#define ISALPHA(c) isalpha((unsigned char)(c))
int friends_on=1; int battle_get_value(const char*){return friends_on;}
void* aCalloc(size_t n,size_t s){return calloc(n,s);}
int asked=0; bool pc_addeventtimer(map_session_data*,int,const char*){++asked;return true;}
map_session_data pc[4];
map_session_data* map_id2sd(int id){return id>=0&&id<4?&pc[id]:nullptr;}
npc_data dungeon{61}, outside{0};
npc_data* map_id2nd(int id){return id==1?&dungeon:id==2?&outside:nullptr;}
std::vector<mob_data*> mobs;
int call(int (*f)(block_list*,va_list), block_list* bl, ...){va_list a;va_start(a,bl);int n=f(bl,a);va_end(a);return n;}
int map_foreachinmap(int (*f)(block_list*,va_list),int16 m,int){int n=0;for(auto* md:mobs)if(md->m==m)n+=call(f,md);return n;}
namespace cz_instance {struct Run;}
struct s_instance_data {int id=47,mode=IM_PARTY,state=INSTANCE_BUSY,owner_id=7,opener=0;bool nonpc=false;
    std::shared_ptr<cz_instance::Run> friends;};
std::unordered_map<int,std::shared_ptr<s_instance_data>> instances;
namespace util {auto umap_find(const decltype(instances)& db,int key){auto it=db.find(key);return it==db.end()?nullptr:it->second;}}
#include "cz_instance.inc"
'''

CASES = r'''
using namespace cz_instance;
Connection wire[4];
void join(int i,int m){pc[i].id=i;pc[i].fd=i+1;pc[i].status.char_id=100+i;pc[i].m=m;wire[i].session_data=&pc[i];
    session[i+1]=&wire[i];group.party.member[i].char_id=100+i;group.data[i].sd=&pc[i];}
mob_data* spawn(int m=5){auto* md=new mob_data;md->m=m;mobs.push_back(md);on_spawn(*md);return md;}
void clear(){for(auto* md:mobs)md->status.hp=0;}

bool named(int m,const char* name,const char* shown){return !strcmp(monster_name(m,name),shown);}

int main(){
    // English script names become the database name, only inside a dungeon; Chinese and empty ones stay.
    assert(named(5,"Orc Baby#2","--ja--")&&named(5,"--en--","--ja--")&&named(0,"Orc Baby","Orc Baby"));
    assert(named(5,"\xB2\xA8\xC0\xFB","\xB2\xA8\xC0\xFB")&&named(5," "," ")&&named(5,"#fog","#fog"));

    for(unsigned p:{55u,70u,85u,75u,100u})for(int64_t v:{0ll,1ll,9ll,1000ll,2614000ll,2000000001ll})assert(scale(unscale(v,p),p)==v);
    join(0,0);pc[0].leader=true;join(1,0);
    auto& d=*(instances[61]=std::make_shared<s_instance_data>());

    // Who may choose: the leader or the opener, once, not in a story and only with the switch on.
    ask(1,61);assert(asked==1&&offer(pc[1],61)==Offer::Yes);
    d.opener=0;assert(offer(pc[1],61)==Offer::AskLeader&&!enable(pc[1],61)&&!enable(pc[0],99));
    friends_on=0;assert(!enable(pc[0],61));friends_on=1;
    d.id=31;ask(0,61);assert(asked==1&&!enable(pc[0],61));d.id=47;
    pc[0].prev=false;assert(offer(pc[0],61)==Offer::Loading&&!enable(pc[0],61));pc[0].prev=true;
    pc[0].status.party_id=8;assert(!enable(pc[0],61));pc[0].status.party_id=7;

    // Original difficulty: nothing changes, also when it is switched on later with a hurt monster.
    pc[0].m=5;auto* boss=spawn();boss->status.hp=400;on_contact(*boss);assert(boss->status.max_hp==1000&&!people(61));
    assert(enable(pc[0],61)&&!enable(pc[0],61)&&people(61)==1);
    on_contact(*boss);assert(boss->status.max_hp==550&&boss->status.hp==220&&normal_damage(*boss,1000)==750);
    on_contact(*boss);assert(boss->status.max_hp==550); // only once

    // A friend arrives in the first minute: later monsters of this fight are bigger, the old ones stay.
    pc[1].m=5;now+=20000;auto* a=spawn();assert(a->status.max_hp==700&&boss->status.max_hp==550);
    // After that nobody changes a running fight.
    now+=25000;on_contact(*boss);now+=25000;on_contact(*boss);pc[1].m=0;auto* b=spawn();assert(b->status.max_hp==700);
    assert(report(pc[0]).members==2);
    // The wave is dead: count again, also when the last blow has just fallen. So does a quiet map, and another map on its own.
    now+=2000;on_contact(*b);clear();assert(spawn()->status.max_hp==550);
    pc[1].m=6;now+=31000;assert(spawn()->status.max_hp==700&&spawn(6)->status.max_hp==700);

    // Spawned before anybody came in: sized by the first contact.
    clear();now+=61000;pc[0].m=pc[1].m=0;auto* early=spawn();assert(early->status.max_hp==1000);
    pc[0].m=5;assert(normal_damage(*early,100)==75&&early->status.max_hp==550);

    // A lost connection counts for a minute, a normal leave does not.
    pc[1].m=5;assert(people(61)==2);
    session[2]=nullptr;assert(people(61)==2);group.data[1].sd=nullptr;now+=59000;assert(people(61)==2);
    now+=2000;assert(people(61)==1);
    group.data[1].sd=&pc[1];assert(people(61)==2);group.data[1].sd=nullptr;now+=59000;assert(people(61)==2); // came back and lost it again
    join(1,5);assert(people(61)==2);pc[1].m=0;assert(people(61)==1);
    pc[1].m=5;pc[1].state.autotrade=true;assert(people(61)==1);pc[1].state.autotrade=false;

    // The dungeon's own scripts keep thinking in original HP, all others see the real HP.
    clear();now+=61000;pc[1].m=0;auto* md=spawn();assert(md->status.max_hp==550);
    assert(hp_to_script(1,*md,550)==1000&&hp_to_script(2,*md,550)==550&&hp_from_script(1,*md,500)==275&&hp_from_script(2,*md,500)==500);
    // A transformed monster keeps its size.
    md->status={2000,2000};on_recalc(*md);assert(md->status.max_hp==1100&&md->base_status->max_hp==1100);

    // Left alone: summons of players, battleground mobs, four or more people.
    auto* pet=new mob_data;pet->special_state.ai=1;on_spawn(*pet);assert(pet->status.max_hp==1000);
    for(int i=1;i<4;++i)join(i,5);
    clear();now+=61000;auto* full=spawn();assert(full->status.max_hp==1000&&full->cz_rate.hp==100&&normal_damage(*full,1000)==1000);
}
'''


class InstanceSizing(unittest.TestCase):
    def test_a_whole_run(self):
        with tempfile.TemporaryDirectory(dir=HERE) as folder:
            exe = Path(folder) / 'run'
            subprocess.run(['g++', '-std=c++17', '-fsanitize=undefined', '-fno-sanitize-recover=all', '-I', str(MAP),
                            '-x', 'c++', '-', '-o', str(exe)], cwd=folder, env=dict(os.environ, TMPDIR=folder),
                           input=STUBS + CASES, text=True, check=True)
            subprocess.run([exe], cwd=folder, check=True)


if __name__ == '__main__':
    unittest.main()
