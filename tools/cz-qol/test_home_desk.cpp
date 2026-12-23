// Copyright (c) rAthena Dev Teams - Licensed under GNU GPL
// Offline only. From the rAthena root: g++ -std=c++17 -fsanitize=undefined
// -fno-sanitize-recover=all -Isrc/common -Isrc
// -I3rdparty/{mysql/include,libconfig,rapidyaml/src,rapidyaml/ext/c4core/src}
// tools/cz-qol/test_home_desk.cpp -lz -o <test-binary>. No database/client library.
// Script only driver results. Exact SQL and caller-owned transaction boundaries
// are observable here; SQL dialect, locks and actual durability are not.
#ifdef NDEBUG
#error This fixture requires assertions
#endif
#include <cassert>
#include <cstdarg>
#include <cstdio>
#include <cstdlib>
#include <deque>
#include <char/cz_home_counter.hpp>

namespace desk = cz_house;
using desk::H;
using desk::HomeEdit;
using desk::Reply;
using desk::Request;
using Rows = std::vector<std::vector<std::string>>;
struct Step {
	std::string sql;
	Rows rows;
	uint64 affected, inserted;
	int32 result;
};
static std::deque<Step> steps;
static void expect(std::string sql, Rows rows = {}, uint64 affected = 1, uint64 inserted = 0, int32 result = SQL_SUCCESS) {
	steps.push_back({std::move(sql),std::move(rows),affected,inserted,result});
}
struct Sql {
	Step step{};
	size_t cursor{};
	bool pinned{};
} db;
Sql* sql_handle = &db;
Schema_Config schema_config{};
int32 Sql_QueryStr(Sql* s, const char* sql) {
	assert(s == &db && s->pinned);
	if (steps.empty() || steps.front().sql != sql) {
		std::fprintf(stderr,"Expected [%s], got [%s]\n",steps.empty() ? "end" : steps.front().sql.c_str(),sql);
		std::abort();
	}
	s->step = std::move(steps.front());
	steps.pop_front();
	s->cursor = 0;
	return s->step.result;
}
int32 Sql_Query(Sql* s, const char* format, ...) {
	char text[4096];
	va_list args;
	va_start(args,format);
	int n = std::vsnprintf(text,sizeof(text),format,args);
	va_end(args);
	assert(n > 0 && size_t(n) < sizeof(text));
	return Sql_QueryStr(s,text);
}
bool Sql_BeginPinned(Sql* s) { assert(s == &db && !s->pinned); return s->pinned = true; }
bool Sql_EndPinned(Sql* s, bool commit) {
	const bool success = Sql_QueryStr(s,commit ? "COMMIT" : "ROLLBACK") == SQL_SUCCESS;
	s->pinned = false;
	return success;
}
uint64 Sql_NumRows(Sql* s) { return s->step.rows.size(); }
uint64 Sql_NumRowsAffected(Sql* s) { return s->step.affected; }
uint64 Sql_LastInsertId(Sql* s) { return s->step.inserted; }
int32 Sql_NextRow(Sql* s) { return ++s->cursor <= s->step.rows.size() ? SQL_SUCCESS : SQL_NO_DATA; }
int32 Sql_GetData(Sql* s, size_t col, char** value, size_t* length) {
	auto& field = s->step.rows.at(s->cursor-1).at(col);
	*value = field.data();
	if (length) *length = field.size();
	return SQL_SUCCESS;
}

static constexpr cz_save::Key owner{11,22,3,8,10}, guest{33,44,5,9,20};
static constexpr desk::Policy prices{{600,0,0,0,125}};
static constexpr uint8 protocol = cz_save::home_protocol;
static constexpr Request own{owner,0,0,0,protocol,desk::own,0};

