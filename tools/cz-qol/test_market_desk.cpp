// Copyright (c) rAthena Dev Teams - Licensed under GNU GPL
// Offline only. From the rAthena root: g++ -std=c++17 -Isrc/common -Isrc
// -I3rdparty/{mysql/include,libconfig,rapidyaml/src,rapidyaml/ext/c4core/src}
// tools/cz-qol/test_market_desk.cpp -lz -o <test-binary>. No SQL client library.
// Script the driver and caller-owned transaction, not SQL dialect or InnoDB locks.
#ifdef NDEBUG
#error This fixture requires assertions
#endif
#include <cassert>
#include <cstdio>
#include <cstdlib>
#include <deque>
#include <functional>
#include <map>
#include <char/cz_market_desk.hpp>
#include <char/cz_market_payout.hpp>
#include <char/cz_market_trade.hpp>

using namespace cz_desk;
using Fields = std::vector<std::string>;
using Rows = std::vector<Fields>;
// The original isolated payout scripts use one wallet/balance. The round trips
// also keep each character's assets and the actual rows visible to each claimant.
struct Assets { int32 wallet; uint16 stock; };
struct Delivery { Party to; Fields row; };
struct Ledger {
	Rows open;
	unsigned claims = 0;
	int32 wallet = 0;
	uint32 balance = 0;
	unsigned materials = 0;
	Fields goods{}; // immutable item columns retained when the order closes
	std::map<uint32,Assets> actors{};
	std::map<uint64,Delivery> pending{};
};
struct Step {
	std::string sql;
	Rows rows{};
	uint64 affected = 0;
	int32 result = SQL_SUCCESS;
	std::function<void(Ledger&)> apply{}; // only after an exact, successful one-row write
};
struct Sql {
	std::deque<Step> steps;
	Ledger staged;
	Rows rows;
	size_t cursor = 0;
	uint64 affected = 0;
	~Sql() { assert(steps.empty() && rows.empty()); }
};
int32 Sql_QueryStr(Sql* db, const char* sql) {
	if (db->steps.empty() || db->steps.front().sql != sql) {
		std::fprintf(stderr,"Expected [%s], got [%s]\n",db->steps.empty() ? "end" : db->steps.front().sql.c_str(),sql);
		std::abort();
	}
	auto step = std::move(db->steps.front());
	db->steps.pop_front();
	db->rows = std::move(step.rows);
	db->cursor = 0;
	db->affected = step.affected;
	if (step.affected) {
		assert(step.result == SQL_SUCCESS && step.affected == 1);
		if (step.apply) {
			step.apply(db->staged);
		} else if (step.sql.rfind("UPDATE `fixture_char` SET zeny=",0) == 0) {
			db->staged.wallet = std::stoi(step.sql.substr(step.sql.find('=')+1));
		} else if (step.sql.rfind("UPDATE cz_market_claims SET version=version+1,balance=0 ",0) == 0) {
			assert(db->staged.balance);
			db->staged.balance = 0;
		} else if (step.sql.rfind("UPDATE `fixture_bag` ",0) == 0 || step.sql.rfind("INSERT INTO `fixture_bag` ",0) == 0) {
			++db->staged.materials;
		} else if (step.sql.rfind("UPDATE ",0) == 0) {
			assert(db->staged.open.size() == 1);
			db->staged.open.clear();
		} else {
			assert(step.sql.rfind("INSERT ",0) == 0 && db->staged.open.empty());
			++db->staged.claims;
		}
	}
	return step.result;
}
uint64 Sql_LastInsertId(Sql*) { return 71; }
uint64 Sql_NumRowsAffected(Sql* db) { return db->affected; }
uint32 Sql_NumColumns(Sql* db) { return db->rows.at(db->cursor-1).size(); }
int32 Sql_NextRow(Sql* db) { return ++db->cursor <= db->rows.size() ? SQL_SUCCESS : SQL_NO_DATA; }
int32 Sql_GetData(Sql* db, size_t col, char** data, size_t* len) {
	auto& row = db->rows.at(db->cursor-1);
	if (col >= row.size()) return SQL_ERROR;
	*data = row[col].data();
	*len = row[col].size();
	return SQL_SUCCESS;
}
void Sql_FreeResult(Sql* db) { db->rows.clear(); }

static constexpr Party me{11,22}, other{33,44};
static constexpr uint64 lot = 5000000011ULL;
static Request query(Mode mode, Party viewer = me) {
	Request q{};
	q.key = {viewer.account_id,viewer.char_id,3,8,10};
	q.format = protocol;
	q.mode = mode;
	if (mode == Mode::cancel || mode == Mode::receipt) { q.order = lot; q.version = 7; }
	assert(valid(q));
	return q;
}

// Raw SELECT columns, including the original item snapshot, not decoded Listings.
static Fields with_item(std::initializer_list<uint64> prefix, uint32 id = 501, uint32 quantity = 5) {
	Fields row;
	for (auto n : prefix) row.push_back(std::to_string(n));
	row.insert(row.end(),{std::to_string(quantity),"1",std::to_string(id),"1"});
	row.resize(row.size()+24,"0"); // refine through option_parm4
	return row;
}
static Fields listing(uint64 id, Party owner = me, bool due = false) {
	return with_item({id,7,owner.account_id,owner.char_id,0,0,due ? 1u : 4000000000u,1,500,0,0,0,0,5,due});
}
static Fields partial_request() { // 6 of 10 already filled at 100000 each
	return with_item({lot,7,11,22,0,0,4000000000u,2,100000,0,400000,600000,12000,4,0},909,10);
}
static Fields auction(uint64 id, Party owner, Party bidder) {
	return with_item({id,7,owner.account_id,owner.char_id,bidder.account_id,bidder.char_id,4000000000u,
		3,500,10,650,0,0,5,0});
}
static const std::string orders = std::string("SELECT ") + cz_market::detail::party_columns +
	",kind,price,bid_step,held_zeny,gross_zeny,fee_zeny,remaining,expires_at<=UNIX_TIMESTAMP()," +
	cz_market::detail::item_columns + " FROM cz_market_orders WHERE state=0";
