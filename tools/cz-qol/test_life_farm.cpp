// Copyright (c) rAthena Dev Teams - Licensed under GNU GPL
// Offline only. Compile from the rAthena root with g++ -std=c++17 -Isrc -Isrc/common
// -I3rdparty/{mysql/include,libconfig,rapidyaml/src,rapidyaml/ext/c4core/src}
// tools/cz-qol/test_life_farm.cpp -lz -o <test-binary>. No database/client library.
// Exercise the real commit coordinator, adapter, authorization and receipt parsers.
// The scripted driver checks call order, not SQL dialect or InnoDB behavior.
#ifdef NDEBUG
#error This fixture requires assertions
#endif
#include <cassert>
#include <cstdio>
#include <deque>
#include <zlib.h>
#include <char/cz_life_farm.hpp>

using namespace cz_save;
namespace farm = cz_char::farm_detail;
using Rows = std::vector<std::vector<std::string>>;
struct Step { std::string expected; Rows rows; int32 result; };
static std::deque<Step> steps;
static void expect(std::string text, Rows rows = {}, int32 result = SQL_SUCCESS) {
	steps.push_back({std::move(text),std::move(rows),result});
}
struct Sql { Rows rows; size_t cursor{}; bool pinned{}; } db;
Sql* sql_handle = &db;
Schema_Config schema_config{};
mmo_map_server map_server[MAX_MAP_SERVERS];
std::unordered_map<uint32,std::shared_ptr<mmo_charstatus>>& char_get_chardb() {
	static std::unordered_map<uint32,std::shared_ptr<mmo_charstatus>> cache;
	return cache;
}
static int32 step(Sql* sql, const std::string& statement) {
	assert(sql == &db && sql->pinned);
	if (steps.empty() || statement.find(steps.front().expected) == std::string::npos) {
		std::fprintf(stderr,"Expected [%s], got [%s]\n",steps.empty()?"end":steps.front().expected.c_str(),statement.c_str());
		std::abort();
	}
	auto next = std::move(steps.front());
	steps.pop_front();
	sql->rows = std::move(next.rows);
	sql->cursor = 0;
	return next.result;
}
bool Sql_BeginPinned(Sql* s) { assert(!s->pinned); return s->pinned = true; }
bool Sql_EndPinned(Sql* s, bool commit) {
	const bool success = step(s,commit ? "COMMIT" : "ROLLBACK") == SQL_SUCCESS;
	s->pinned = false;
	return success;
}
int32 Sql_QueryStr(Sql* s,const char* q) { return step(s,q); }
int32 Sql_Query(Sql* s,const char* q,...) {
	char text[4096];
	va_list args;
	va_start(args,q);
	int n = std::vsnprintf(text,sizeof(text),q,args);
	va_end(args);
	assert(n > 0 && size_t(n) < sizeof(text));
	return step(s,text);
}
uint64 Sql_LastInsertId(Sql*) { return 71; }
uint64 Sql_NumRowsAffected(Sql*) { return 1; }
uint64 Sql_NumRows(Sql* s) { return s->rows.size(); }
uint32 Sql_NumColumns(Sql* s) { return s->rows.at(0).size(); }
int32 Sql_NextRow(Sql* s) { return ++s->cursor <= s->rows.size() ? SQL_SUCCESS : SQL_NO_DATA; }
int32 Sql_GetData(Sql* s,size_t col,char** value,size_t* len) {
	auto& v = s->rows.at(s->cursor-1).at(col);
	*value = v.data();
	if (len) *len = v.size();
	return SQL_SUCCESS;
}
void Sql_FreeResult(Sql* s) { s->rows.clear(); }
void Sql_ShowDebug_(Sql*,const char*,unsigned long) {}
// Supply a synthetic 64-character driver result. No real SQL or hash backend.
StringBuf::StringBuf() = default;
StringBuf::~StringBuf() = default;
SqlStmt::SqlStmt(Sql& s) : owner(&s) {}
SqlStmt::~SqlStmt() = default;
int32 SqlStmt::PrepareStr(const char* q) { return step(owner,q); }
int32 SqlStmt::BindParam(size_t n,SqlDataType t,void*,size_t len) {
	assert(!n && t == SQLDT_BLOB && len == sizeof(FarmIntent)); return SQL_SUCCESS;
}
int32 SqlStmt::Execute() { return SQL_SUCCESS; }
int32 SqlStmt::BindColumn(size_t n,SqlDataType t,void* dst,size_t len,uint32*,int8*) {
	assert(!n && t == SQLDT_STRING && len == 65); std::memset(dst,'a',64); return SQL_SUCCESS;
}
int32 SqlStmt::NextRow() { return SQL_SUCCESS; }
unsigned long grfio_crc32(const unsigned char* bytes,uint32 len) { return crc32(0,bytes,len); }