template<class Call> static void transaction(H expected, Call call) {
	{
		cz_char::Transaction outer;
		assert(outer.active && db.pinned);
		const H result = call(outer);
		assert(result == expected && outer.active && db.pinned && steps.empty());
		// No hook may end the transaction, even after a partial write. On failure
		// the real Transaction destructor, not the driver, must request rollback.
		expect(result == H::ok ? "COMMIT" : "ROLLBACK");
		if (result == H::ok) assert(outer.commit());
	}
	assert(!db.pinned && steps.empty());
}
static Reply page(const Request& q, H expected = H::ok) {
	Reply p{};
	transaction(expected,[&](cz_char::Transaction& outer) {
		const desk::Actor actor{q.key.aid,q.key.cid};
		const auto h = desk::hooks(actor,{q.peer,q.character},prices);
		return desk::view({outer,actor,h,true},q,p);
	});
	if (expected == H::ok) {
		p.query = q; p.code = desk::status(expected);
		assert(desk::matches(p,q));
	}
	return p;
}
static HomeEdit prepared(const Reply& p, desk::Edit op, int a = 0, int b = 0, int c = 0) {
	HomeEdit e{};
	assert(desk::prepare(p,p.query,op,a,b,c,e) == desk::ok);
	return e;
}
static void apply(const cz_save::Key& key, const HomeEdit& e, H expected, int32 wallet = 125, int32 after = 125) {
	int32 next = wallet;
	transaction(expected,[&](cz_char::Transaction& outer) {
		return desk::change(outer,key,e,prices,wallet,next);
	});
	assert(next == after);
}
static void room(uint64 version = 8) {
	expect("SELECT room_type,layout_version FROM cz_home WHERE account_id=11 FOR UPDATE",
		version ? Rows{{"1",std::to_string(version)}} : Rows{});
}

static void purchases() {
	const Request starter{owner,0,0,0,protocol,desk::shop,0}, furniture{owner,0,0,0,protocol,desk::shop,4};
	room(0);
	const auto first = prepared(page(starter),desk::buy);
	assert(!first.a && !first.version && first.price == 600);
	room(); apply(owner,first,H::already_owned,725,725);
	room(0); page(furniture,H::missing);
	auto disabled = furniture; disabled.product = 1;
	room(); page(disabled,H::disabled);
	const char* debit = "UPDATE `characters` SET zeny=zeny-600 WHERE account_id=11 AND char_id=22 AND delete_date=0 AND zeny=725 LIMIT 1";
	const char* create = "INSERT INTO cz_home(account_id,room_type) VALUES(11,1)";
	room(0); expect(debit); expect(create,{},0,0,SQL_ERROR);
	apply(owner,first,H::database,725,725);
	room(0); expect(debit); expect(create);
	apply(owner,first,H::ok,725,125);

	room(7); room(7);
	const auto offer = page(furniture);
	const auto buy = prepared(offer,desk::buy);
	assert(buy.a == 4 && buy.price == 125 && buy.version == 7);
	HomeEdit forged = buy;
	assert(desk::prepare(offer,furniture,desk::buy,1,0,0,forged) == desk::stale && !forged.action);
	forged = buy; forged.price = 0; apply(owner,forged,H::invalid);
	forged = buy; --forged.price;
	apply(owner,forged,H::stale);
	apply(owner,buy,H::insufficient,124,124);
	room(8); apply(owner,buy,H::stale);
	const char* charge = "UPDATE `characters` SET zeny=zeny-125 WHERE account_id=11 AND char_id=22 AND delete_date=0 AND zeny=125 LIMIT 1";
	const char* acquire = "INSERT INTO cz_home_catalog(account_id,design_id,kind) VALUES(11,4,4)";
	room(7); room(7); expect(charge,{},0);
	apply(owner,buy,H::database); // wallet CAS lost: no catalogue insert
	room(7); room(7); expect(charge); expect(acquire,{},1,0);
	apply(owner,buy,H::database); // no permanent copy id: roll back the debit
	room(7); room(7); expect(charge); expect(acquire,{},1,4294967301ULL);
	apply(owner,buy,H::ok,125,0);

	cz_save::Manifest m{owner,cz_save::home_flag,0,0,17,0};
	cz_save::Receipt ack{owner,11,0,0,17,cz_save::Result::committed,0};
	assert(desk::receipt(m,buy,125,ack));
	++ack.wallet; assert(!desk::receipt(m,buy,125,ack)); --ack.wallet;
	++ack.bank; assert(!desk::receipt(m,buy,125,ack)); --ack.bank;
	++ack.touched; assert(!desk::receipt(m,buy,125,ack)); --ack.touched;
	++ack.revision; assert(!desk::receipt(m,buy,125,ack)); --ack.revision;
	++ack.key.operation; assert(!desk::receipt(m,buy,125,ack)); --ack.key.operation;
	m.mask = 1; assert(!desk::receipt(m,buy,125,ack));
	std::puts("OK: real quotes and purchases, price/zeny CAS, rollback after debit, copy id and receipt");
}