static const std::string claims = std::string("SELECT c.claim_id,c.version,c.order_id,c.reason,c.balance,") +
	cz_market::detail::item_columns + " FROM cz_market_claims c JOIN cz_market_orders o ON o.order_id=c.order_id"
	" WHERE c.balance>0 AND c.account_id=";
static std::string claim_scope(Party who) {
	return claims + std::to_string(who.account_id) + " AND c.char_id=" + std::to_string(who.char_id);
}
static Reply page(const Request& q, const std::string& where, Rows rows, Status expected = Status::ok) {
	Sql db;
	const auto sql = q.mode == Mode::claims ? claim_scope({q.key.aid,q.key.cid}) +
		" AND c.claim_id>" + where + " ORDER BY c.claim_id LIMIT 6" :
		orders + " AND expires_at>UNIX_TIMESTAMP() AND order_id>" + where + " ORDER BY order_id LIMIT 6";
	db.steps.push_back({sql,std::move(rows)});
	Reply p{};
	p.status = Status::busy;
	assert(browse(db,{q.key.aid,q.key.cid},q,p) == expected);
	if (expected == Status::ok) assert(p.status == expected && matches(p,q));
	else assert(p.status == Status::busy && !p.count); // no partial page on a bad row
	return p;
}
static void browse_orders() {
	auto q = query(Mode::all);
	const auto first = page(q,"0",{listing(3,other),auction(9,other,me),listing(15),listing(21),
		partial_request(),listing(lot+6)});
	assert(first.count == 5 && first.more && !first.rows[0].mine && !first.rows[0].leading);
	const auto& r = first.rows[4];
	assert(r.id == lot && r.order == lot && r.version == 7 && r.mine && r.type == 2);
	assert(r.item_id == 909 && r.quantity == 4 && r.price == 100000 && !r.high && !r.step);
	q.after = r.id;
	++q.key.operation;
	const auto next = page(q,"5000000011",{listing(lot+6)});
	assert(next.count == 1 && !next.more && next.rows[0].id == lot+6 && !matches(first,q));
	page(q,"5000000011",{listing(lot)},Status::unavailable);
	q = query(Mode::mine);
	q.filter = 909;
	const auto mine = page(q,"0 AND account_id=11 AND char_id=22 AND nameid=909",{partial_request()});
	assert(mine.count == 1 && mine.rows[0].mine && mine.rows[0].item_id == 909);
	q = query(Mode::leading);
	const auto lead = page(q,"0 AND bid_account_id=11 AND bid_char_id=22",{auction(9,other,me)});
	const auto& a = lead.rows[0];
	assert(lead.count == 1 && a.type == 3 && !a.mine && a.leading && a.high == 650 && a.step == 10);
	q = query(Mode::all);
	assert(!page(q,"0",{}).count);
	page(q,"0",{listing(5),listing(4)},Status::unavailable);
	page(q,"0",{listing(5),listing(5)},Status::unavailable);
}
static void browse_claims() {
	auto q = query(Mode::claims);
	const auto sixth = with_item({9000000019ULL,1,15,4,5});
	const auto p = page(q,"0",{with_item({6,3,90,1,2}),with_item({7,1,31,2,98000}),
		with_item({12,1,lot,3,400000},909,10),with_item({13,1,8,4,5}),with_item({9000000011ULL,1,13,1,1}),sixth});
	assert(p.count == 5 && p.more && p.rows[0].id == 6 && p.rows[0].version == 3 && p.rows[0].order == 90);
	assert(p.rows[0].type == 1 && p.rows[0].item_id == 501 && p.rows[0].quantity == 2);
	assert(p.rows[1].type == 2 && !p.rows[1].item_id && p.rows[1].quantity == 98000);
	assert(p.rows[2].type == 3 && !p.rows[2].item_id && p.rows[2].quantity == 400000 && p.rows[2].order == lot);
	assert(p.rows[3].type == 4 && p.rows[3].item_id == 501 && p.rows[3].quantity == 5);
	cz_save::MarketPayout intent{};
	assert(payout_row(p,q,2,98000,2,intent) && intent.claim_id == 7 && intent.order == 31);
	assert(payout_row(p,q,3,400000,3,intent) && intent.claim_id == 12 && intent.order == lot);
	for (int64 index : std::array<int64,6>{INT64_MIN,-1,0,1,6,INT64_MAX})
		assert(!payout_row(p,q,index,400000,3,intent));
	assert(!payout_row(p,q,1,2,1,intent) && !payout_row(p,q,4,5,4,intent));
	assert(!payout_row(p,q,2,97999,2,intent) && !payout_row(p,q,2,98000,3,intent));
	assert(!payout_row(p,q,2,(1LL<<32)+98000,2,intent));
	auto switched = q; ++switched.key.cid;
	assert(!payout_row(p,switched,2,98000,2,intent));
	auto bad = p;
	bad.rows[1].item_id = 501;
	assert(!matches(bad,q));
	bad = p; bad.rows[0].item_id = 0;
	assert(!matches(bad,q));
	q.after = p.rows[4].id;
	const auto next = page(q,"9000000011",{sixth});
	assert(next.count == 1 && !next.more && next.rows[0].id == 9000000019ULL);
}
static void protocol_guards() {
	Sql db; // no SQL is allowed for the wrong authenticated actor
	Reply out{};
	for (Party viewer : {Party{11,23},Party{12,22}}) {
		assert(browse(db,viewer,query(Mode::all),out) == Status::stale);
		assert(release_order(db,viewer,query(Mode::cancel)) == Status::stale);
		assert(receipt(db,viewer,query(Mode::receipt)) == Status::stale);
	}
	assert(release_order(db,me,query(Mode::receipt)) == Status::stale);
	assert(receipt(db,me,query(Mode::cancel)) == Status::stale);
	auto q = query(Mode::claims); q.filter = 501; assert(!valid(q));
	q = query(Mode::cancel); q.after = 1; assert(!valid(q));
	q = query(Mode::cancel); q.version = UINT64_MAX; assert(!valid(q));
	q = query(Mode::all); ++q.format; assert(!valid(q));
	q = query(Mode::all);
	const auto good = page(q,"0",{listing(3),listing(9)});
	auto reject = [&](auto mutate) { auto p = good; mutate(p); assert(!matches(p,q)); };
	reject([](Reply& p){ ++p.query.key.aid; });
	reject([](Reply& p){ ++p.query.key.cid; });
	reject([](Reply& p){ ++p.query.key.epoch; });
	reject([](Reply& p){ ++p.query.key.operation; });
	reject([](Reply& p){ ++p.query.key.expected; });
	reject([](Reply& p){ ++p.query.after; });
	reject([](Reply& p){ p.more = 1; });
	reject([](Reply& p){ p.count = page_size+1; });
	reject([](Reply& p){ p.rows[1] = p.rows[0]; });
	reject([](Reply& p){ ++p.rows[0].order; });
	reject([](Reply& p){ p.rows[0].leading = 1; });
	reject([](Reply& p){ p.status = Status::unavailable; });
	out.query = q;
	out.status = Status::unavailable; assert(matches(out,q));
	out.status = Status::released; assert(!matches(out,q));
	out.status = static_cast<Status>(-99); assert(!matches(out,q));
	for (auto mode : {Mode::all,Mode::mine,Mode::leading,Mode::claims,Mode::cancel,Mode::receipt}) {
		out.query = q = query(mode);
		out.status = Status::bid; assert(matches(out,q) == (mode == Mode::cancel));
		out.status = Status::not_released; assert(matches(out,q) == (mode == Mode::receipt));
		out.status = Status::uncertain; assert(matches(out,q) == release_mode(mode));
		out.status = Status::released; assert(matches(out,q) == release_mode(mode));
		out.status = Status::busy; assert(!matches(out,q));
	}
	out.query = q = query(Mode::cancel);
	out.status = Status::ok; assert(!matches(out,q));
	out.status = Status::released; assert(matches(out,q));
	++out.query.version; assert(!matches(out,q));
}