static FarmIntent intent(FarmAction action) {
	FarmIntent f{};
	f.key = {11,22,3,8,10}; f.pack_version = 6; f.wallet = 90; f.capacity = 10000;
	f.protocol = farm_protocol; f.action = action;
	for (size_t i=0; i<std::size(f.limits); ++i) {
		const auto id = cz_life::rules::crops[i].id;
		f.limits[i] = {id,MAX_AMOUNT,farm_unit_weight(id)};
	}
	if (action == FarmAction::start) f.slot = f.choice = f.rounds[0] = 1;
	if (action == FarmAction::harvest) f.rounds[0] = f.rounds[1] = 1;
	assert(valid_farm(f));
	return f;
}
static void gate(bool query, bool replay = false) {
	expect(query ? "allow_life=1 OR 1=1" : "allow_life=1 OR 0=1",{{"1"}});
	expect("information_schema.TABLES",{{"cz_checkpoint_gate"},{"cz_checkpoint_account"},{"cz_checkpoint_container"},
		{"cz_checkpoint_receipt"},{"cz_life_round"},{"cz_life_item"},{"cz_life_progress"},{"cz_life_farm_legacy"},
		{"cz_life_receipt"},{"characters"},{"inventory"},{"registry"}});
	expect("SELECT epoch,revision",{{"3",replay?"11":"10",replay?"8":"7","22","99","77","0"}});
	expect("SELECT SHA2(?,256)");
}
static void migrated() {
	expect("SELECT FIELD(");
	expect("SELECT account_id,migration_state",{{"11","1","0","0","0","0","0","0","0","0","0"}});
}
static void begin(bool legacy = false) {
	gate(false);
	expect("FROM cz_life_receipt"); expect("FROM cz_checkpoint_receipt");
	expect("SELECT inventory_slots,zeny",{{"600","90"}});
	expect("SELECT revision FROM cz_checkpoint_container",{{"6"}});
	expect("r.operation_id=7 AND r.revision=10 AND r.flags=0",{{"164","185"}});
	if (legacy) return;
	migrated();
	expect("SAVEPOINT cz_farm_action");
}
static void ledger(int code, bool lost = false) {
	const bool credit = code == 1;
	if (credit) expect("UPDATE cz_checkpoint_container SET revision=revision+1");
	expect("UPDATE cz_checkpoint_account SET revision=revision+1,last_operation=8");
	expect(credit ? ",11,32,90,0,0,1)" : ",11,32,90,0,0,0)");
	expect(",11,"+std::to_string(credit ? 7 : 6)+",90,"+std::to_string(code)+",UNHEX(");
	expect("COMMIT",{},lost ? SQL_ERROR : SQL_SUCCESS);
}
static FarmReply run(const FarmIntent& f,Result expected,bool query = false) {
	FarmReply a{};
	const auto crc = checksum(farm::intent_bytes(f));
	const auto result = cz_char::commit_farm(5,f,crc,query,a,farm::authorize_farm);
	assert(steps.empty() && !db.pinned && result == expected && a.result == expected);
	if (expected == Result::committed) assert(valid_farm_reply(f,a,crc));
	return a;
}
static void replay(const FarmIntent& f,const FarmReply& a) {
	gate(true,true);
	const auto raw = std::string(reinterpret_cast<const char*>(&a),sizeof(a));
	expect("FROM cz_life_receipt",{{"22","1","11",std::to_string(a.pack_version),"90",std::to_string(a.code),raw}});
	expect("FROM cz_checkpoint_receipt",{{"22","1","11","32","90","0",farm_credit(f,a.code)?"1":"0","0"}});
	expect("COMMIT");
	const auto again = run(f,Result::committed,true);
	assert(!std::memcmp(&again,&a,sizeof(a)));
}
static void plot(int slot,int phase,int round = 1) {
	expect("slot_id="+std::to_string(slot)+" ORDER BY round_no",{{"11",std::to_string(round),"1",std::to_string(phase),
		"10","3610",phase==3?"4000":"0",slot==1?"1":"0","0","0","0","1","0","0","0"}});
}
static void reward() { expect("SELECT line_no,item_id,amount",{{"1","515","7"}}); }
static void prepare(int slot) { plot(slot,1); reward(); expect("UPDATE cz_life_round SET phase=2"); }
// Drive the same admission hook as a real start. Exactly one pack read is
// allowed; a refused start must not touch attempts, inventory or the wallet.
static void field_starts() {
	using namespace cz_life;
	const auto limits = [](const auto& table) {
		assets::Input in{90,100,{}};
		for (const auto& drop : table)
			if (drop.id) in.items.emplace(drop.id,assets::Limit{10,10});
		return in;
	};
	const auto attempt = [](Source source, const assets::Input& in, Code expected,
		t_itemid id, int amount, bool favorite = false, int wallet = 90) {
		const Tx tx{&db,11,22};
		assets::Policy policy;
		policy.admit = [](const Tx&, const cz_life::Key&, uint32, bool) { return Admission::ok; };
		policy.access = [&](const Tx&, const item& row) {
			assert(row.id ? row.id == 7 && row.nameid == id && row.amount == amount : row.amount == 1);
			return Admission::ok;
		};
		assets::Adapter adapter(tx,90,in,policy);
		assert(Sql_BeginPinned(&db));
		expect("FROM cz_life_round"); expect("FROM cz_life_progress");
		expect("SELECT inventory_slots,zeny",{{"2",std::to_string(wallet)}});
		if (wallet == 90) {
			std::vector<std::string> row(11 + MAX_SLOTS + 3*MAX_ITEM_RDM_OPT + 2,"0");
			row[0] = "7"; row[1] = std::to_string(id); row[2] = std::to_string(amount); row[4] = "1";
			if (favorite) row[row.size()-2] = "1";
			expect("ORDER BY s.id LIMIT 3",{row});
		}
		if (expected == Code::ok) {
			expect("INSERT INTO cz_life_progress"); expect("INSERT INTO cz_life_round");
			// A fishing miss writes no item. Preview and restore the same random stream.
			const auto saved = generator;
			if (cz_life::detail::draw(source,0,0,0).count) expect("INSERT INTO cz_life_item");
			generator = saved;
		}
		expect("ROLLBACK");
		assert(start(tx,{source,1,1},0,adapter.hooks()) == expected);
		assert(adapter.wallet() == 90 && adapter.weight() == in.weight && adapter.deltas().empty());
		assert(Sql_EndPinned(&db,false) && steps.empty());
	};
	// One free slot and exactly one drop's weight. No limits for the other job.
	auto herb = limits(rules::herb), mine = limits(rules::mine), fish = limits(rules::fish);
	attempt(Source::herb,herb,Code::ok,1002,10);
	attempt(Source::mine,mine,Code::ok,1002,9); // fits one, not five
	attempt(Source::herb,herb,Code::insufficient,706,10); // last candidate's stack is full
	attempt(Source::herb,herb,Code::error,706,9,true); // protected destination, even with a free slot
	attempt(Source::mine,mine,Code::error,1002,9,false,89); // wallet drift
	mine.items.at(7053).unit_weight = 11;
	attempt(Source::mine,mine,Code::insufficient,507,9);
	fish.items.at(579).unit_weight = 1;
	attempt(Source::fish,fish,Code::ok,507,9); // 579 x10 and each catch fit, not together
	attempt(Source::fish,fish,Code::insufficient,579,1); // 579 x1 fits, x10 does not
	attempt(Source::fish,fish,Code::insufficient,603,10); // 579 x10 fits but one catch cannot
	std::puts("OK: independent herb, mine and fish capacity probes, one snapshot, no charge on refusal");
}