static const Rows placed{{"1","4294967301","1","1","6","0"}};
static void layout(const Rows& rows) {
	expect("SELECT slot_no,piece_id,x,y,direction,record_id FROM cz_home_layout "
		"WHERE account_id=11 ORDER BY slot_no LIMIT 41 FOR UPDATE",rows);
}
static void resolve() {
	expect("SELECT piece_id,design_id,kind FROM cz_home_catalog WHERE account_id=11 "
		"AND piece_id IN (4294967301) ORDER BY piece_id FOR UPDATE",{{"4294967301","4","4"}});
}
static void snapshot(uint64 version, const Rows& rows) {
	room(version); layout(rows);
	if (!rows.empty()) resolve();
}
static Reply owner_page(uint64 version, const Rows& rows, Rows bag) {
	snapshot(version,rows);
	expect("SELECT c.design_id,COUNT(*) FROM cz_home_catalog c LEFT JOIN cz_home_layout l "
		"ON l.account_id=c.account_id AND l.piece_id=c.piece_id WHERE c.account_id=11 AND c.kind=c.design_id "
		"AND c.design_id BETWEEN 1 AND 6 AND l.piece_id IS NULL GROUP BY c.design_id",std::move(bag));
	return page(own);
}
static void unplaced(Rows rows) {
	expect("SELECT c.piece_id FROM cz_home_catalog c LEFT JOIN cz_home_layout l "
		"ON l.account_id=c.account_id AND l.piece_id=c.piece_id WHERE c.account_id=11 AND c.design_id=4 "
		"AND c.kind=c.design_id AND l.piece_id IS NULL ORDER BY c.piece_id LIMIT 1 FOR UPDATE",std::move(rows));
}
static void replace(uint64 version, uint64 removed, const std::string& values, uint64 inserted = 1) {
	expect("UPDATE cz_home SET layout_version=layout_version+1 WHERE account_id=11 AND layout_version="+std::to_string(version));
	expect("DELETE FROM cz_home_layout WHERE account_id=11",{},removed);
	if (!values.empty()) expect("INSERT INTO cz_home_layout(account_id,slot_no,piece_id,x,y,direction,record_id) VALUES "+values,{},inserted);
}
static void layouts() {
	const auto empty = owner_page(7,{},{{"4","1"}});
	assert(empty.bag[3] == 1 && empty.version == 7);
	const auto put = prepared(empty,desk::place,4,9,3);
	HomeEdit e{};
	auto old = own; ++old.key.operation;
	assert(desk::prepare(empty,old,desk::place,4,9,3,e) == desk::stale);
	assert(desk::prepare(empty,own,desk::place,1,9,3,e) == desk::blocked);
	assert(desk::prepare(empty,own,desk::place,4,39,0,e) == desk::stale);
	assert(desk::prepare(empty,own,desk::place,4,43,0,e) == desk::stale);
	assert(desk::prepare(empty,own,desk::place,4,9,4,e) == desk::stale);
	e = put; e.b = 39; apply(owner,e,H::invalid);
	// Also catch a persisted piece on the reserved landing during real access.
	snapshot(7,{{"1","4294967301","3","5","0","0"}}); page(own,H::blocked);
	snapshot(8,{}); apply(owner,put,H::stale);
	snapshot(7,{}); unplaced({}); apply(owner,put,H::blocked);
	snapshot(7,{}); unplaced({{"4294967301"}}); room(7); resolve();
	replace(7,0,"(11,1,4294967301,1,1,6,0)"); apply(owner,put,H::ok);

	const auto occupied = owner_page(8,placed,{{"4","1"}});
	assert(occupied.grid[8] == 16 && occupied.bag[3] == 1);
	assert(desk::prepare(occupied,own,desk::place,4,9,0,e) == desk::blocked);
	// Bypass the page check. The new copy is free, but preview must reject
	// the overlapping draft before the version CAS or any DELETE.
	e = put; e.version = 8;
	snapshot(8,placed); unplaced({{"91"}}); room(8);
	expect("SELECT piece_id,design_id,kind FROM cz_home_catalog WHERE account_id=11 "
		"AND piece_id IN (4294967301,91) ORDER BY piece_id FOR UPDATE",{{"91","4","4"},{"4294967301","4","4"}});
	apply(owner,e,H::blocked);
	const auto move = prepared(occupied,desk::move,9,42);
	snapshot(8,placed); room(8); resolve(); replace(8,1,"(11,1,4294967301,6,5,6,0)",0);
	apply(owner,move,H::database); // failed rewrite after successful CAS and DELETE
	snapshot(8,placed); room(8); resolve(); replace(8,1,"(11,1,4294967301,6,5,6,0)");
	apply(owner,move,H::ok);
	const Rows moved{{"1","4294967301","6","5","6","0"}}, turned{{"1","4294967301","6","5","0","0"}};
	const auto rotate = prepared(owner_page(9,moved,{}),desk::turn,42);
	snapshot(9,moved); room(9); resolve(); replace(9,1,"(11,1,4294967301,6,5,0,0)");
	apply(owner,rotate,H::ok);
	const auto take = prepared(owner_page(10,turned,{}),desk::recall,42);
	snapshot(10,turned); room(10); replace(10,1,"");
	apply(owner,take,H::ok); // only the layout row disappears
	const auto recalled = owner_page(11,{},{{"4","1"}});
	assert(recalled.bag[3] == 1 && !recalled.grid[41]);
	std::puts("OK: owner floor, stock, entrance, overlap, stale page, same 64-bit copy placed/moved/turned/recalled, failed rewrite rollback");
}

