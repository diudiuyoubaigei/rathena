// Offline map-side payout lifecycle. Compile like test_life_farm.cpp (-lz).
// Use the production State and payout implementation. No sockets or SQL.
#ifdef NDEBUG
#error This fixture requires assertions
#endif
#include <cassert>
#include <cstdio>
#include <cstring>
#include <map>
#include <string>
#include <zlib.h>
#include <map/cz_checkpoint.hpp>

unsigned long grfio_crc32(const unsigned char* data,uint32 n) { return crc32(0,data,n); }
enum { RUN, RERUNLINE, CSAVE_INVENTORY=4, CSAVE_CART=8, SP_ZENY=16 };
struct script_state {
	int32 rid=11, pos=81, state=RUN;
	uint64 desk_ticket=8;
	std::map<std::string,int64> preview;
};
struct ItemPolicy {
	item_types type=IT_ETC;
	struct { bool available=true, guid=false, group=false, autoequip=false, bindOnEquip=false, broadcast=false;
		struct { bool trade=false, auction=false; } trade_restriction; } flag;
	struct { bool inventory=true; uint16 amount=10; } stack;
	bool equip_script=false, unequip_script=false;
	uint32 weight=10;
};
struct ItemDB {
	std::shared_ptr<ItemPolicy> def=std::make_shared<ItemPolicy>();
	std::shared_ptr<ItemPolicy> find(uint32 id) { return id==909 ? def : nullptr; }
} item_db;
class map_session_data {
public:
	cz_map::State checkpoint;
	mmo_charstatus status{};
	script_state script{};
	script_state* st=&script;
	int16 m=3, x=176, y=189;
	int32 bank_vault=20;
	s_storage inventory{};
	ItemPolicy* inventory_data[MAX_INVENTORY]{};
	uint32 weight=0, max_weight=100;
	int loads=0, lists=0;
	bool materials=false, trade=false;
	int last_update=0;
	struct { bool prevend=false; } state;
	bool online=true, eligible=true;
	int writes=0, updates=0, advanced=0, result=0;
};
namespace cz_map {
using namespace cz_save;
static map_session_data* live;
static t_tick now;
static t_tick gettick() { return now; }
static map_session_data* map_id2sd(int32 id) { return live && id == 11 ? live : nullptr; }
static map_session_data* locate(const Key& k) { return live && k.aid==11 && k.cid==22 && k.epoch==3 ? live : nullptr; }
static void setd_sub_num(script_state* st, map_session_data* sd, const char* name, int32 index, int64 value, void* ref) {
	assert(st==live->st && !sd && !index && !ref);
	st->preview[name]=value;
}
static bool desk_bound(const map_session_data& sd,const Desk& d) { return sd.st && sd.st->desk_ticket==d.ticket && d.sent.key.epoch == sd.checkpoint.session.epoch; }
static bool web_online(const map_session_data& sd) { return sd.online && !sd.checkpoint.departing; }
static bool npc_asset_online(const map_session_data& sd) { return web_online(sd); }
static bool desk_present(const map_session_data& sd,const script_state& st) { return sd.st==&st && sd.online; }
static bool npc_asset_scene(const map_session_data& sd) { return sd.eligible && !sd.checkpoint.pending; }
static void pc_makesavestatus(map_session_data* sd) {
	std::strcpy(sd->status.last_point.map,"prontera");
	sd->status.last_point.x = sd->x;
	sd->status.last_point.y = sd->y;
}
static Key key(map_session_data& sd) { return {11,22,3,++sd.checkpoint.next,sd.checkpoint.session.revision}; }
bool save(map_session_data& sd,int32 flags) {
	auto& s=sd.checkpoint;
	assert(flags==(CSAVE_INVENTORY|CSAVE_CART) && s.frozen() && s.busy() && !s.pending);
	s.pending=std::make_unique<Pending>();
	s.pending->manifest={key(sd),0,3,0,sd.bank_vault,0};
	return true;
}
static void hold(map_session_data& sd) { sd.checkpoint.held=true; }
static void advance(map_session_data& sd) { assert(!sd.checkpoint.payout && !sd.checkpoint.pending); ++sd.advanced; }
static bool transmit(Pending& p,bool check) {
	assert(!check && p.manifest.flags==market_flag && live->checkpoint.payout->sent);
	assert(p.crc==checksum(p.bytes) && p.manifest.key.expected==11 && p.manifest.key.operation==10);
	++live->writes;
	return true;
}
// Socket, native item DB and slot-placement boundaries; test one canonical stack.
constexpr int SP_WEIGHT=17, ADDITEM_SUCCESS=0;
static bool itemdb_cantrade(const item*,int,int) { return true; }
static bool itemdb_canauction(const item*,int) { return true; }
static bool itemdb_isstackable2(ItemPolicy*) { return true; }
static int pc_inventory_destination(const item* bag, uint16 capacity, const item&, int32 amount,ItemPolicy* data,int16& index) {
	assert(capacity==MAX_INVENTORY);
	index=0;
	return bag[0].amount+amount > data->stack.amount ? 1 : ADDITEM_SUCCESS;
}
static bool match_inventory(s_storage& expected,s_storage& actual,uint32& weight) {
	const auto& e=expected.u.items_inventory[0];
	weight=e.amount*10;
	return actual.amount==(e.nameid ? 1 : 0) && equivalent(e,actual.u.items_inventory[0]);
}
static bool has_read(const State& s) { return s.reads[pack].request.key.operation; }
static bool send_read(Read& q) {
	assert(q.request.target.version==22 && q.request.key.expected==12 && q.request.target.kind==TABLE_INVENTORY);
	++live->loads;
	return true;
}
static void pc_setinventorydata(map_session_data& sd) { sd.inventory_data[0]=item_db.def.get(); }
static void clif_inventorylist(map_session_data* sd) { ++sd->lists; }
static void clif_equipswitch_list(map_session_data*) {}
static void pc_updateweightstatus(map_session_data&) {}
static void pc_show_questinfo(map_session_data*) {}
static void clif_updatestatus(map_session_data& sd,int32 type) {
	if (sd.trade) sd.last_update=type;
	else if (sd.materials) assert(type==SP_WEIGHT && sd.weight==100 && sd.status.zeny==1000);
	else assert(type==SP_ZENY && sd.status.zeny==99000);
	++sd.updates;
}
static void pc_close_npc(map_session_data* sd,int) { sd->st=nullptr; }
static void run_script_main(script_state* st) {
	live->result=live->trade ? market_confirm(*st) : live->materials ? payout_call(*st,1,4,4,909) : payout_call(*st,1,98000,2);
	assert(!live->checkpoint.frozen() && !st->desk_ticket);
}
#include <map/cz_market_material.inc>
#include <map/cz_market_payout.inc>

static void setup(map_session_data& sd) {
	live=&sd;
	now=5000;
	sd.status.account_id=11; sd.status.char_id=22; sd.status.zeny=1000;
	auto& s=sd.checkpoint;
	s.session.epoch=3; s.session.revision=10; s.next=8;
	s.desk=std::make_unique<Desk>();
	auto& d=*s.desk;
	d.sent.key={11,22,3,8,10}; d.sent.mode=cz_desk::Mode::claims; d.sent.format=cz_desk::protocol;
	d.page.query=d.sent; d.page.count=1; d.ticket=8; d.started=1000; d.shown_wallet=1000;
	d.page.rows[0]={7,1,5000000011ULL,0,0,98000,0,0,0,2,0,0};
}
static void start(map_session_data& sd) {
	setup(sd);
	assert(payout_call(sd.script,1,98000,2)==desk_wait);
	sd.script.state=RERUNLINE;
	assert(payout_call(sd.script,1,98000,2)==desk_wait && !sd.writes);
	auto& s=sd.checkpoint;
	assert(payout_matches(sd,*s.pending) && !s.payout->sent);
	s.session.revision=11; s.pending.reset();
}
static Receipt submit(map_session_data& sd) {
	start(sd);
	payout_after_save(sd);
	auto& s=sd.checkpoint;
	assert(s.pending && payout_matches(sd,*s.pending) && sd.writes==1);
	assert(payout_call(sd.script,1,98000,2)==desk_wait && sd.writes==1);
	assert(sd.status.zeny==1000 && s.frozen());
	return {s.payout->key,12,s.pending->crc,99000,20,Result::committed,0};
}
static void material_cases() {
	for (int mode=0;mode<10;++mode) {
		map_session_data sd;
		setup(sd);
		sd.materials=true;
		sd.status.inventory_slots=MAX_INVENTORY;
		sd.inventory.type=TABLE_INVENTORY; sd.inventory.id=22; sd.inventory.amount=1;
		sd.inventory_data[0]=item_db.def.get();
		auto& material=sd.inventory.u.items_inventory[0];
		material.nameid=909; material.amount=6; material.identify=1; material.id=91;
		sd.weight=60;
		auto& s=sd.checkpoint;
		s.version[pack]=20;
		s.desk->page.rows[0]={15,2,5000000011ULL,0,909,4,0,0,0,4,0,0,1};
		assert(payout_call(sd.script,1,4,4)==-3 && payout_call(sd.script,1,4,4,984)==-3);
		if (mode==0) material.favorite=1;
		if (mode==1) --sd.max_weight;
		if (mode==2) item_db.def->flag.trade_restriction.auction=true;
		if (mode==3) { ++material.amount; sd.weight+=10; }
		if (mode<4) {
			assert(payout_call(sd.script,1,4,4,909)==-10 && !s.pending && !sd.writes);
			item_db.def->flag.trade_restriction.auction=false;
			continue;
		}
		assert(payout_call(sd.script,1,4,4,909)==desk_wait && s.busy() && s.frozen());
		sd.script.state=RERUNLINE;
		s.session.revision=11; s.version[pack]=21; s.pending.reset();
		if (mode==4) ++material.amount;
		if (mode==5) item_db.def->flag.available=false;
		payout_after_save(sd);
		if (mode==4 || mode==5) {
			assert(!s.payout && !sd.writes && sd.result==-3);
			item_db.def->flag.available=true;
			continue;
		}
		assert(s.pending && payout_matches(sd,*s.pending) && sd.writes==1);
		if (mode==6) { sd.online=false; sd.st=nullptr; s.departing=std::make_unique<mmo_charstatus>(sd.status); }
		const Receipt ack{s.payout->key,12,s.pending->crc,1000,20,Result::committed,0};
		payout_received(sd,ack);
		assert(!s.pending && sd.loads==1 && s.payout->loading && s.frozen() && s.reconciling);
		assert(!sd.result && !sd.lists && material.amount==6 && sd.status.zeny==1000);
		Loaded load{s.reads[pack].request,22,Result::committed};
		auto snapshot=sd.inventory;
		snapshot.u.items_inventory[0].amount=10;
		if (mode==7) ++load.version;
		if (mode==8) --snapshot.u.items_inventory[0].amount;
		if (mode==7 || mode==8) {
			assert(!material_apply(sd,pack,load,snapshot) && material.amount==6 && s.frozen() && !sd.result);
			continue;
		}
		assert(material_apply(sd,pack,load,snapshot));
		payout_finish(sd,1);
		assert(!s.payout && !has_read(s) && s.version[pack]==22 && material.amount==10 && sd.weight==100);
		assert(sd.writes==1 && sd.status.zeny==1000 && sd.advanced==1);
		assert(mode==6 ? !sd.lists && !sd.result : sd.lists==1 && sd.result==1);
	}
	std::puts("market materials: actual precheck and continuation, 10 scenarios including departure, stale bag and wrong successor passed");
}
static void trade_setup(map_session_data& sd, uint8 kind, bool post) {
	setup(sd);
	sd.trade=true;
	sd.status.inventory_slots=MAX_INVENTORY;
	sd.inventory.type=TABLE_INVENTORY; sd.inventory.id=22; sd.inventory.amount=1;
	sd.inventory_data[0]=item_db.def.get();
	auto& it=sd.inventory.u.items_inventory[0];
	it.nameid=909; it.amount=6; it.identify=1; it.id=91;
	sd.weight=60;
	auto& s=sd.checkpoint;
	s.version[pack]=20;
	auto& d=*s.desk;
	d.sent.mode=cz_desk::Mode::all;
	d.sent.filter=post ? 909 : 0;
	d.page.query=d.sent;
	d.page.count=post ? 0 : 1;
	d.page.rows[0]={501,4,501,2000000000,909,6,125,0,0,kind,0,0,1};
	auto& r=d.page.rows[0];
	if (kind==2) { r.price=17; r.gross=34; }
	if (kind==3) { r.step=25; r.high=150; }
}
static void confirmed(map_session_data& sd) {
	auto& s=sd.checkpoint;
	assert(!sd.writes && !s.pending && !s.frozen() && sd.status.zeny==1000);
	assert(market_confirm(sd.script)==desk_wait && s.frozen() && !s.desk->quote.trade.kind);
	sd.script.state=RERUNLINE;
	assert(market_confirm(sd.script)==desk_wait && !sd.writes && payout_matches(sd,*s.pending));
	assert(payout_call(sd.script,1,98000,2)==-3 && s.payout);
	s.session.revision=11; s.version[pack]=21; s.pending.reset();
}
static void trade_cases() {
	// Exact cost, inventory delta, incremental fee and proceeds, independent
	// of the production arithmetic. Same order id must not mean same action.
	struct Case { uint8 kind; bool post; int qty,price,step,cost,units,fee,net; };
	const Case cases[]={
		{1,true,4,1250,0,0,4,25,1225}, {2,true,6,125,0,750,0,0,0}, {3,true,6,125,25,0,6,2,123},
		{1,false,6,125,0,125,0,0,0}, {2,false,2,17,0,0,2,1,33}, {3,false,6,175,0,175,0,0,0}
	};
	for (const auto& c : cases) {
		map_session_data sd;
		trade_setup(sd,c.kind,c.post);
		auto& s=sd.checkpoint;
		auto& it=sd.inventory.u.items_inventory[0];
		assert(market_confirm(sd.script)==-3);
		assert(market_quote(sd.script,c.kind,!c.post,909,c.qty,c.price,c.step,c.post ? 72 : 0)==1);
		const auto& v=sd.script.preview;
		assert(v.at(".@mk_wallet")==1000 && v.at(".@mk_cost")==c.cost && v.at(".@mk_units")==c.units &&
			v.at(".@mk_fee")==c.fee && v.at(".@mk_net")==c.net && v.at(".@mk_owned")== (c.units ? 6 : 0));
		assert(it.amount==6 && s.next==8 && !s.payout);
		confirmed(sd);
		payout_after_save(sd);
		assert(sd.writes==1 && s.pending && s.frozen() && payout_matches(sd,*s.pending));
		assert(market_confirm(sd.script)==desk_wait && sd.writes==1 && !sd.loads && !sd.result);
		assert(valid_counter(s.payout->intent) && !valid_payout(s.payout->intent));
		assert(s.payout->intent.trade.kind==c.kind && bool(s.payout->before)==bool(c.units));
		assert(s.payout->intent.order==(c.post ? 0 : 501) && s.payout->intent.pack_version==(c.units ? 21 : 0));
		assert(sd.status.zeny==1000 && sd.weight==60 && it.amount==6);
		const Receipt ack{s.payout->key,12,s.pending->crc,1000-c.cost,20,Result::committed,0};
		payout_received(sd,ack);
		if (c.units) {
			assert(sd.loads==1 && !sd.result && s.payout->loading && s.frozen() && !s.pending && it.amount==6);
			Loaded load{s.reads[pack].request,22,Result::committed};
			auto snapshot=sd.inventory;
			assert(!material_apply(sd,pack,load,snapshot) && !sd.result && it.amount==6);
			if (c.units==6) { snapshot.amount=0; snapshot.u.items_inventory[0]={}; }
			else snapshot.u.items_inventory[0].amount=6-c.units;
			assert(material_apply(sd,pack,load,snapshot));
			payout_finish(sd,1);
			assert(sd.last_update==SP_WEIGHT && sd.lists==1 && s.version[pack]==22);
			assert((c.units==6)==!it.nameid);
		} else assert(!sd.loads && !sd.lists && sd.last_update==SP_ZENY && s.version[pack]==21);
		assert(!s.frozen() && !s.pending && !s.payout && sd.result==1 && sd.updates==1 && sd.advanced==1);
		assert(it.amount==6-c.units && sd.weight==uint32(60-10*c.units) && sd.status.zeny==1000-c.cost);
		assert(market_confirm(sd.script)==-3 && sd.writes==1 && s.session.revision==12);
	}
	for (int test=0; test<14; ++test) {
		map_session_data sd;
		trade_setup(sd,1,true);
		auto& s=sd.checkpoint;
		auto& it=sd.inventory.u.items_inventory[0];
		assert(market_quote(sd.script,1,0,909,4,1250,0,24)==1);
		switch (test) {
			case 0: it.favorite=1; break;
			case 1: it.unique_id=888; break;
			case 2: it.bound=1; break;
			case 3: it.amount=3; sd.weight=30; break;
			case 4: sd.inventory.u.items_inventory[1]=it; sd.inventory_data[1]=sd.inventory_data[0]; sd.weight=120; break;
			case 5: it.amount=5; sd.weight=50; break;
			case 6: ++s.version[pack]; break;
			case 7: ++sd.status.zeny; break;
			case 8: now=31000; break;
			case 9: ++sd.script.desk_ticket; break;
			case 10: s.desk->page.query.filter=756; break;
			case 11: item_db.def->flag.trade_restriction.trade=true; break;
			case 12: assert(market_quote(sd.script,1,0,909,4,1250,1,24)==-3); break;
			case 13: sd.eligible=false; break;
		}
		assert(market_confirm(sd.script)<0 && !s.pending && !sd.writes && !s.frozen());
		item_db.def->flag.trade_restriction.trade=false;
	}
	for (int test=0; test<12; ++test) {
		map_session_data sd;
		trade_setup(sd,2,true);
		auto& s=sd.checkpoint;
		assert(market_quote(sd.script,2,0,909,6,167,0,24)==-9);
		assert(market_quote(sd.script,2,0,909,6,125,0,24)==1);
		confirmed(sd);
		if (test==0) ++s.desk->page.query.filter;
		if (test==1) s.payout->cancelled=true;
		if (test==2) item_db.def->flag.available=false;
		payout_after_save(sd);
		item_db.def->flag.available=true;
		if (test<3) { assert(!sd.writes && sd.result==-3 && !s.frozen()); continue; }
		assert(sd.writes==1 && s.pending && s.payout);
		Receipt ack{s.payout->key,0,s.pending->crc,0,0,Result::changed,0};
		if (test==3) ack.result=Result::denied;
		if (test==4) ack.result=Result::market_limit;
		if (test==5) ack.result=Result::full;
		if (test==6) { ack.result=Result::absent; s.pending->checking=true; }
		if (test>=8) {
			ack.result=Result::committed; ack.revision=12; ack.bank=20; ack.wallet=250;
			if (test==8) ack.wallet=1000;
			if (test==9) ++ack.wallet;
			if (test==10) { s.payout->timed_out=true; s.pending->checking=true; s.reconciling=true; }
			if (test==11) { sd.online=false; sd.st=nullptr; s.departing=std::make_unique<mmo_charstatus>(sd.status); }
		}
		assert(payout_matches(sd,*s.pending));
		payout_received(sd,ack);
		assert(sd.writes==1 && !sd.loads && sd.inventory.u.items_inventory[0].amount==6);
		if (test==8 || test==9) { assert(s.held && s.frozen() && !sd.result && sd.status.zeny==1000); continue; }
		assert(!s.held && !s.payout && !s.pending && sd.status.zeny==(test>=10 ? 250 : 1000));
		const int results[]={-2,-11,-9,-1,-3,0,0,1,0};
		assert(sd.result==results[test-3]);
		if (test==11) assert(s.departing->zeny==250 && !sd.updates);
	}
	{
		map_session_data sd;
		trade_setup(sd,2,false);
		auto& row=sd.checkpoint.desk->page.rows[0];
		row.gross=49; row.price=1;
		assert(market_quote(sd.script,2,1,909,1,1,0,0)==-12);
		assert(market_quote(sd.script,2,1,909,2,1,0,0)==1);
		row.gross=48;
		assert(market_confirm(sd.script)==-3 && !sd.writes);
	}
	{
		map_session_data sd;
		trade_setup(sd,3,false);
		assert(market_quote(sd.script,3,1,909,6,174,0,0)==-3);
		assert(market_quote(sd.script,3,1,909,6,175,0,0)==1);
		confirmed(sd);
		++sd.checkpoint.desk->page.rows[0].version;
		payout_after_save(sd);
		assert(sd.result==-3 && !sd.writes && !sd.checkpoint.frozen());
	}
	std::puts("market trades: 6 confirmed flows, 14 changed previews, 12 recovery/gate scenarios, fee boundary and stale bid passed");
}
static void exercise() {
	{
		map_session_data sd;
		setup(sd);
		assert(payout_call(sd.script,1,97000,2)==-3);
		assert(payout_call(sd.script,1,98000,3)==-3);
		++sd.status.zeny;
		assert(payout_call(sd.script,1,98000,2)==-3);
		sd.checkpoint.desk->shown_wallet=sd.status.zeny=MAX_ZENY-97999;
		assert(payout_call(sd.script,1,98000,2)==-9);
		now=31000;
		assert(payout_call(sd.script,1,98000,2)==-3 && !sd.writes && !sd.checkpoint.pending);
	}
	for (int scenario=0;scenario<9;++scenario) {
		map_session_data sd;
		start(sd);
		switch (scenario) {
			case 0: ++sd.x; break;
			case 1: ++sd.script.pos; break;
			case 2: sd.st=nullptr; break;
			case 3: sd.eligible=false; break;
			case 4: sd.checkpoint.payout->cancelled=true; break;
			case 5: ++sd.checkpoint.desk->page.rows[0].version; break;
			case 6: now=31000; break;
			case 7: ++sd.script.desk_ticket; break;
			case 8: sd.checkpoint.departing=std::make_unique<mmo_charstatus>(sd.status); break;
		}
		payout_after_save(sd);
		assert(!sd.writes && !sd.checkpoint.payout && !sd.checkpoint.pending && sd.advanced==1 && sd.status.zeny==1000);
	}
	for (int scenario=0;scenario<6;++scenario) {
		map_session_data sd;
		auto ack=submit(sd);
		auto& s=sd.checkpoint;
		if (scenario==0) {
			s.payout->timed_out=true; s.reconciling=true; s.pending->checking=true;
		} else if (scenario==1) {
			sd.online=false; sd.st=nullptr; s.departing=std::make_unique<mmo_charstatus>(sd.status);
		} else if (scenario==2) sd.st=nullptr;
		else {
			ack={s.payout->key,0,s.pending->crc,0,0,scenario==3?Result::absent:scenario==4?Result::changed:Result::full,0};
			s.pending->checking=scenario==3;
		}
		assert(payout_matches(sd,*s.pending));
		payout_received(sd,ack);
		assert(sd.writes==1 && sd.advanced==1 && !s.pending && !s.payout && !s.held && !s.reconciling);
		assert(s.session.revision==(scenario<3 ? 12u : 11u) && sd.status.zeny==(scenario<3 ? 99000 : 1000));
		assert(sd.result==(scenario==0 ? 1 : scenario<3 ? 0 : scenario==3 ? -1 : scenario==4 ? -3 : -9));
		if (scenario==1) assert(s.departing->zeny==99000 && !sd.updates);
		if (scenario==0) assert(sd.updates==1 && payout_call(sd.script,1,98000,2)==-3 && sd.writes==1);
	}
	for (int scenario=0;scenario<5;++scenario) {
		map_session_data sd;
		auto ack=submit(sd);
		auto& s=sd.checkpoint;
		if (scenario==0) ++ack.bank;
		if (scenario==1) ++ack.wallet;
		if (scenario==2) ++ack.revision;
		if (scenario==3) ack={ack.key,0,ack.checksum,0,0,Result::absent,0};
		if (scenario==4) ack.touched=1;
		payout_received(sd,ack);
		assert(s.held && s.pending && s.payout && !sd.result && sd.status.zeny==1000 && sd.writes==1);
	}
}
} // namespace cz_map
int main() {
	cz_map::exercise();
	cz_map::material_cases();
	cz_map::trade_cases();
	std::puts("market payout: original page, pre-save cancellation, single submit, late ACK, departing wallet, absent and invalid replies passed (isolated map)");
}