static Status attempt(Ledger& committed, const Request& q, std::initializer_list<Step> writes = {}) {
	Sql db;
	db.staged = committed;
	db.steps.push_back({orders + " AND order_id=5000000011 FOR UPDATE",db.staged.open});
	db.steps.insert(db.steps.end(),writes);
	const auto status = release_order(db,me,q);
	// The real header requires its caller to roll back every unsuccessful attempt.
	if (status == Status::released) committed = std::move(db.staged);
	return status;
}
static Status lookup(Rows rows, int32 result = SQL_SUCCESS) {
	Sql db; // Only this SELECT is legal after a lost acknowledgement, even if already collected.
	db.steps.push_back({"SELECT o.state,o.version,EXISTS(SELECT 1 FROM cz_market_claims c WHERE "
		"c.order_id=o.order_id AND c.source_version=7 AND c.account_id=o.account_id AND c.char_id=o.char_id "
		"AND c.reason=IF(o.kind=2,3,4)) FROM cz_market_orders o WHERE o.order_id=5000000011 "
		"AND o.account_id=11 AND o.char_id=22 FOR UPDATE",std::move(rows),0,result});
	return receipt(db,me,query(Mode::receipt));
}
static void cancellations() {
	auto q = query(Mode::cancel);
	Ledger goods{{listing(lot)}};
	--q.version; assert(attempt(goods,q) == Status::stale);
	++q.version;
	for (auto row : {listing(lot,other),listing(lot,{11,23}),listing(lot,me,true)}) {
		Ledger denied{{row}};
		assert(attempt(denied,q) == Status::stale);
	}
	Ledger bid{{auction(lot,me,other)}};
	assert(attempt(bid,q) == Status::bid);
	const std::string close = "UPDATE cz_market_orders SET version=version+1,state=2,remaining=0,held_zeny=0,";
	const std::string guard = ",bid_account_id=0,bid_char_id=0 WHERE state=0 AND order_id=5000000011 "
		"AND version=7 AND expires_at>UNIX_TIMESTAMP()";
	const std::string insert = "INSERT INTO cz_market_claims (order_id,source_version,account_id,char_id,reason,balance,created_at) "
		"VALUES (5000000011,7,11,22,";
	const Step close_goods{close + "gross_zeny=0,fee_zeny=0" + guard,{},1};
	const Step returned{insert + "4,5,UNIX_TIMESTAMP())",{},1};
	assert(attempt(goods,q,{{close_goods.sql}}) == Status::stale); // expired while waiting: affected=0
	assert(attempt(goods,q,{close_goods,{returned.sql,{},0,SQL_ERROR}}) == Status::uncertain);
	assert(goods.open.size() == 1 && goods.claims == 0);
	assert(lookup({{"0","7","0"}}) == Status::not_released);
	assert(attempt(goods,q,{close_goods,returned}) == Status::released);
	assert(goods.open.empty() && goods.claims == 1);
	assert(lookup({{"2","8","1"}}) == Status::released);
	assert(attempt(goods,q) == Status::stale && goods.claims == 1); // duplicate, no second INSERT
	Ledger request_order{{partial_request()}};
	const Step close_request{close + "gross_zeny=600000,fee_zeny=12000" + guard,{},1};
	const Step refund{insert + "3,400000,UNIX_TIMESTAMP())",{},1};
	assert(attempt(request_order,q,{close_request,refund}) == Status::released);
	assert(request_order.open.empty() && request_order.claims == 1);
	assert(attempt(request_order,q) == Status::stale && request_order.claims == 1);
}
static void lost_ack() {
	assert(lookup({{"0","7","1"}}) == Status::uncertain); // still open, but owner return exists
	assert(lookup({{"1","8","1"}}) == Status::uncertain); // filled and simultaneously returned
	assert(lookup({{"2","7","1"}}) == Status::uncertain); // version never advanced
	assert(lookup({{"2","9","1"}}) == Status::uncertain); // return does not match transition
	assert(lookup({{"0","8","0"}}) == Status::not_released); // another bid/partial fill
	assert(lookup({{"2","9","0"}}) == Status::not_released); // a later cancellation
	assert(lookup({{"3","8","1"}}) == Status::not_released); // expired, same delivery key
	assert(lookup({{"1","8","0"}}) == Status::not_released); // filled instead
	assert(lookup({{"2","8","0"}}) == Status::uncertain); // cancelled but no matching delivery
	assert(lookup({}) == Status::uncertain);
	assert(lookup({},SQL_ERROR) == Status::uncertain);
	for (const auto& row : Rows{{"2","6","1"},{"4","8","1"},{"2","8","2"},{"2","8x","1"},{"2","8"}})
		assert(lookup({row}) == Status::uncertain);
}
// Actual row selection, claim lock and conditional writes. Only the driver
// and caller's transaction boundary are simulated, with exact SQL matching.
static void cash_payouts() {
	using R = cz_save::Result;
	const auto key = query(Mode::claims).key;
	for (uint8 reason : {2,3}) {
		const uint32 amount = reason == 2 ? 98000 : 400000;
		const cz_save::MarketPayout p{12,1,lot,amount,reason,cz_save::market_protocol};
		const auto lock = cz_market::detail::claim_query(me) + " AND c.claim_id=12 FOR UPDATE";
		const auto row = with_item({12,1,lot,reason,amount},909,10);
		const int32 before = MAX_ZENY - amount;
		const auto wallet = "UPDATE `fixture_char` SET zeny=" + std::to_string(MAX_ZENY) +
			" WHERE account_id=11 AND char_id=22 AND delete_date=0 AND zeny=" + std::to_string(before);
		const auto consume = "UPDATE cz_market_claims SET version=version+1,balance=0 WHERE claim_id=12"
			" AND version=1 AND account_id=11 AND char_id=22 AND balance=" + std::to_string(amount);
		Ledger durable{{},0,before,amount};
		auto execute = [&](std::deque<Step> steps, R expected, bool commit = true) {
			Sql db;
			db.staged = durable;
			db.steps = std::move(steps);
			int32 snapshot = durable.wallet;
			const auto result = cz_market::stage_payout(db,key,p,durable.wallet,snapshot,"fixture_char");
			assert(result == expected && db.steps.empty());
			if (result == R::committed) {
				assert(!db.staged.balance && db.staged.wallet == MAX_ZENY && snapshot == MAX_ZENY);
				if (commit) durable = db.staged;
			} else assert(snapshot == durable.wallet);
		};
		for (size_t i : {0,1,2,3,4}) {
			auto stale = row;
			stale[i] = std::to_string(i == 3 ? 5-reason : std::stoull(stale[i])+1);
			execute({{lock,{stale}}},R::changed);
		}
		execute({{lock,{with_item({12,1,lot,4,3})}}},R::changed);
		execute({{lock,{}}},R::changed);
		execute({{lock,{},0,SQL_ERROR}},R::retry);
		execute({{lock,{row}},{wallet,{},0}},R::changed);
		execute({{lock,{row}},{wallet,{},1},{consume,{},0}},R::changed);
		execute({{lock,{row}},{wallet,{},1},{consume,{},0,SQL_ERROR}},R::retry);
		execute({{lock,{row}},{wallet,{},1},{consume,{},1}},R::committed,false);
		assert(durable.wallet == before && durable.balance == amount);
		execute({{lock,{row}},{wallet,{},1},{consume,{},1}},R::committed);
		assert(durable.wallet == MAX_ZENY && !durable.balance);
		execute({},R::full); // preflight, no query or partial credit
		durable.wallet = before;
		execute({{lock,{}}},R::changed); // old row cannot pay again even after spending
		assert(durable.wallet == before && !durable.balance);
		Sql empty;
		int32 wrong = before+1;
		assert(cz_market::stage_payout(empty,key,p,before,wrong,"fixture_char") == R::stale);
		assert(cz_market::stage_payout(empty,key,p,wrong,wrong,"fixture_char") == R::full);
		auto bad = p; bad.reason = 1;
		assert(cz_market::stage_payout(empty,key,bad,wrong,wrong,"fixture_char") == R::invalid);
		const cz_save::Manifest m{key,cz_save::market_flag,0,0,23,0};
		const cz_save::Receipt ack{key,key.expected+1,10,MAX_ZENY,23,R::committed,0};
		assert(cz_save::payout_receipt(m,p,before,ack));
		auto altered = ack; --altered.wallet; assert(!cz_save::payout_receipt(m,p,before,altered));
		altered = ack; ++altered.bank; assert(!cz_save::payout_receipt(m,p,before,altered));
		altered = ack; ++altered.key.operation; assert(!cz_save::payout_receipt(m,p,before,altered));
		altered = ack; ++altered.revision; assert(!cz_save::payout_receipt(m,p,before,altered));
		altered = ack; ++altered.touched; assert(!cz_save::payout_receipt(m,p,before,altered));
	}
	std::puts("market desk: whole proceeds/refunds, stale rows, exact capacity, failed writes, caller rollback and duplicate refusal passed");
}
static void material_payouts() {
	using R = cz_save::Result;
	const auto q = query(Mode::claims);
	const auto lock = cz_market::detail::claim_query(me) + " AND c.claim_id=15 FOR UPDATE";
	for (uint8 reason : {1,4}) {
		auto raw = with_item({15,2,lot,reason,4},909,5);
		const auto shown = page(q,"0",{raw});
		cz_save::MarketPayout p{};
		assert(material_row(shown,q,1,4,reason,909,p));
		assert(!material_row(shown,q,1,3,reason,909,p) && !material_row(shown,q,1,4,reason,914,p));
		assert(!payout_row(shown,q,1,4,reason,p));
		p.pack_version=5; p.weight=60; p.capacity=100; p.unit_weight=10; p.maximum=10; p.before=6;
		assert(cz_save::valid_payout(p));
		const cz_save::Manifest m{q.key,cz_save::market_flag,0,0,60,0};
		cz_save::Receipt receipt{q.key,q.key.expected+1,11,1000,60,R::committed,0};
		assert(cz_save::payout_receipt(m,p,1000,receipt));
		receipt.wallet+=4;
		assert(!cz_save::payout_receipt(m,p,1000,receipt)); // never turn items into cash
		auto bad=p; --bad.capacity; assert(!cz_save::valid_payout(bad));
		bad=p; --bad.maximum; assert(!cz_save::valid_payout(bad));
		bad=p; bad.item_id=501; assert(!cz_save::valid_payout(bad));
		bad=p; bad.reason=2; assert(!cz_save::valid_payout(bad));
		item stack{}; stack.nameid=909; stack.identify=1; stack.amount=6; stack.id=47;
		const auto stage = [&](const std::vector<item>& bag, std::deque<Step> steps, R expected) {
			Sql db;
			db.steps=std::move(steps);
			db.staged.balance=4;
			auto result=cz_market::stage_material(db,q.key,p,bag,"fixture_bag");
			assert(result==expected && db.steps.empty());
			if (result==R::committed) assert(!db.staged.balance && db.staged.materials==1 && !db.staged.wallet);
			else assert(db.staged.balance==4); // caller discards all staged rows on failure
		};
		const Step merge{"UPDATE `fixture_bag` SET amount=10 WHERE char_id=22 AND id=47 AND nameid=909 AND amount=6 LIMIT 1",{},1};
		const Step insert{"INSERT INTO `fixture_bag` (char_id,nameid,amount,identify) VALUES (22,909,4,1)",{},1};
		const Step consume{"UPDATE cz_market_claims SET version=version+1,balance=0 WHERE claim_id=15 AND version=2 AND account_id=11 AND char_id=22 AND balance=4",{},1};
		stage({stack},{{lock,{raw}},merge,consume},R::committed);
		stage({stack},{{lock,{raw}},merge,{consume.sql,{},0}},R::changed);
		stage({stack},{{lock,{}}},R::changed);
		stage({stack,stack},{},R::changed);
		stage({},{},R::changed);
		for (int i=0;i<4;++i) {
			auto protected_stack=stack;
			if (i==0) protected_stack.favorite=1;
			if (i==1) protected_stack.bound=1;
			if (i==2) protected_stack.unique_id=8;
			if (i==3) protected_stack.card[0]=11;
			stage({protected_stack},{},R::changed);
		}
		auto corrupt=raw; corrupt[6]="0"; // unsplittable lot of five is not a valid row
		page(q,"0",{corrupt},Status::unavailable);
		stage({stack},{{lock,{corrupt}}},R::retry);
		auto single=with_item({15,2,lot,reason,1},909,1); single[6]="0"; single[13]="999";
		assert(!page(q,"0",{single}).rows[0].plain); // UID redaction cannot make it ordinary
		for (int column : {9,11,14,18}) {
			auto special=raw;
			special[column]="1";
			assert(!page(q,"0",{special}).rows[0].plain);
			stage({stack},{{lock,{special}}},R::changed);
		}
		p.before=0;
		stage({},{{lock,{raw}},insert,consume},R::committed);
		stage(std::vector<item>(MAX_INVENTORY),{},R::full);
	}
	std::puts("market materials: purchase/return, protected claims and stacks, full bag, insert, merge and stale CAS passed");
}
// One published order per scenario (the driver's last insert id is 71).
// Expected SQL and amounts are independent of the market's serializers/fee code.
using Save = cz_save::Result;
using std::to_string;
static const std::string trade_lock = orders + " AND order_id=71 FOR UPDATE";
static Step active_orders(unsigned count = 0) {
	Step s{"SELECT order_id FROM cz_market_orders WHERE state=0 AND account_id=11 "
		"AND expires_at>UNIX_TIMESTAMP() LIMIT 20 FOR UPDATE"};
	for (unsigned i=1; i<=count; ++i) s.rows.push_back({to_string(i)});
	return s;
}
static Step wallet(Party who, int32 before, int32 after) {
	return {"UPDATE `fixture_char` SET zeny=" + to_string(after) + " WHERE account_id=" + to_string(who.account_id) +
		" AND char_id=" + to_string(who.char_id) + " AND delete_date=0 AND zeny=" + to_string(before),
		{},1,SQL_SUCCESS,[=](Ledger& l) {
			auto& value = l.actors.at(who.char_id).wallet;
			assert(value == before); value = after;
		}};
}
static std::vector<item> inventory(Party who, uint16 stock) {
	if (!stock) return {};
	item i{}; i.id = who.char_id == 22 ? 47 : 71; i.nameid = 909; i.amount = stock; i.identify = 1;
	return {i};
}
static Step stock(Party who, uint16 before, uint16 after) {
	const auto cid = to_string(who.char_id);
	std::string sql;
	if (!before) sql = "INSERT INTO `fixture_bag` (char_id,nameid,amount,identify) VALUES (" + cid + ",909," + to_string(after) + ",1)";
	else {
		sql = after ? "UPDATE `fixture_bag` SET amount=" + to_string(after) : "DELETE FROM `fixture_bag`";
		sql += " WHERE char_id=" + cid + (who.char_id == 22 ? " AND id=47" : " AND id=71") +
			" AND nameid=909 AND amount=" + to_string(before) + " LIMIT 1";
	}
	return {sql,{},1,SQL_SUCCESS,[=](Ledger& l) {
		auto& value = l.actors.at(who.char_id).stock;
		assert(value == before); value = after;
	}};
}
static Step publish_order(uint32 kind, uint32 seconds, uint32 price, uint32 step, uint32 held, uint32 qty) {
	const auto row = with_item({71,1,11,22,0,0,4000000000u,kind,price,step,held,0,0,qty,0},909,qty);
	std::string sql = std::string("INSERT INTO cz_market_orders (kind,account_id,char_id,created_at,expires_at,") +
		"price,bid_step,held_zeny,remaining," + cz_market::detail::item_columns + ") VALUES (" + to_string(kind) +
		",11,22,UNIX_TIMESTAMP(),UNIX_TIMESTAMP()+" + to_string(seconds) + "," + to_string(price) + "," +
		to_string(step) + "," + to_string(held) + "," + to_string(qty);
	for (size_t i=15; i<row.size(); ++i) sql += "," + row[i];
	return {sql + ")",{},1,SQL_SUCCESS,[row](Ledger& l) {
		assert(l.open.empty() && l.goods.empty());
		l.open = {row}; l.goods.assign(row.begin()+15,row.end());
	}};
}
static Step advance_order(uint32 version, uint32 state, uint32 left, uint32 held, uint32 gross, uint32 fee, Party leader = {}) {
	return {"UPDATE cz_market_orders SET version=version+1,state=" + to_string(state) + ",remaining=" + to_string(left) +
		",held_zeny=" + to_string(held) + ",gross_zeny=" + to_string(gross) + ",fee_zeny=" + to_string(fee) +
		",bid_account_id=" + to_string(leader.account_id) + ",bid_char_id=" + to_string(leader.char_id) +
		" WHERE state=0 AND order_id=71 AND version=" + to_string(version) + " AND expires_at>UNIX_TIMESTAMP()",
		{},1,SQL_SUCCESS,[=](Ledger& l) {
			auto& row = l.open.at(0);
			assert(row[1] == to_string(version));
			row[1] = to_string(version+1); row[4] = to_string(leader.account_id); row[5] = to_string(leader.char_id);
			row[10] = to_string(held); row[11] = to_string(gross); row[12] = to_string(fee); row[13] = to_string(left);
			if (state) l.open.clear();
		}};
}
static Step deliver(uint64 id, uint32 version, Party to, uint32 reason, uint32 balance) {
	return {"INSERT INTO cz_market_claims (order_id,source_version,account_id,char_id,reason,balance,created_at) "
		"VALUES (71," + to_string(version) + "," + to_string(to.account_id) + "," + to_string(to.char_id) + "," +
		to_string(reason) + "," + to_string(balance) + ",UNIX_TIMESTAMP())",{},1,SQL_SUCCESS,[=](Ledger& l) {
			Fields row{to_string(id),"1","71",to_string(reason),to_string(balance)};
			row.insert(row.end(),l.goods.begin(),l.goods.end());
			assert(l.pending.emplace(id,Delivery{to,row}).second);
		}};
}
struct Trade {
	cz_save::Key key;
	cz_save::MarketPayout p{};
	cz_market::Participants parties{};
	std::vector<item> bag{};
	bool enabled = true;
	void run(Ledger& l, std::deque<Step> steps, Save expected = Save::committed, bool commit = true) const {
		Sql db;
		db.staged = l; db.steps = std::move(steps);
		const auto before = l.actors.at(key.cid).wallet;
		int32 snapshot = before;
		const auto result = cz_market::stage_trade(db,key,p,parties,bag,before,snapshot,"fixture_char","fixture_bag",enabled);
		assert(result == expected && db.steps.empty());
		if (result == Save::committed) {
			assert(snapshot == db.staged.actors.at(key.cid).wallet);
			const cz_save::Manifest m{key,cz_save::market_flag,0,0,23,0};
			const cz_save::Receipt ack{key,key.expected+1,10,snapshot,23,result,0};
			assert(cz_save::payout_receipt(m,p,before,ack));
			if (commit) l = std::move(db.staged);
		} else assert(snapshot == before);
	}
};
static Trade quote(const Ledger& l, Party who, int kind, int quantity, int price, int step = 0, int hours = 0) {
	auto q = query(Mode::all,who); q.filter = 909;
	const auto shown = page(q,"0 AND nameid=909",l.open);
	Trade t{q.key};
	auto& p = t.p;
	assert(trade_row(shown,q,kind,hours ? 0 : 1,909,quantity,price,step,hours,p));
	if (!hours) {
		Sql db;
		const auto& raw = l.open.at(0);
		db.steps.push_back({std::string("SELECT ") + cz_market::detail::party_columns +
			" FROM cz_market_orders WHERE state=0 AND order_id=71",{Fields(raw.begin(),raw.begin()+7)}});
		assert(cz_market::participants(db,{p.order,p.version},t.parties) == Result::ok);
	}
	// Only the map-side item policy/pack details are supplied by the fixture.
	p.maximum = 100; p.unit_weight = 10; p.capacity = 1000;
	if (cz_save::sends_goods(p)) {
		p.before = l.actors.at(who.char_id).stock; p.pack_version = 5; p.weight = 10*p.before;
		t.bag = inventory(who,p.before);
	}
	assert(cz_save::valid_counter(p));
	return t;
}