static void friends(bool visiting, bool found = true, uint32 host = 22, uint32 visitor = 44) {
	const std::string ids = std::to_string(visiting ? visitor : host)+" AND f.friend_id="+
		std::to_string(visiting ? host : visitor)+" AND c.account_id="+(visiting ? "11" : "33");
	expect("SELECT 1 FROM `friends` f JOIN `friends` g ON g.char_id=f.friend_id AND g.friend_id=f.char_id "
		"JOIN `characters` c ON c.char_id=f.friend_id WHERE f.char_id="+ids+" AND c.delete_date=0 LIMIT 1 LOCK IN SHARE MODE",
		found ? Rows{{"1"}} : Rows{});
}
static const char* read_grant = "SELECT generation,expires_at,state,owner_char_id,guest_char_id FROM cz_home_acl "
	"WHERE account_id=11 AND guest_id=33 FOR UPDATE";
static void grant(uint64 generation, unsigned state, uint32 host = 22, uint32 visitor = 44, unsigned expires = 1600) {
	expect(read_grant,generation ? Rows{{std::to_string(generation),std::to_string(expires),std::to_string(state),
		std::to_string(host),std::to_string(visitor)}} : Rows{});
}
static void time_at(unsigned now) { expect("SELECT UNIX_TIMESTAMP()",{{std::to_string(now)}}); }
static void ticket(uint64 generation, unsigned state, unsigned now = 1000, uint32 host = 22, uint32 visitor = 44, unsigned expires = 1600) {
	room(); grant(generation,state,host,visitor,expires);
	if (state) time_at(now);
}
static void permissions() {
	const Request outgoing{owner,0,33,44,protocol,desk::outgoing,0}, incoming{guest,0,11,22,protocol,desk::incoming,0};
	const Request visit{guest,1,11,22,protocol,desk::visit,0};
	friends(false); ticket(0,0);
	const auto invite = prepared(page(outgoing),desk::invite);
	ticket(0,0); room(); friends(false,false); apply(owner,invite,H::denied);
	ticket(0,0); room(); friends(false); grant(0,0); time_at(1000);
	expect("INSERT INTO cz_home_acl(account_id,guest_id,owner_char_id,guest_char_id,generation,state,expires_at) VALUES(11,33,22,44,1,1,1600)");
	apply(owner,invite,H::ok);

	friends(true); ticket(1,1,1100);
	const auto pending = page(incoming);
	assert(pending.generation == 1 && pending.state == 1 && pending.left == 500);
	const auto accept = prepared(pending,desk::accept);
	ticket(2,1); apply(guest,accept,H::stale);
	ticket(1,2); apply(guest,accept,H::stale);
	ticket(1,1); room(); grant(1,1); friends(true,false); apply(guest,accept,H::denied);
	for (uint64 affected : {0,1}) {
		ticket(1,1,1100); room(); grant(1,1); friends(true); time_at(1100);
		expect("UPDATE cz_home_acl SET state=2 WHERE account_id=11 AND guest_id=33 AND generation=1 "
			"AND owner_char_id=22 AND guest_char_id=44 AND state=1 AND expires_at>UNIX_TIMESTAMP()",{},affected);
		apply(guest,accept,affected ? H::ok : H::expired);
	}

	friends(true,false); page(visit,H::denied);
	friends(true); ticket(1,1); page(visit,H::expired);
	friends(true); ticket(2,2); page(visit,H::expired);
	friends(true); ticket(1,2,1600); page(visit,H::expired);
	friends(true); ticket(1,2); room(); grant(1,2); friends(true,false); page(visit,H::denied);
	for (unsigned now : {1600,1599}) {
		friends(true); ticket(1,2,1599); room(); grant(1,2); friends(true); time_at(1599);
		layout(placed); resolve(); time_at(now); // no guest catalogue count, even on success
		const auto p = page(visit,now == 1600 ? H::expired : H::ok);
		if (now == 1600) continue;
		assert(p.state == 2 && p.left == 1 && p.grid[8] == 16);
		for (unsigned i = 0; i < desk::designs; ++i) assert(!p.bag[i]);
		auto leak = p; leak.bag[3] = 1; assert(!desk::matches(leak,visit));
		HomeEdit e{};
		assert(desk::prepare(p,visit,desk::move,9,42,0,e) == desk::stale);
		assert(desk::prepare(p,visit,desk::clear,0,0,0,e) == desk::stale);
	}

	friends(false); ticket(1,2,1600);
	const auto expired = page(outgoing);
	assert(expired.generation == 1 && !expired.state && !expired.left);
	const auto renew = prepared(expired,desk::invite);
	ticket(1,2,1600); room(); friends(false); grant(1,2); time_at(1600);
	expect("UPDATE cz_home_acl SET state=1,generation=generation+1,expires_at=2200,owner_char_id=22,guest_char_id=44 "
		"WHERE account_id=11 AND guest_id=33 AND generation=1");
	apply(owner,renew,H::ok);
	ticket(2,0); apply(owner,renew,H::stale); // still inactive, but no longer the same grant

	friends(false); ticket(1,2);
	const auto revoke = prepared(page(outgoing),desk::revoke);
	ticket(2,2); apply(owner,revoke,H::stale);
	ticket(1,2); room();
	expect("UPDATE cz_home_acl SET state=0 WHERE account_id=11 AND guest_id=33 AND generation=1 "
		"AND owner_char_id=22 AND guest_char_id=44 AND state IN (1,2)");
	apply(owner,revoke,H::ok);
	const auto clear = prepared(owner_page(8,placed,{}),desk::clear);
	auto targeted = clear; targeted.peer = 33; apply(owner,targeted,H::invalid);
	room(9); apply(owner,clear,H::stale);
	const char* close = "UPDATE cz_home_acl SET state=0 WHERE account_id=11 AND state IN (1,2) AND owner_char_id>0 AND guest_char_id>0";
	room(); expect(close,{},0,0,SQL_ERROR); apply(owner,clear,H::database);
	room(); expect(close,{},3); apply(owner,clear,H::ok);
	room(); expect(close,{},0); apply(owner,clear,H::ok);
	std::puts("OK: directional invite/accept/revoke, fresh mutual checks, expiry and generation, guest grid only, owner-only clear");
}
// Even if the alternate characters are mutual friends, they may not borrow
// a live generation. Exercise each side separately and both sides together.
static void character_pairs() {
	for (unsigned change : {1,2,3}) {
		auto a = owner, b = guest;
		if (change & 1) ++a.cid;
		if (change & 2) ++b.cid;
		const Request outgoing{a,0,b.aid,b.cid,protocol,desk::outgoing,0};
		const Request incoming{b,0,a.aid,a.cid,protocol,desk::incoming,0};
		const Request visit{b,1,a.aid,a.cid,protocol,desk::visit,0};
		friends(true,true,a.cid,b.cid); room(); grant(1,1);
		const auto hidden = page(incoming);
		assert(!hidden.generation && !hidden.state && !hidden.left);
		HomeEdit e{};
		assert(desk::prepare(hidden,incoming,desk::accept,0,0,0,e) == desk::stale);
		const HomeEdit accept{8,1,11,a.cid,0,protocol,desk::accept,0,0,0,1};
		room(); grant(1,1); apply(b,accept,H::denied);
		friends(true,true,a.cid,b.cid); room(); grant(1,2);
		const auto refused = page(visit,H::expired);
		const Reply empty{};
		assert(!std::memcmp(&refused,&empty,sizeof(empty)));
		friends(false,true,a.cid,b.cid); ticket(1,2);
		const auto other = page(outgoing);
		assert(!other.generation && !other.state && !other.left);
		assert(desk::prepare(other,outgoing,desk::revoke,0,0,0,e) == desk::stale);
		ticket(1,2); apply(a,prepared(other,desk::invite),H::denied);
		const HomeEdit revoke{8,1,33,b.cid,0,protocol,desk::revoke,0,0,0,2};
		ticket(1,2); apply(a,revoke,H::denied);

		// Also enforce the pair in the fresh lower-level reads, independently
		// of the page guard. The caller knows the real account ids and generation.
		const desk::Actor host{11,a.cid}, visitor{33,b.cid};
		const auto h = desk::hooks(visitor,host,prices);
		room(); grant(1,1);
		transaction(H::denied,[&](cz_char::Transaction& outer) {
			return cz_home::accept({outer,visitor,h,true},11,1);
		});
		room(); grant(1,2);
		transaction(H::denied,[&](cz_char::Transaction& outer) {
			cz_home::Scene scene;
			return cz_home::access({outer,visitor,h,true},11,cz_home::Action::enter,scene);
		});
	}

	// Rebinding is a new invitation, never acceptance of the old one. The
	// account-pair row survives and the former generation cannot be reused.
	auto a = owner, b = guest; ++a.cid; ++b.cid;
	const Request outgoing{a,0,33,45,protocol,desk::outgoing,0}, incoming{b,0,11,23,protocol,desk::incoming,0};
	friends(false,true,23,45); ticket(7,2,1600);
	const auto renew = prepared(page(outgoing),desk::invite);
	assert(renew.generation == 7 && !renew.state && renew.character == 45);
	ticket(7,2,1600); room(); friends(false,true,23,45); grant(7,2); time_at(1600);
	expect("UPDATE cz_home_acl SET state=1,generation=generation+1,expires_at=2200,owner_char_id=23,guest_char_id=45 "
		"WHERE account_id=11 AND guest_id=33 AND generation=7");
	apply(a,renew,H::ok);
	ticket(8,1,1601,23,45,2200); apply(a,renew,H::stale);
	friends(true,true,23,45); ticket(8,1,1601,23,45,2200);
	const auto accept = prepared(page(incoming),desk::accept);
	assert(accept.generation == 8 && accept.state == 1);
	auto replay = accept; replay.generation = 7;
	ticket(8,1,1601,23,45,2200); apply(b,replay,H::stale);
	ticket(8,1,1601,23,45,2200); room(); grant(8,1,23,45,2200); friends(true,true,23,45); time_at(1601);
	expect("UPDATE cz_home_acl SET state=2 WHERE account_id=11 AND guest_id=33 AND generation=8 "
		"AND owner_char_id=23 AND guest_char_id=45 AND state=1 AND expires_at>UNIX_TIMESTAMP()");
	apply(b,accept,H::ok);
	friends(true); room(); grant(8,2,23,45,2200);
	page({guest,8,11,22,protocol,desk::visit,0},H::expired); // even with the new generation
	friends(true,true,23,45); ticket(8,2,1601,23,45,2200); room(); grant(8,2,23,45,2200);
	friends(true,true,23,45); time_at(1601); layout(placed); resolve(); time_at(1601);
	const auto seen = page({b,8,11,23,protocol,desk::visit,0});
	assert(seen.grid[8] == 16 && seen.left == 599);

	// Missing columns and invalid legacy identities must never act like an
	// empty ACL. The owner's bulk close does not require the original character.
	room(); expect(read_grant,{},0,0,SQL_ERROR); apply(a,renew,H::database);
	friends(true,true,23,45); room(); grant(8,1,23,0); page(incoming,H::database);
	const HomeEdit clear{8,0,0,0,0,protocol,desk::clear,0,0,0,0};
	room(); expect("UPDATE cz_home_acl SET state=0 WHERE account_id=11 AND state IN (1,2) AND owner_char_id>0 AND guest_char_id>0",{},1);
	apply(owner,clear,H::ok);
	std::puts("OK: hidden mismatched pairs, fresh acceptance/access denial, expired rebind, generation fencing, old schema failure");
}
int main() {
	std::strcpy(schema_config.char_db,"characters");
	std::strcpy(schema_config.friend_db,"friends");
	purchases();
	layouts();
	permissions();
	character_pairs();
}