int main() {
	std::strcpy(schema_config.char_db,"characters"); std::strcpy(schema_config.inventory_db,"inventory");
	field_starts();
	std::strcpy(schema_config.char_reg_num_table,"registry");
	map_server[0] = {5,99,77,0,{},true};
	const auto seed = intent(FarmAction::start);
	begin(); expect("slot_id=1 ORDER BY round_no"); migrated();
	expect("ROLLBACK TO SAVEPOINT cz_farm_action"); ledger(-2);
	auto a = run(seed,Result::committed);
	assert(a.code == -2 && a.wallet == 90 && a.pack_version == 6);
	replay(seed,a);
	a.plots[1].gain = 1; assert(!valid_farm_reply(seed,a,a.checksum));
	a.plots[1] = {}; ++a.wallet; assert(!valid_farm_reply(seed,a,a.checksum));
	const auto status = intent(FarmAction::status);
	begin(true); expect("SELECT FIELD(",{{"1","1"},{"2","10"},{"7","10"}});
	expect("SELECT account_id,migration_state"); expect("INSERT INTO cz_life_farm_legacy");
	expect("SET migration_state=2"); ledger(-3);
	a = run(status,Result::committed); assert(a.code == -3); replay(status,a);
	auto harvest = intent(FarmAction::harvest);
	begin(); prepare(1); plot(2,1,2); expect("ROLLBACK TO SAVEPOINT cz_farm_action"); ledger(-4);
	a = run(harvest,Result::committed); assert(a.code == -4 && farm_empty_plots(a)); replay(harvest,a);
	begin(); prepare(1); plot(2,1,2); expect("ROLLBACK TO SAVEPOINT cz_farm_action",{},SQL_ERROR); expect("ROLLBACK");
	run(harvest,Result::retry);
	std::puts("OK: signed replay, blocked migration, partial preparation rewind, failed savepoint rollback");
	std::array<FarmPlot,3> before{{{1,515,0,0,0,1},{1,515,0,0,0,0},{}}};
	for (bool full : {true,false}) {
		harvest.capacity = full ? 319 : 320; // 9 watered + 7 ordinary, merged into one stack
		begin(); prepare(1); prepare(2);
		expect("SELECT inventory_slots,zeny",{{"600","90"}}); expect("ORDER BY s.id LIMIT 601");
		if (!full) {
			expect("VALUES (22,515,16,1)");
			expect("SET phase=3,closed_at="); expect("SET phase=3,closed_at=");
		}
		for (int slot : {1,2}) { plot(slot,full?2:3); if (full) reward(); }
		expect("slot_id=3 ORDER BY round_no"); ledger(full?2:1);
		a = run(harvest,Result::committed); assert(a.code == (full?2:1));
		assert(farm_transition(harvest,a,before) && a.pack_version == (full?6:7));
		replay(harvest,a);
		if (full) {
			assert(a.plots[0].due == 9 && a.plots[1].due == 7 && !a.plots[0].gain);
			++a.pack_version; assert(!valid_farm_reply(harvest,a,a.checksum));
		} else {
			assert(a.plots[0].gain == 9 && a.plots[1].gain == 7);
			a.plots[0].gain = 8; assert(!farm_transition(harvest,a,before));
		}
	}
	std::puts("OK: exact watering, full batch pending, merged credit at capacity, no repeat writes on lookup");
	gate(true); expect("FROM cz_life_receipt"); expect("FROM cz_checkpoint_receipt"); expect("ROLLBACK");
	a = run(seed,Result::absent,true);
	assert(farm_not_committed(seed,a,a.checksum,true) && !farm_not_committed(seed,a,a.checksum,false));
	a.result = Result::stale; a.code = -4; a.wallet = seed.wallet;
	assert(!farm_not_committed(seed,a,a.checksum,false));
	begin(); prepare(1); plot(2,1,2); expect("ROLLBACK TO SAVEPOINT cz_farm_action"); ledger(-4,true);
	a = run(harvest,Result::retry); assert(!farm_not_committed(harvest,a,a.checksum,false));
	std::puts("OK: absent requires lookup, stale fence and uncertain commit cannot unlock");
}