// Claim pages and locks both read the deliveries produced by the trade, not
// preconstructed matching rows. Lose the claim CAS after credit, retry, replay.
static void collect(Ledger& l, Party who, uint64 id, uint32 reason, uint32 amount, const Step& credit) {
	const auto available = [&]() {
		Rows rows;
		for (const auto& entry : l.pending) {
			const auto& d = entry.second;
			if (d.to.account_id == who.account_id && d.to.char_id == who.char_id) rows.push_back(d.row);
		}
		return rows;
	};
	const auto q = query(Mode::claims,who);
	const auto shown = page(q,"0",available());
	assert(shown.count == 1 && shown.rows[0].id == id);
	cz_save::MarketPayout p{};
	if (reason == 1) {
		assert(material_row(shown,q,1,amount,reason,909,p));
		p.pack_version = 5; p.unit_weight = 10; p.capacity = 1000; p.maximum = 100;
	} else assert(payout_row(shown,q,1,amount,reason,p));
	assert(p.order == 71 && p.claim_id == id && p.version == 1);
	const auto lock = claim_scope(who) + " AND c.claim_id=" + to_string(id) + " FOR UPDATE";
	const auto consume = "UPDATE cz_market_claims SET version=version+1,balance=0 WHERE claim_id=" + to_string(id) +
		" AND version=1 AND account_id=" + to_string(who.account_id) + " AND char_id=" + to_string(who.char_id) +
		" AND balance=" + to_string(amount);
	for (int pass=0; pass<3; ++pass) {
		Sql db;
		db.staged = l;
		db.steps.push_back({lock,available()});
		if (pass != 2) {
			db.steps.push_back(credit);
			db.steps.push_back({consume,{},uint64(pass),SQL_SUCCESS,[id](Ledger& staged) { assert(staged.pending.erase(id) == 1); }});
		}
		const auto before = l.actors.at(who.char_id);
		int32 snapshot = before.wallet;
		if (p.item_id) { p.before = before.stock; p.weight = 10*p.before; }
		const auto result = p.item_id ? cz_market::stage_material(db,q.key,p,inventory(who,before.stock),"fixture_bag") :
			cz_market::stage_payout(db,q.key,p,before.wallet,snapshot,"fixture_char");
		if (pass == 1) {
			assert(result == Save::committed && snapshot == db.staged.actors.at(who.char_id).wallet);
			l = std::move(db.staged);
		} else assert(result == Save::changed && snapshot == before.wallet);
	}
	assert(!page(q,"0",available()).count);
}
static void trade_guards() {
	Ledger l;
	l.actors = {{22,{1000,8}},{44,{1000,0}}};
	cz_save::MarketPayout out{};
	auto q = query(Mode::all);
	assert(!trade_row(page(q,"0",{}),q,1,0,909,5,503,0,24,out)); // unfiltered publish
	q.filter = 909;
	const auto first = page(q,"0 AND nameid=909",{});
	assert(!trade_row(first,q,1,0,914,5,503,0,24,out));
	assert(!trade_row(first,q,1,0,909,5,503,0,48,out));
	assert(!trade_row(first,q,3,0,909,5,503,0,24,out)); // missing bid step
	assert(!trade_row(first,q,2,0,909,2,MAX_ZENY,0,72,out));
	q.after = 71;
	assert(!trade_row(page(q,"71 AND nameid=909",{}),q,1,0,909,5,503,0,24,out));
	const auto sale = quote(l,me,1,5,503,0,24);
	auto reject = [&](auto mutate, Save expected = Save::changed) {
		auto bad = sale; mutate(bad); bad.run(l,{},expected); // no SQL allowed
	};
	reject([](Trade& t){ t.enabled = false; },Save::unavailable);
	reject([](Trade& t){ t.p.pack_version = 0; },Save::invalid);
	reject([](Trade& t){ t.p.capacity = 49; },Save::invalid);
	reject([](Trade& t){ t.p.claim_id = 81; },Save::invalid);
	reject([](Trade& t){ t.bag.clear(); });
	reject([](Trade& t){ t.bag.push_back(t.bag[0]); });
	reject([](Trade& t){ --t.bag[0].amount; });
	reject([](Trade& t){ t.bag[0].id = 0; });
	reject([](Trade& t){ t.bag[0].favorite = 1; });
	reject([](Trade& t){ t.bag[0].bound = 1; });
	reject([](Trade& t){ t.bag[0].unique_id = 9; });
	reject([](Trade& t){ t.bag[0].card[0] = 11; });
	Sql empty;
	int32 stale = 999;
	assert(cz_market::stage_trade(empty,sale.key,sale.p,{},sale.bag,1000,stale,"fixture_char","fixture_bag",true) == Save::stale);
	assert(stale == 999);
	q = query(Mode::all,other);
	const auto fixed = page(q,"0",{with_item({lot,7,11,22,0,0,4000000000u,1,503,0,0,0,0,5,0},909)});
	assert(trade_row(fixed,q,1,1,909,5,503,0,0,out) && out.order == lot && out.version == 7);
	assert(!trade_row(fixed,q,1,1,909,4,503,0,0,out)); // not a partial sale
	assert(!trade_row(fixed,q,1,1,909,5,502,0,0,out));
	assert(!trade_row(fixed,q,1,1,914,5,503,0,0,out));
	assert(!trade_row(fixed,q,1,2,909,5,503,0,0,out));
	assert(!trade_row(fixed,q,1,1,909,(1LL<<32)+5,503,0,0,out));
	auto switched = q; ++switched.key.operation;
	assert(!trade_row(fixed,switched,1,1,909,5,503,0,0,out));
	const auto request = page(q,"0",{partial_request()});
	assert(!trade_row(request,q,2,1,909,5,100000,0,0,out)); // only four left
	auto corrupt = request; ++corrupt.rows[0].gross;
	assert(!matches(corrupt,q) && !trade_row(corrupt,q,2,1,909,1,100000,0,0,out));
	std::puts("market guards: page binding, terms, limits, protected stacks, wallet and disabled counter passed");
}
static void fixed_round_trip() {
	Ledger l;
	l.actors = {{22,{17,8}},{44,{1200,0}}};
	const auto sale = quote(l,me,1,5,503,0,24);
	const auto debit = stock(me,8,3);
	const auto post = publish_order(1,86400,503,0,0,5);
	assert(!cz_save::market_cost(sale.p) && cz_save::market_fee(sale.p) == 10);
	sale.run(l,{active_orders(20)},Save::market_limit);
	sale.run(l,{active_orders(),{debit.sql}},Save::changed);
	sale.run(l,{active_orders(),debit,{post.sql,{},0,SQL_ERROR}},Save::retry);
	assert(l.open.empty() && l.actors.at(22).stock == 8);
	sale.run(l,{active_orders(19),debit,post});
	assert(l.open.size() == 1 && l.actors.at(22).stock == 3 && l.actors.at(22).wallet == 17);
	const auto buy = quote(l,other,1,5,503);
	assert(cz_save::market_cost(buy.p) == 503); // whole lot, not 5 * 503
	const Step lock{trade_lock,l.open};
	const auto pay = wallet(other,1200,697);
	const auto close = advance_order(1,1,0,0,503,10);
	const auto goods = deliver(81,1,other,1,5), proceeds = deliver(82,1,me,2,493);
	buy.run(l,{lock,lock,{pay.sql}},Save::changed);
	buy.run(l,{lock,lock,pay,{close.sql}},Save::changed);
	buy.run(l,{lock,lock,pay,close,goods,{proceeds.sql,{},0,SQL_ERROR}},Save::retry);
	buy.run(l,{lock,lock,pay,close,goods,proceeds},Save::committed,false);
	assert(l.open == lock.rows && l.pending.empty() && l.actors.at(44).wallet == 1200);
	buy.run(l,{lock,lock,pay,close,goods,proceeds});
	assert(l.open.empty() && l.pending.size() == 2 && l.actors.at(44).wallet == 697);
	assert(l.actors.at(22).wallet == 17 && !l.actors.at(44).stock);
	buy.run(l,{{trade_lock,{}}},Save::changed); // closed order cannot sell twice
	collect(l,other,81,1,5,stock(other,0,5));
	assert(l.pending.size() == 1 && l.actors.at(44).stock == 5);
	collect(l,me,82,2,493,wallet(me,17,510));
	assert(l.pending.empty() && l.actors.at(22).wallet == 510 && l.actors.at(44).wallet == 697);
	std::puts("market fixed: escrow, whole purchase, rollback, buyer goods and seller proceeds collected exactly once");
}
static void request_fills() {
	Ledger l;
	l.actors = {{22,{103,0}},{44,{17,8}}};
	const auto request = quote(l,me,2,8,13,0,72);
	assert(cz_save::market_cost(request.p) == 104);
	request.run(l,{},Save::full);
	l.actors.at(22).wallet = 104;
	request.run(l,{active_orders(),wallet(me,104,0),publish_order(2,259200,13,0,104,8)});
	const auto partial = quote(l,other,2,6,13);
	const Step lock{trade_lock,l.open};
	assert(cz_save::market_fee(partial.p) == 1);
	partial.run(l,{lock,lock,stock(other,8,2),advance_order(1,0,2,26,78,1),
		deliver(81,1,me,1,6),deliver(82,1,other,2,77)});
	assert(l.actors.at(22).wallet == 0 && l.actors.at(44).stock == 2 && l.pending.size() == 2);
	const Step next{trade_lock,l.open};
	partial.run(l,{next},Save::changed); // previously quoted version
	const auto finish = quote(l,other,2,2,13);
	assert(finish.p.version == 2 && finish.p.trade.remaining == 2 && finish.p.trade.gross == 78);
	assert(cz_save::market_gross(finish.p) == 26 && cz_save::market_fee(finish.p) == 1); // floor(104/50) - floor(78/50)
	const auto changed = with_item({71,2,11,22,0,0,4000000000u,2,13,0,26,65,1,2,0},909,7);
	finish.run(l,{{trade_lock,{changed}}},Save::changed); // same terms except the cumulative fee base
	const auto remove = stock(other,2,0);
	finish.run(l,{next,next,{remove.sql}},Save::changed);
	finish.run(l,{next,next,remove,advance_order(2,1,0,0,104,2),deliver(83,2,me,1,2),deliver(84,2,other,2,25)});
	assert(l.open.empty() && l.pending.size() == 4 && !l.actors.at(44).stock && l.actors.at(44).wallet == 17);
	std::puts("market request: full escrow, two fills, version, residual hold, cumulative fee and final closure passed");
}
static void auction_bids() {
	constexpr Party challenger{55,66};
	Ledger l;
	l.actors = {{22,{0,5}},{44,{1000,0}},{66,{659,0}}};
	const auto auction = quote(l,me,3,5,500,10,72);
	auction.run(l,{active_orders(),stock(me,5,0),publish_order(3,259200,500,10,0,5)});
	const auto bid = quote(l,other,3,5,650);
	const Step lock{trade_lock,l.open};
	bid.run(l,{lock,lock,wallet(other,1000,350),advance_order(1,0,5,650,0,0,other)});
	assert(l.pending.empty() && l.actors.at(44).wallet == 350);
	const auto over = quote(l,challenger,3,5,660);
	assert(over.p.trade.high == 650 && over.p.trade.step == 10 && cz_save::market_cost(over.p) == 660);
	over.run(l,{},Save::full); // 659 covers the increment, not the bid
	l.actors.at(66).wallet = 1000;
	cz_save::MarketPayout denied{};
	for (Party viewer : {me,Party{11,23},other,Party{33,45}}) {
		const auto q = query(Mode::all,viewer);
		const auto shown = page(q,"0",l.open);
		assert(!shown.rows[0].plain && !trade_row(shown,q,3,1,909,5,660,0,0,denied));
		auto forged = over; forged.key = q.key;
		auto enough = l; enough.actors[viewer.char_id].wallet = 1000; // must reject identity, not balance
		forged.run(enough,{},Save::changed);
	}
	const auto q = query(Mode::all,challenger);
	const auto shown = page(q,"0",l.open);
	assert(!trade_row(shown,q,3,1,909,5,659,0,0,denied));
	assert(!trade_row(shown,q,3,1,909,5,660,10,0,denied)); // step comes from the page only
	auto wrong = over; ++wrong.parties.ref.version;
	wrong.run(l,{},Save::changed);
	over.run(l,{{trade_lock,{},0,SQL_ERROR}},Save::retry);
	// Each replacement is independently decodable, but differs from the quote
	// or lock hint. No second lock, debit, refund or other write is permitted.
	for (const auto& change : std::map<size_t,std::string>{
		{0,"72"},{1,"3"},{2,"77"},{3,"88"},{4,"99"},{5,"101"},{6,"4000000001"}, // parties/expiry
		{8,"510"},{9,"11"},{10,"651"},{14,"1"},{17,"914"},{21,"1"}}) { // terms/due/item/favourite
		auto raw = l.open.front(); raw[change.first] = change.second;
		over.run(l,{{trade_lock,{raw}}},Save::changed);
	}
	auto fewer = l.open.front(); fewer[13] = fewer[15] = "4";
	over.run(l,{{trade_lock,{fewer}}},Save::changed);
	const Step next{trade_lock,l.open};
	const auto pay = wallet(challenger,1000,340), replace = advance_order(2,0,5,660,0,0,challenger);
	const auto refund = deliver(81,2,other,3,650);
	over.run(l,{next,next,pay,replace,{refund.sql,{},0,SQL_ERROR}},Save::retry);
	assert(l.open == next.rows && l.pending.empty() && l.actors.at(66).wallet == 1000);
	over.run(l,{next,next,pay,replace,refund});
	assert(l.actors.at(66).wallet == 340 && l.actors.at(44).wallet == 350 && l.pending.size() == 1);
	const auto leading = page(query(Mode::leading,challenger),"0 AND bid_account_id=55 AND bid_char_id=66",l.open);
	assert(leading.count == 1 && leading.rows[0].leading && leading.rows[0].high == 660 && leading.rows[0].version == 3);
	collect(l,other,81,3,650,wallet(other,350,1000));
	assert(l.actors.at(44).wallet == 1000 && !l.actors.at(22).wallet && l.pending.empty());
	std::puts("market auction: initial bid, full replacement debit, rollback and untaxed previous leader refund passed");
}

int main() {
	trade_guards();
	fixed_round_trip();
	request_fills();
	auction_bids();
	material_payouts();
	cash_payouts();
	browse_orders();
	browse_claims();
	protocol_guards();
	cancellations();
	lost_ack();
	std::puts("market desk: browse, claims, protocol, cancellation and receipt passed (in-memory SQL only)");
}
