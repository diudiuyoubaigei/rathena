// Copyright (c) rAthena Dev Teams - Licensed under GNU GPL
// Offline map-side home dialogue and checkpoint continuation. Compile like
// test_market_payout_map.cpp (-lz). No server, real sockets, SQL or script VM.
#ifdef NDEBUG
#error This fixture requires assertions
#endif
#include <cassert>
#include <cstdio>
#include <cstdlib>
#include <cstring>
#include <map>
#include <string>
#include <zlib.h>
#include <map/cz_checkpoint.hpp>

namespace h = cz_house;
unsigned long grfio_crc32(const unsigned char* data,uint32 n) { return crc32(0,data,n); }
enum { RUN, RERUNLINE, CSAVE_INVENTORY=8, CSAVE_CART=16, SP_ZENY, SC_JAILED,
	PCBLOCK_NPCCLICK=1, OPTION_HIDE=2, NPCTYPE_SCRIPT=3 };
static int desk_code;
struct Line { int op, a=0, b=0, c=0; }; // op=0: page(mode,option); otherwise do(op,a,b,c)
struct script_state {
	int32 rid=11, oid=70, pos=80, state=RUN;
	uint32 id=42;
	uint64 desk_ticket=0;
	script_state* bk_st=nullptr;
	int* script=&desk_code;
	Line line{};
	int result=0, resumes=0;
	using Var=std::pair<std::string,int32>;
	std::map<Var,int64> numbers;
	std::map<Var,std::string> strings;
	int64 num(const char* name,int i=0) const { return numbers.at({name,i}); }
};
struct Npc {
	int id=70, m=3, x=178, y=189, instance_id=0, src_id=0, class_=1, subtype=NPCTYPE_SCRIPT;
	struct { int option=0; } sc;
	struct { struct { int* script=&desk_code; } scr; } u;
	struct { int owner_char_id=0; } dynamicnpc;
};
class map_session_data {
public:
	cz_map::State checkpoint;
	mmo_charstatus status{};
	script_state script;
	script_state* st=&script;
	int32 id=11, npc_id=70, bg_id=0, bank_vault=20;
	int16 m=3, x=176, y=189;
	struct {
		bool using_fake_npc=false, warping=false, autotrade=false, vending=false, buyingstore=false;
		bool trading=false, storage_flag=false, prevend=false;
		int block_action=0;
	} state;
	struct { int id=0; } trade_partner;
	struct { bool getSCE(int) const { return false; } } sc;
	uint16 header[2]{}, response_size=4+sizeof(h::Reply);
	h::Request query{};
	h::Reply response{};
	int queries=0, saves=0, writes=0, updates=0, advanced=0;
	bool save_ok=true;
};
namespace cz_map {
using namespace cz_save;
static map_session_data* live;
static script_state* st_db;
static Npc npc;
static t_tick now;
static t_tick gettick() { return now; }
static map_session_data* map_id2sd(int32 id) { return live->id==id ? live : nullptr; }
#undef idb_get // Replace the VM registry macro with a one-entry in-memory lookup.
static script_state* idb_get(script_state* db,uint32 id) { return db->id==id ? db : nullptr; }
static bool web_online(const map_session_data& sd) { return sd.checkpoint.web_ready && !sd.checkpoint.departing; }
static bool npc_asset_online(const map_session_data& sd) { return web_online(sd); }
static bool npc_asset_scene(const map_session_data& sd) { return !sd.checkpoint.pending; }
static bool chrif_isconnected() { return true; }
static bool pc_isdead(map_session_data*) { return false; }
static const char* map_mapid2mapname(int m) { return m==3 ? "prontera" : "elsewhere"; }
static Npc* npc_name2id(const char* name) { return !std::strcmp(name,"cz_home_desk") ? &npc : nullptr; }
static Npc* map_id2nd(int id) { return id==npc.id ? &npc : nullptr; }
static bool npc_is_hidden_dynamicnpc(Npc&,map_session_data&) { return false; }
static Npc* npc_checknear(map_session_data*,Npc* nd) { return nd; }
static void pc_close_npc(map_session_data* sd,int) { sd->st=nullptr; }
static void setd_sub_num(script_state* st,map_session_data* sd,const char* name,int32 i,int64 v,void* ref) {
	assert(st==live->st && !sd && !ref);
	st->numbers[{name,i}]=v;
}
static void setd_sub_str(script_state* st,map_session_data* sd,const char* name,int32 i,const char* v,void* ref) {
	assert(st==live->st && !sd && !ref);
	st->strings[{name,i}]=v;
}
static int32 repeat(script_state& st) {
	const auto& l=st.line;
	return l.op ? home_do(st,l.op,l.a,l.b,l.c) : home_page(st,l.a,l.b);
}
static void run_script_main(script_state* st) {
	assert(st==live->st && st->state==RERUNLINE);
	st->result=repeat(*st);
	assert(st->result!=desk_wait && !live->checkpoint.busy());
	st->state=RUN;
	++st->resumes;
}

// One in-memory frame in each direction. The production page code writes the
// request and reads the reply; tests do not manufacture a ready HomePage.
constexpr int inter_fd=7;
static void WFIFOHEAD(int fd,int size) { assert(fd==inter_fd && size==4+sizeof(h::Request)); }
static uint16& WFIFOW(int fd,int at) { assert(fd==inter_fd && (at==0 || at==2)); return live->header[at/2]; }
static void* WFIFOP(int fd,int at) { assert(fd==inter_fd && at==4); return &live->query; }
static void WFIFOSET(int fd,int size) {
	assert(fd==inter_fd && live->header[0]==h::request && live->header[1]==size);
	++live->queries;
}
static uint16 RFIFOW(int fd,int at) { assert(fd==inter_fd && at==2); return live->response_size; }
static const void* RFIFOP(int fd,int at) { assert(fd==inter_fd && at==4); return &live->response; }
static Key key(map_session_data& sd) {
	return {sd.status.account_id,sd.status.char_id,sd.checkpoint.session.epoch,++sd.checkpoint.next,sd.checkpoint.session.revision};
}
static map_session_data* locate(const Key& k) { return k.aid==11 && k.cid==22 && k.epoch==3 ? live : nullptr; }
static void pc_makesavestatus(map_session_data* sd) {
	std::strcpy(sd->status.last_point.map,map_mapid2mapname(sd->m));
	sd->status.last_point.x=sd->x;
	sd->status.last_point.y=sd->y;
}
bool save(map_session_data& sd,int32 flags) {
	auto& s=sd.checkpoint;
	assert(flags==(CSAVE_INVENTORY|CSAVE_CART) && s.frozen() && s.busy() && !s.pending && !sd.saves);
	++sd.saves;
	if (!sd.save_ok) return false;
	s.pending=std::make_unique<Pending>();
	s.pending->manifest={key(sd),0,3,0,sd.bank_vault,0};
	return true;
}
static bool transmit(Pending& p,bool check) {
	const auto& s=live->checkpoint;
	assert(!check && !live->writes && s.pending.get()==&p && s.payout->sent && s.payout->housing());
	assert(p.crc==checksum(p.bytes) && p.manifest.flags==home_flag && p.manifest.key.operation==s.payout->ticket+2);
	assert(p.bytes.size()==sizeof(Manifest)+sizeof(mmo_charstatus)+sizeof(HomeEdit));
	assert(!std::memcmp(p.bytes.data()+sizeof(Manifest),&live->status,sizeof(live->status)));
	++live->writes;
	return true;
}
static void hold(map_session_data& sd) { sd.checkpoint.held=true; }
static void advance(map_session_data& sd) { assert(!sd.checkpoint.pending && !sd.checkpoint.payout); ++sd.advanced; }
static void clif_updatestatus(map_session_data& sd,int type) { assert(type==SP_ZENY && web_online(sd)); ++sd.updates; }

#include <map/cz_home_desk.inc>
#include <map/cz_home_change.inc>

static void setup(map_session_data& sd) {
	live=&sd; st_db=sd.st; now=5000;
	auto& s=sd.checkpoint;
	s.session.epoch=3; s.session.revision=10; s.next=7; s.loaded=7; s.initial_applied=s.web_ready=true;
	sd.status.account_id=11; sd.status.char_id=22; sd.status.zeny=1000;
	auto& f=sd.status.friends;
	f[0]={55,66,"Ann"}; f[1]={11,77,"Self"}; f[2]={33,44,"\xb0\xa1"};
	f[3]={77,88,"bad:name"}; f[4]={77,89,"\x81"}; f[5]={77,90,"^abcdef"};
	f[6]={77,91,{}}; std::memset(f[6].name,'A',sizeof(f[6].name));
}
static h::Reply ask(map_session_data& sd,int mode,int option=0) {
	auto& st=sd.script;
	const int before=sd.queries;
	++st.pos; st.line={0,mode,option}; st.result=0;
	assert(st.state==RUN && repeat(st)==desk_wait);
	st.state=RERUNLINE;
	assert(repeat(st)==desk_wait && sd.queries==before+1 && !sd.checkpoint.frozen());
	const auto& q=sd.query;
	assert(h::valid(q) && q.mode==mode && q.key.operation==st.desk_ticket && q.key.expected==10);
	h::Reply p{};
	p.query=q; p.code=h::ok; p.version=7;
	return p;
}
static void show(map_session_data& sd,const h::Reply& p,int expected=h::ok) {
	auto& st=sd.script;
	const int before=st.resumes;
	sd.response=p;
	assert(home_received(inter_fd) && st.result==expected && st.state==RUN);
	assert(home_received(inter_fd) && st.resumes==before+1); // Duplicate reply cannot resume twice.
	assert(!sd.checkpoint.home->ready && !sd.checkpoint.home->waiting);
}
static void room(map_session_data& sd) {
	auto p=ask(sd,h::own);
	p.grid[0]=1; p.grid[8]=16; p.bag[3]=2;
	show(sd,p);
	const auto& st=sd.script;
	assert(st.strings.at({".@hm_grid$",0})=="A0000000P"+std::string(33,'0'));
	assert(st.num(".@hm_kind",8)==4 && st.num(".@hm_turn",8)==3 && st.num(".@hm_count")==2 && st.num(".@hm_bag",4)==2);
}
static void quote(map_session_data& sd,uint32 price=125,int product=4) {
	auto p=ask(sd,h::shop,product);
	assert(p.query.product==product);
	if (!product) p.version=0;
	p.price=price;
	show(sd,p);
	assert(sd.script.num(".@hm_price")==price && sd.script.num(".@hm_wallet")==sd.status.zeny);
}
constexpr uint64 generation=5000000007ULL;
static void permission(map_session_data& sd,int mode,int state) {
	assert(home_friends(sd.script)==2);
	auto p=ask(sd,mode,2);
	assert(p.query.peer==33 && p.query.character==44 && !p.query.generation);
	if (state) { p.state=state; p.generation=generation; p.left=2; }
	show(sd,p);
	assert(sd.script.num(".@hm_state")==state && sd.script.num(".@hm_left")==p.left);
}
static constexpr Line edits[]={
	{h::buy}, {h::place,4,10,3}, {h::move,9,42}, {h::turn,9}, {h::recall,9},
	{h::invite}, {h::accept}, {h::revoke}, {h::clear}
};
static void pages() {
	{
		map_session_data sd; setup(sd);
		auto& st=sd.script;
		sd.x=173;
		assert(home_friends(st)==h::busy && home_page(st,h::own,0)==h::busy);
		sd.x=174; sd.state.using_fake_npc=true;
		assert(home_page(st,h::own,0)==h::busy && !sd.queries);
		sd.state.using_fake_npc=false;
		auto p=ask(sd,h::own);
		++st.pos; assert(repeat(st)==h::stale); --st.pos;
		assert(home_page(st,h::shop,0)==h::stale && !home_received(inter_fd+1));
		--sd.response_size; assert(!home_received(inter_fd)); ++sd.response_size;
		sd.response=p; ++sd.response.query.key.operation;
		assert(home_received(inter_fd) && sd.checkpoint.home->waiting && !st.resumes);
		sd.response=p; sd.x=173;
		assert(home_received(inter_fd) && !sd.st && !st.resumes && st.numbers.empty());
	}
	{
		map_session_data sd; setup(sd);
		sd.response=ask(sd,h::own);
		now+=7999; home_expire(sd,false); assert(sd.checkpoint.home->waiting);
		++now; home_expire(sd,false);
		assert(sd.script.result==h::unknown && home_received(inter_fd) && sd.script.resumes==1 && sd.script.numbers.empty());
	}
	{
		map_session_data sd; setup(sd);
		auto& st=sd.script;
		assert(home_friends(st)==2 && st.strings.size()==2 && st.numbers.empty());
		assert(st.strings.at({".@hm_friend$",0})=="Ann" && st.strings.at({".@hm_friend$",1})=="\xb0\xa1");
		assert(home_page(st,h::outgoing,3)==h::stale && home_page(st,h::visit,2)==h::expired && !sd.queries);
		auto p=ask(sd,h::outgoing,2);
		std::strcpy(sd.status.friends[2].name,"Renamed");
		show(sd,p,h::stale);
		assert(st.numbers.empty() && !sd.saves);
	}
	for (int test=0;test<5;++test) {
		map_session_data sd; setup(sd);
		auto& st=sd.script;
		if (test==0) room(sd); // A visit must also clear the previous owner catalogue.
		permission(sd,h::incoming,test==1 ? 1 : 2);
		assert(home_page(st,h::visit,1)==h::expired);
		if (test==2) now+=2000;
		if (test==1 || test==2) { assert(home_page(st,h::visit,2)==h::expired && sd.queries==1); continue; }
		auto p=ask(sd,h::visit,2);
		assert(p.query.generation==generation && p.query.peer==33 && p.query.character==44);
		p.state=2; p.generation=generation; p.left=1; p.grid[41]=24;
		if (test==3) p.bag[0]=1;
		if (test==4) now+=1000;
		show(sd,p,test==3 ? h::unknown : test==4 ? h::expired : h::ok);
		if (test) { assert(st.numbers.size()==2 && st.strings.size()==2); continue; }
		assert(st.strings.at({".@hm_grid$",0})==std::string(41,'0')+"X" && st.num(".@hm_count")==1);
		assert(st.numbers.size()==2*h::cells+h::designs+3 && st.strings.size()==3); // No identity or generation.
		for (int i=1;i<=h::designs;++i) assert(!st.num(".@hm_bag",i));
		for (auto e : edits) assert(home_do(st,e.op,e.a,e.b,e.c)==h::stale);
		assert(!sd.saves && !sd.writes && !sd.checkpoint.busy());
	}
	std::puts("OK: live desk, page/reply binding, expiry, filtered friend selection, fresh visit and guest isolation");
}

// The normal checkpoint is an external boundary. Only acknowledge it once,
// after exercising the real pre-save identity check and script wait branch.
static void presave(map_session_data& sd,Line line) {
	auto& st=sd.script;
	auto& s=sd.checkpoint;
	++st.pos; st.line=line; st.result=0;
	assert(st.state==RUN && repeat(st)==desk_wait);
	st.state=RERUNLINE;
	++st.desk_ticket; assert(repeat(st)==h::stale); --st.desk_ticket;
	assert(repeat(st)==desk_wait && sd.saves==1 && !sd.writes && s.frozen());
	assert(s.pending && s.payout && !s.payout->sent && s.payout->ticket==st.desk_ticket);
	assert(s.payout->key.operation==st.desk_ticket+1 && home_matches(sd,*s.pending));
}
static void saved(map_session_data& sd) {
	auto& s=sd.checkpoint;
	assert(home_matches(sd,*s.pending) && s.pending->manifest.key.expected==10);
	s.session.revision=11;
	s.pending.reset();
	home_after_save(sd);
}
static Receipt submit(map_session_data& sd,Line line,int cost=0) {
	const auto wallet=sd.status.zeny;
	presave(sd,line);
	saved(sd);
	auto& s=sd.checkpoint;
	assert(s.pending && s.payout && s.frozen() && home_matches(sd,*s.pending));
	assert(repeat(sd.script)==desk_wait && sd.saves==1 && sd.writes==1 && sd.status.zeny==wallet);
	assert(s.payout->key.expected==11 && s.payout->home.action==line.op && s.payout->home.price==uint32(cost));
	return {s.payout->key,12,s.pending->crc,wallet-cost,20,Result::committed,0};
}
static void actions() {
	for (auto l : edits) {
		map_session_data sd; setup(sd);
		switch (l.op) {
			case h::buy: quote(sd); break;
			case h::invite: permission(sd,h::outgoing,0); break;
			case h::accept: permission(sd,h::incoming,1); break;
			case h::revoke: permission(sd,h::outgoing,2); break;
			default: room(sd); break;
		}
		const int cost=l.op==h::buy ? 125 : 0;
		const auto ack=submit(sd,l,cost);
		auto& s=sd.checkpoint;
		const auto& e=s.payout->home;
		assert(e.version==7 && e.a==(cost ? 4 : l.a) && e.b==l.b && e.c==l.c);
		if (l.op>=h::invite && l.op<=h::revoke) {
			assert(e.peer==33 && e.character==44 && e.generation==(l.op==h::invite ? 0 : generation));
		}
		home_received_change(sd,ack);
		assert(!s.pending && !s.payout && !s.frozen() && s.session.revision==12 && sd.advanced==1);
		assert(sd.status.zeny==1000-cost && sd.updates==bool(cost) && sd.script.result==h::ok);
		assert(!sd.script.desk_ticket && !s.home->page.code && s.home->friends.empty());
		sd.script.state=RERUNLINE;
		assert(repeat(sd.script)==h::stale && sd.saves==1 && sd.writes==1);
	}
	{
		map_session_data sd; setup(sd);
		sd.status.zeny=MAX_ZENY;
		quote(sd,MAX_ZENY,0);
		const auto ack=submit(sd,{h::buy},MAX_ZENY);
		assert(!sd.checkpoint.payout->home.a && !sd.checkpoint.payout->home.version);
		home_received_change(sd,ack);
		assert(sd.script.result==h::ok && !sd.status.zeny && sd.updates==1);
	}
	std::puts("OK: nine home actions, single pre-save and edit, ticketed RERUNLINE, maximum wallet to zero");
}
static void cancellations() {
	for (int test=0;test<6;++test) {
		map_session_data sd; setup(sd);
		if (test==0) sd.status.zeny=124;
		quote(sd);
		if (test==1) ++sd.status.zeny;
		if (test==2) ++sd.checkpoint.session.revision;
		if (test==3) now+=30000;
		if (test==4) sd.state.prevend=true;
		if (test==5) sd.save_ok=false;
		const int expected[]={h::insufficient,h::stale,h::stale,h::stale,h::busy,h::busy};
		assert(home_do(sd.script,h::buy,0,0,0)==expected[test]);
		assert(sd.saves==(test==5) && !sd.writes && !sd.checkpoint.pending && !sd.checkpoint.frozen());
	}
	for (int test=0;test<10;++test) {
		map_session_data sd; setup(sd);
		permission(sd,h::incoming,1);
		presave(sd,{h::accept});
		auto& s=sd.checkpoint;
		switch (test) {
			case 0: s.payout->cancelled=true; break;
			case 1: ++sd.x; break;
			case 2: ++sd.status.friends[2].account_id; break;
			case 3: sd.status.friends[2]={}; break;
			case 4: now+=2000; break;
			case 5: ++s.home->page.generation; break;
			case 6: home_expire(sd,true); break;
			case 7: ++sd.script.pos; break;
			case 8: sd.st=nullptr; break;
			case 9: s.departing=std::make_unique<mmo_charstatus>(sd.status); break;
		}
		saved(sd);
		assert(!s.pending && !s.payout && !sd.writes && sd.advanced==1 && sd.status.zeny==1000);
		assert(sd.script.result==(test<7 ? h::stale : 0));
	}
	std::puts("OK: refused quotes, failed save, cancellation, movement, changed friend/grant, expiry and detachment");
}
static void receipts() {
	// A clean refusal releases the freeze but cannot publish a new revision or debit.
	const std::pair<Result,int> refused[]={
		{Result::changed,h::stale}, {Result::full,h::insufficient}, {Result::home_owned,h::owned},
		{Result::home_missing,h::missing}, {Result::home_blocked,h::blocked}, {Result::home_expired,h::expired}
	};
	for (auto [result,code] : refused) {
		map_session_data sd; setup(sd); quote(sd);
		const auto ack=submit(sd,{h::buy},125);
		home_received_change(sd,{ack.key,0,ack.checksum,0,0,result,0});
		assert(sd.script.result==code && !sd.checkpoint.frozen() && sd.advanced==1);
		assert(sd.checkpoint.session.revision==11 && sd.status.zeny==1000 && !sd.updates);
	}
	for (int test=0;test<12;++test) {
		map_session_data sd; setup(sd); quote(sd);
		auto ack=submit(sd,{h::buy},125);
		auto& s=sd.checkpoint;
		switch (test) {
			case 0:
				s.payout->timed_out=s.reconciling=s.pending->checking=true;
				now+=30000; home_expire(sd,false); break;
			case 1: sd.st=nullptr; s.departing=std::make_unique<mmo_charstatus>(sd.status); break;
			case 2: ++sd.script.desk_ticket; break;
			case 3: sd.x=173; break;
			case 4: ++sd.script.line.a; break;
			case 5: case 6:
				s.pending->checking=test==5;
				ack={ack.key,0,ack.checksum,0,0,Result::absent,0}; break;
			case 7: ++ack.wallet; break;
			case 8: ++ack.bank; break;
			case 9: ++ack.revision; break;
			case 10: ++ack.touched; break;
			case 11: ack.result=Result::changed; break; // Refusal carrying committed fields.
		}
		assert(home_matches(sd,*s.pending));
		home_received_change(sd,ack);
		assert(sd.writes==1 && sd.saves==1);
		if (test>=6) {
			assert(s.held && s.frozen() && s.pending && s.payout && !sd.advanced && !sd.updates);
			assert(sd.status.zeny==1000 && s.session.revision==11 && !sd.script.result);
			continue;
		}
		assert(!s.held && !s.pending && !s.payout && !s.reconciling && sd.advanced==1);
		assert(sd.status.zeny==(test==5 ? 1000 : 875) && s.session.revision==(test==5 ? 11u : 12u));
		assert(sd.script.result==(test==0 ? h::ok : test>=4 ? h::unknown : 0));
		assert(sd.updates==(test!=1 && test!=5));
		if (test==1) assert(s.departing->zeny==875);
		if (test==3) assert(!sd.st);
	}
	{
		map_session_data sd; setup(sd); quote(sd); presave(sd,{h::buy});
		auto& s=sd.checkpoint;
		s.pending->manifest.mask=1; assert(!home_matches(sd,*s.pending)); s.pending->manifest.mask=3;
		saved(sd);
		++sd.status.zeny; assert(!home_matches(sd,*s.pending)); --sd.status.zeny;
		++s.pending->manifest.key.operation; assert(!home_matches(sd,*s.pending)); --s.pending->manifest.key.operation;
		s.pending->bytes.back()^=1;
		assert(!home_matches(sd,*s.pending));
	}
	std::puts("OK: late commit, departing wallet, confirmed/unconfirmed absent, inconsistent receipts and frozen intent");
}
} // namespace cz_map
int main() {
	cz_map::pages();
	cz_map::actions();
	cz_map::cancellations();
	cz_map::receipts();
}
