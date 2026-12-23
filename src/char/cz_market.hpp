// Copyright (c) rAthena Dev Teams - Licensed under GNU GPL
// For more information, see LICENCE in the main folder

#ifndef CZ_MARKET_HPP
#define CZ_MARKET_HPP

#include <charconv>
#include <functional>
#include <string>
#include <vector>

#include <common/cz_market_material.hpp>
#include <common/sql.hpp>

namespace cz_market {

// The char handler owns ONE pinned, non-reconnecting InnoDB transaction. Authenticate
// the actor, lock all accounts then characters in a stable order (including the
// previous leader), reject pending deletion and check asset versions/idempotency.
// Commit asset versions and the receipt together with the market ONLY on ok. On
// any other result or exception roll back everything, including staged callbacks.
// Do not send packets, mutate live inventories or acknowledge before commit.
enum class Result : uint8 {
	ok, invalid, disabled, denied, not_found, stale, expired, not_due, limit,
	bid_too_low, has_bid, insufficient, no_space, blocked, database
};

enum class Kind : uint8 { fixed = 1, request = 2, auction = 3 };
enum class Reason : uint8 { purchase = 1, proceeds = 2, refund = 3, returned = 4 };
enum class Scope : uint8 { all, mine, leading };

struct Party {
	uint32 account_id = 0, char_id = 0;
	bool valid() const { return account_id && char_id; }
};

struct Ref {
	uint64 id = 0, version = 0;
};

// Internal lock hint only; never serialize identities to clients or logs.
struct Participants {
	Ref ref;
	Party owner, leader;
	uint64 expires_at = 0;
};

struct Policy {
	item_types type = IT_UNKNOWN;
	bool tradable = false, stackable = false;
};

struct Hooks {
	// Trusted server item DB, never request flags. Check availability, trade and
	// auction restrictions on both the item and its cards, without GM overrides.
	std::function<Policy(const item&)> policy;
	// Debit exactly quantity from the locked slot/key, returning the COMPLETE
	// original row before subtraction. Never reconstruct it from a client packet.
	std::function<Result(Sql&, Party, uint32 source, uint32 quantity, item& before)> take_item;
	// Credit exactly this snapshot (id=0 means allocate a fresh inventory row).
	// Enforce slot, weight, stack, UID and Zeny limits; no clamping/partial writes.
	std::function<Result(Sql&, Party, const item&)> give_item;
	std::function<Result(Sql&, Party, uint32)> take_zeny, give_zeny;
};

struct Tx {
	Sql& db;
	Party actor;
	const Hooks& hooks;
	bool enabled = false; // new trade only; never gates release of existing escrow
};

struct Post {
	Kind kind = Kind::fixed;
	t_itemid nameid = 0;
	uint32 source = 0, quantity = 0, hours = 0;
	uint64 price = 0, bid_step = 0; // whole lot for fixed/auction, per unit for request
};

struct Listing {
	Ref ref;
	Kind kind;
	item goods; // amount = remaining; no inventory/creator identifiers
	uint32 price, bid_step, high_bid;
	uint64 expires_at;
	bool mine, leading, eligible;
	uint32 gross;
};

struct Claim {
	Ref ref;
	uint64 order_id;
	Reason reason;
	uint32 balance; // units for purchase/returned, otherwise Zeny
	bool splittable;
	item goods;
	bool plain{}; // derived before the public preview removes unique and favourite markers
};

inline constexpr uint32 max_active = 20, max_page = 50;

namespace detail {

static_assert(MAX_SLOTS == 4 && MAX_ITEM_RDM_OPT == 5, "Update cz_market.sql and item codec");
static_assert(MAX_AMOUNT <= INT16_MAX && MAX_ZENY <= INT32_MAX, "Check market limits");

enum class State : uint8 { open, filled, cancelled, expired };

struct Order : Participants {
	Kind kind{};
	uint32 price = 0, step = 0, held = 0, gross = 0, fee = 0, remaining = 0;
	item goods{}; // immutable, original quantity
	bool split = false, due = false;
};

// Only integral parameters and fixed SQL fragments are used. Never interpolate
// names, query text, table names or filters from a packet. No SQL debug dumps.
using std::to_string;

struct Row {
	Sql& db;
	size_t col = 0;
	bool ok = true;

	template <class T> T get() {
		char* data = nullptr;
		size_t len = 0;
		T value{};
		if (!ok || Sql_GetData(&db, col++, &data, &len) != SQL_SUCCESS || !data || !len) {
			ok = false;
			return {};
		}
		auto parsed = std::from_chars(data, data + len, value);
		ok = parsed.ec == std::errc{} && parsed.ptr == data + len;
		return value;
	}
};

template <class F> inline Result rows(Sql& db, const std::string& query, F read) {
	struct Cleanup {
		Sql& db;
		~Cleanup() { Sql_FreeResult(&db); }
	} cleanup{db};
	if (Sql_QueryStr(&db, query.c_str()) != SQL_SUCCESS)
		return Result::database;
	int32 status;
	while ((status = Sql_NextRow(&db)) == SQL_SUCCESS) {
		Row row{db};
		if (!read(row) || !row.ok || row.col != Sql_NumColumns(&db))
			return Result::database;
	}
	return status == SQL_NO_DATA ? Result::ok : Result::database;
}

inline Result change(Sql& db, const std::string& query) {
	if (Sql_QueryStr(&db, query.c_str()) != SQL_SUCCESS)
		return Result::database;
	return Sql_NumRowsAffected(&db) == 1 ? Result::ok : Result::stale;
}

inline bool same(Party a, Party b) {
	return a.account_id == b.account_id && a.char_id == b.char_id;
}

inline bool overlaps(Party a, Party b) {
	return a.account_id == b.account_id || a.char_id == b.char_id;
}

inline bool allowed(const item& i) {
	// No rental (even if not yet expired), binding, equipped/switch gear or pet marker.
	return i.nameid && i.amount > 0 && i.amount <= MAX_AMOUNT && !i.expire_time &&
		!i.bound && !i.equip && !i.equipSwitch && i.card[0] != 0x0100;
}

inline bool plain_material(const item& i) {
	if (!material(i.nameid) || i.identify != 1 || i.refine || i.attribute || i.enchantgrade ||
		i.favorite || i.unique_id)
		return false;
	for (int j = 0; j < MAX_SLOTS; ++j)
		if (i.card[j])
			return false;
	for (int j = 0; j < MAX_ITEM_RDM_OPT; ++j)
		if (i.option[j].id || i.option[j].value || i.option[j].param)
			return false;
	return true;
}

inline bool permitted(const Hooks& hooks, const item& i, Kind kind, bool& split) {
	if (!hooks.policy || !allowed(i))
		return false;
	const Policy p = hooks.policy(i);
	if (!p.tradable)
		return false;
	switch (p.type) {
		case IT_HEALING: case IT_USABLE: case IT_ETC: case IT_CARD: case IT_DELAYCONSUME:
			break;
		default: // unknown, equipment, pet eggs/armor, cash items
			return false;
	}
	split = p.stackable && !i.unique_id;
	if (kind == Kind::request)
		return p.type == IT_ETC && split && plain_material(i);
	return split || i.amount == 1;
}

inline Result escrow_item(const Tx& tx, Kind kind, t_itemid nameid, uint32 source,
	uint32 quantity, item& goods, bool& split) {
	if (!tx.hooks.take_item || !tx.hooks.policy)
		return Result::denied;
	Result r = tx.hooks.take_item(tx.db, tx.actor, source, quantity, goods);
	if (r != Result::ok)
		return r;
	if (goods.nameid != nameid || !permitted(tx.hooks, goods, kind, split) ||
		quantity > static_cast<uint32>(goods.amount))
		return Result::denied;
	goods.id = 0; // never reuse the source inventory primary key
	goods.amount = static_cast<int16>(quantity);
	return Result::ok;
}

inline item preview(item i) {
	i.id = 0;
	i.unique_id = 0; // may encode the original character
	i.favorite = 0;
	if (i.card[0] == 0x00fe || i.card[0] == 0x00ff)
		i.card[2] = i.card[3] = 0; // creator in a produced/forged item
	return i;
}

// equip, equip_switch, expire_time and bound must be zero at admission; the
// zero-initialized item restores them. The database row id is not item identity.
inline constexpr char item_columns[] =
	"quantity,splittable,nameid,identify,refine,attribute,favorite,enchantgrade,unique_id,"
	"card0,card1,card2,card3,option_id0,option_val0,option_parm0,option_id1,option_val1,option_parm1,"
	"option_id2,option_val2,option_parm2,option_id3,option_val3,option_parm3,option_id4,option_val4,option_parm4";

inline std::string item_values(const item& i, bool split) {
	std::string values = to_string(i.amount) + "," + to_string(split) + "," + to_string(i.nameid) + "," +
		to_string(static_cast<uint8>(i.identify)) + "," + to_string(static_cast<uint8>(i.refine)) + "," +
		to_string(static_cast<uint8>(i.attribute)) + "," + to_string(static_cast<uint8>(i.favorite)) + "," +
		to_string(i.enchantgrade) + "," + to_string(i.unique_id);
	for (int j = 0; j < MAX_SLOTS; ++j)
		values += "," + to_string(i.card[j]);
	for (int j = 0; j < MAX_ITEM_RDM_OPT; ++j)
		values += "," + to_string(i.option[j].id) + "," + to_string(i.option[j].value) +
			"," + to_string(static_cast<int8>(i.option[j].param));
	return values;
}

inline bool read_item(Row& row, item& i, bool& split) {
	i = {};
	i.amount = row.get<int16>();
	const uint8 flag = row.get<uint8>();
	split = flag == 1;
	i.nameid = row.get<t_itemid>();
	i.identify = static_cast<char>(row.get<uint8>());
	i.refine = static_cast<char>(row.get<uint8>());
	i.attribute = static_cast<char>(row.get<uint8>());
	i.favorite = static_cast<char>(row.get<uint8>());
	i.enchantgrade = row.get<uint8>();
	i.unique_id = row.get<uint64>();
	for (int j = 0; j < MAX_SLOTS; ++j)
		i.card[j] = row.get<t_itemid>();
	for (int j = 0; j < MAX_ITEM_RDM_OPT; ++j) {
		i.option[j].id = row.get<int16>();
		i.option[j].value = row.get<int16>();
		i.option[j].param = static_cast<char>(row.get<int8>());
	}
	return row.ok && allowed(i) && flag <= 1 && (split ? !i.unique_id : i.amount == 1);
}

inline constexpr char party_columns[] =
	"order_id,version,account_id,char_id,bid_account_id,bid_char_id,expires_at";

inline bool read_parties(Row& row, Participants& p) {
	p.ref = {row.get<uint64>(), row.get<uint64>()};
	p.owner = {row.get<uint32>(), row.get<uint32>()};
	p.leader = {row.get<uint32>(), row.get<uint32>()};
	p.expires_at = row.get<uint64>();
	return row.ok && p.ref.id && p.ref.version && p.owner.valid() && p.expires_at &&
		((!p.leader.account_id && !p.leader.char_id) || (p.leader.valid() && !overlaps(p.owner, p.leader)));
}

inline std::string order_query() {
	return std::string("SELECT ") + party_columns +
		",kind,price,bid_step,held_zeny,gross_zeny,fee_zeny,remaining,expires_at<=UNIX_TIMESTAMP()," +
		item_columns + " FROM cz_market_orders WHERE state=0";
}

inline bool read_order(Row& row, Order& o) {
	if (!read_parties(row, o))
		return false;
	o.kind = static_cast<Kind>(row.get<uint8>());
	o.price = row.get<uint32>();
	o.step = row.get<uint32>();
	o.held = row.get<uint32>();
	o.gross = row.get<uint32>();
	o.fee = row.get<uint32>();
	o.remaining = row.get<uint32>();
	o.due = row.get<uint8>() != 0;
	if (!read_item(row, o.goods, o.split) || !o.price || o.price > MAX_ZENY || o.held > MAX_ZENY ||
		!o.remaining || o.remaining > static_cast<uint32>(o.goods.amount))
		return false;
	const uint64 quantity = o.goods.amount;
	if (o.kind == Kind::request)
		return !o.step && !o.leader.valid() && o.split && plain_material(o.goods) &&
			quantity * o.price <= MAX_ZENY && o.held == uint64(o.remaining) * o.price &&
			o.gross == (quantity - o.remaining) * o.price && o.fee == o.gross / 50;
	if (o.remaining != quantity || o.gross || o.fee)
		return false;
	if (o.kind == Kind::fixed)
		return !o.step && !o.held && !o.leader.valid();
	return o.kind == Kind::auction && o.step && o.step <= MAX_ZENY &&
		(o.leader.valid() ? o.held >= o.price : !o.held);
}

inline Result lock(Sql& db, Ref expected, Order& o, bool settling = false) {
	if (!expected.id || !expected.version || expected.version == UINT64_MAX)
		return Result::invalid;
	Result r = rows(db, order_query() + " AND order_id=" + to_string(expected.id) + " FOR UPDATE",
		[&](Row& row) { return read_order(row, o); });
	if (r != Result::ok)
		return r;
	if (!o.ref.id)
		return Result::not_found;
	if (o.ref.version != expected.version)
		return Result::stale;
	if (o.due != settling)
		return settling ? Result::not_due : Result::expired;
	return Result::ok;
}

inline Result trade_order(const Tx& tx, Ref expected, Kind kind, Order& o) {
	if (!tx.enabled)
		return Result::disabled;
	if (!tx.actor.valid())
		return Result::denied;
	Result r = lock(tx.db, expected, o);
	if (r != Result::ok)
		return r;
	bool split = false;
	if (o.kind != kind || overlaps(tx.actor, o.owner) || !permitted(tx.hooks, o.goods, kind, split) || split != o.split)
		return Result::denied;
	return Result::ok;
}

// The guarded write rechecks database time after any lock wait or asset callback.
inline Result advance(Sql& db, const Order& o, State state) {
	return change(db, "UPDATE cz_market_orders SET version=version+1,state=" + to_string(static_cast<uint8>(state)) +
		",remaining=" + to_string(o.remaining) + ",held_zeny=" + to_string(o.held) +
		",gross_zeny=" + to_string(o.gross) + ",fee_zeny=" + to_string(o.fee) +
		",bid_account_id=" + to_string(o.leader.account_id) + ",bid_char_id=" + to_string(o.leader.char_id) +
		" WHERE state=0 AND order_id=" + to_string(o.ref.id) + " AND version=" + to_string(o.ref.version) +
		(o.due ? " AND expires_at<=UNIX_TIMESTAMP()" : " AND expires_at>UNIX_TIMESTAMP()"));
}

inline Result deliver(Sql& db, const Order& o, Party to, Reason reason, uint32 amount) {
	if (!to.valid() || !amount || amount > MAX_ZENY)
		return Result::invalid;
	return change(db, "INSERT INTO cz_market_claims (order_id,source_version,account_id,char_id,reason,balance,created_at) VALUES (" +
		to_string(o.ref.id) + "," + to_string(o.ref.version) + "," + to_string(to.account_id) + "," +
		to_string(to.char_id) + "," + to_string(static_cast<uint8>(reason)) + "," + to_string(amount) + ",UNIX_TIMESTAMP())");
}

// Fee = floor(cumulative executed Zeny * 2 / 100). Charge only the delta on
// each fill, so splitting one request cannot avoid the fee. A 1-Zeny fill can
// cross a rounding boundary and have zero net proceeds. Never tax refunds.
inline Result sale(Sql& db, Order& o, Party buyer, Party seller, uint32 quantity, uint32 gross) {
	if (!quantity || quantity > o.remaining || !gross || gross > MAX_ZENY - o.gross ||
		(o.kind != Kind::fixed && gross > o.held))
		return Result::invalid;
	o.gross += gross;
	const uint32 fee = o.gross / 50 - o.fee;
	o.fee += fee;
	o.remaining -= quantity;
	if (o.kind != Kind::fixed)
		o.held -= gross;
	Result r = advance(db, o, o.remaining ? State::open : State::filled);
	if (r == Result::ok)
		r = deliver(db, o, buyer, Reason::purchase, quantity);
	if (r == Result::ok && gross > fee)
		r = deliver(db, o, seller, Reason::proceeds, gross - fee);
	return r;
}

inline Result release(Sql& db, Order& o) {
	const bool refund = o.kind == Kind::request;
	const uint32 balance = refund ? o.held : o.remaining;
	o.remaining = o.held = 0;
	Result r = advance(db, o, o.due ? State::expired : State::cancelled);
	return r == Result::ok ? deliver(db, o, o.owner, refund ? Reason::refund : Reason::returned, balance) : r;
}

inline std::string claim_query(Party actor) {
	return std::string("SELECT c.claim_id,c.version,c.order_id,c.reason,c.balance,") + item_columns +
		" FROM cz_market_claims c JOIN cz_market_orders o ON o.order_id=c.order_id WHERE c.balance>0 AND c.account_id=" +
		to_string(actor.account_id) + " AND c.char_id=" + to_string(actor.char_id);
}

inline bool read_claim(Row& row, Claim& c) {
	c.ref = {row.get<uint64>(), row.get<uint64>()};
	c.order_id = row.get<uint64>();
	c.reason = static_cast<Reason>(row.get<uint8>());
	c.balance = row.get<uint32>();
	if (!c.ref.id || !c.ref.version || !c.order_id || !c.balance || c.balance > MAX_ZENY ||
		!read_item(row, c.goods, c.splittable))
		return false;
	if (c.reason == Reason::purchase || c.reason == Reason::returned) {
		if (c.balance > static_cast<uint32>(c.goods.amount))
			return false;
		c.goods.amount = static_cast<int16>(c.balance);
		c.plain = c.splittable && allowed(c.goods) && plain_material(c.goods);
	} else if (c.reason == Reason::refund || c.reason == Reason::proceeds) {
		c.goods = {};
		c.splittable = true;
	} else {
		return false;
	}
	return true;
}

} // namespace detail

// Preflight only. Lock the actor plus these parties externally, then submit the
// same Ref. Check it here too: a guessed future version must never let the caller
// lock one leader and refund a different one after an intervening bid.
[[nodiscard]] inline Result participants(Sql& db, Ref expected, Participants& out) {
	out = {};
	if (!expected.id || !expected.version)
		return Result::invalid;
	Result r = detail::rows(db, std::string("SELECT ") + detail::party_columns +
		" FROM cz_market_orders WHERE state=0 AND order_id=" + std::to_string(expected.id),
		[&](detail::Row& row) { return detail::read_parties(row, out); });
	if (r != Result::ok || !out.ref.id)
		return r == Result::ok ? Result::not_found : r;
	return out.ref.version == expected.version ? Result::ok : Result::stale;
}

[[nodiscard]] inline Result publish(const Tx& tx, const Post& p, Ref& created) {
	created = {};
	if (!tx.enabled)
		return Result::disabled;
	if (!tx.actor.valid() || !p.nameid || !p.quantity || p.quantity > MAX_AMOUNT ||
		(p.hours != 24 && p.hours != 72) || !p.price || p.price > MAX_ZENY ||
		(p.kind != Kind::fixed && p.kind != Kind::request && p.kind != Kind::auction) ||
		(p.kind == Kind::auction ? (!p.bid_step || p.bid_step > MAX_ZENY) : p.bid_step != 0))
		return Result::invalid;
	if (p.kind == Kind::request && (!material(p.nameid) || p.price * p.quantity > MAX_ZENY))
		return Result::invalid;

	// Current read, not a repeatable-read snapshot. The caller's account lock
	// serializes inserts even for an empty result or READ COMMITTED isolation.
	using std::to_string;
	uint32 active = 0;
	Result r = detail::rows(tx.db, "SELECT order_id FROM cz_market_orders WHERE state=0 AND account_id=" +
		to_string(tx.actor.account_id) + " AND expires_at>UNIX_TIMESTAMP() LIMIT " + to_string(max_active) + " FOR UPDATE",
		[&](detail::Row& row) { ++active; return row.get<uint64>() != 0; });
	if (r != Result::ok)
		return r;
	if (active >= max_active)
		return Result::limit;

	item goods{};
	bool split = false;
	uint32 held = 0;
	if (p.kind == Kind::request) {
		goods.nameid = p.nameid;
		goods.amount = static_cast<int16>(p.quantity);
		goods.identify = 1;
		if (!tx.hooks.take_zeny || !detail::permitted(tx.hooks, goods, p.kind, split))
			return Result::denied;
		held = static_cast<uint32>(p.price * p.quantity);
		r = tx.hooks.take_zeny(tx.db, tx.actor, held);
	} else {
		r = detail::escrow_item(tx, p.kind, p.nameid, p.source, p.quantity, goods, split);
	}
	if (r != Result::ok)
		return r;
	r = detail::change(tx.db, std::string("INSERT INTO cz_market_orders (kind,account_id,char_id,created_at,expires_at,") +
		"price,bid_step,held_zeny,remaining," + detail::item_columns + ") VALUES (" + to_string(static_cast<uint8>(p.kind)) +
		"," + to_string(tx.actor.account_id) + "," + to_string(tx.actor.char_id) + ",UNIX_TIMESTAMP(),UNIX_TIMESTAMP()+" +
		to_string(p.hours * 3600u) + "," + to_string(p.price) + "," + to_string(p.bid_step) + "," + to_string(held) +
		"," + to_string(p.quantity) + "," + detail::item_values(goods, split) + ")");
	if (r != Result::ok)
		return r;
	created = {Sql_LastInsertId(&tx.db), 1};
	return created.id ? Result::ok : Result::database;
}

[[nodiscard]] inline Result buy(const Tx& tx, Ref expected) {
	detail::Order o;
	Result r = detail::trade_order(tx, expected, Kind::fixed, o);
	if (r != Result::ok)
		return r;
	if (!tx.hooks.take_zeny)
		return Result::denied;
	r = tx.hooks.take_zeny(tx.db, tx.actor, o.price);
	return r == Result::ok ? detail::sale(tx.db, o, tx.actor, o.owner, o.remaining, o.price) : r;
}

[[nodiscard]] inline Result fill(const Tx& tx, Ref expected, uint32 source, uint32 quantity) {
	detail::Order o;
	Result r = detail::trade_order(tx, expected, Kind::request, o);
	if (r != Result::ok)
		return r;
	if (!quantity || quantity > o.remaining)
		return Result::invalid;
	item supplied{};
	bool split = false;
	r = detail::escrow_item(tx, o.kind, o.goods.nameid, source, quantity, supplied, split);
	if (r != Result::ok)
		return r;
	// Both snapshots are canonical plain_material, so the order template is exact.
	const uint64 gross = uint64(quantity) * o.price;
	if (gross > o.held)
		return Result::invalid;
	return detail::sale(tx.db, o, o.owner, tx.actor, quantity, static_cast<uint32>(gross));
}

[[nodiscard]] inline Result bid(const Tx& tx, Ref expected, uint64 amount) {
	detail::Order o;
	Result r = detail::trade_order(tx, expected, Kind::auction, o);
	if (r != Result::ok)
		return r;
	if (!tx.hooks.take_zeny || detail::overlaps(tx.actor, o.leader))
		return Result::denied;
	if (!amount || amount > MAX_ZENY)
		return Result::invalid;
	if (amount < (o.held ? uint64(o.held) + o.step : o.price))
		return Result::bid_too_low;
	const Party old = o.leader;
	const uint32 refund = o.held;
	o.leader = tx.actor;
	o.held = static_cast<uint32>(amount);
	r = tx.hooks.take_zeny(tx.db, tx.actor, o.held); // entire new bid, never just the delta
	if (r == Result::ok)
		r = detail::advance(tx.db, o, detail::State::open);
	if (r == Result::ok && refund)
		r = detail::deliver(tx.db, o, old, Reason::refund, refund);
	return r;
}

[[nodiscard]] inline Result cancel(const Tx& tx, Ref expected) {
	detail::Order o;
	Result r = detail::lock(tx.db, expected, o);
	if (r != Result::ok)
		return r;
	if (!detail::same(tx.actor, o.owner))
		return Result::denied;
	if (o.leader.valid())
		return Result::has_bid;
	return detail::release(tx.db, o);
}

// Non-locking restart/timer scan. Page by (expires_at, order_id), wrap to (0,0)
// after a pass. Handle each hint separately under normal external locks/txn.
[[nodiscard]] inline Result scan_due(Sql& db, std::vector<Participants>& out, uint32 limit = max_page,
	uint64 after_time = 0, uint64 after_id = 0) {
	out.clear();
	if (!limit || limit > max_page)
		return Result::invalid;
	using std::to_string;
	return detail::rows(db, std::string("SELECT ") + detail::party_columns +
		" FROM cz_market_orders WHERE state=0 AND expires_at<=UNIX_TIMESTAMP() AND (expires_at>" +
		to_string(after_time) + " OR (expires_at=" + to_string(after_time) + " AND order_id>" + to_string(after_id) +
		")) ORDER BY expires_at,order_id LIMIT " + to_string(limit),
		[&](detail::Row& row) { return detail::read_parties(row, out.emplace_back()); });
}

[[nodiscard]] inline Result settle_due(Sql& db, Ref expected) {
	detail::Order o;
	Result r = detail::lock(db, expected, o, true);
	if (r != Result::ok)
		return r;
	if (o.leader.valid())
		return detail::sale(db, o, o.leader, o.owner, o.remaining, o.held);
	return detail::release(db, o);
}

// Explicit exact amount. On insufficient capacity the handler rolls back and
// the same claim/version remains available for a smaller request or later retry.
// The counter may take only an entire unchanged row. Other callers keep
// the existing explicit-quantity contract. Check under the very same row lock.
struct WholeClaim { uint64 order; Reason reason; t_itemid material_id = 0; };
[[nodiscard]] inline Result claim(const Tx& tx, Ref expected, uint64 amount, const WholeClaim* whole = nullptr) {
	if (!tx.actor.valid() || !expected.id || !expected.version || expected.version == UINT64_MAX || !amount)
		return Result::invalid;
	using std::to_string;
	Claim c{};
	Result r = detail::rows(tx.db, detail::claim_query(tx.actor) + " AND c.claim_id=" + to_string(expected.id) +
		" FOR UPDATE", [&](detail::Row& row) { return detail::read_claim(row, c); });
	if (r != Result::ok)
		return r;
	if (!c.ref.id)
		return Result::not_found;
	if (c.ref.id != expected.id || c.ref.version != expected.version)
		return Result::stale;
	if (whole) {
		if (c.order_id != whole->order || c.reason != whole->reason || c.balance != amount ||
			c.goods.nameid != whole->material_id) return Result::stale;
		if (whole->material_id) {
			if (!c.plain || (c.reason != Reason::purchase && c.reason != Reason::returned)) return Result::stale;
		} else if (c.reason != Reason::proceeds && c.reason != Reason::refund) return Result::stale;
	}
	if (amount > c.balance || (!c.splittable && amount != c.balance))
		return Result::invalid;
	if (c.goods.nameid) {
		if (!tx.hooks.give_item)
			return Result::denied;
		c.goods.amount = static_cast<int16>(amount);
		r = tx.hooks.give_item(tx.db, tx.actor, c.goods);
	} else {
		if (!tx.hooks.give_zeny)
			return Result::denied;
		r = tx.hooks.give_zeny(tx.db, tx.actor, whole ? c.balance : static_cast<uint32>(amount));
	}
	if (r != Result::ok)
		return r;
	const std::string where = " WHERE claim_id=" + to_string(expected.id) + " AND version=" +
		to_string(expected.version) + " AND account_id=" + to_string(tx.actor.account_id) +
		" AND char_id=" + to_string(tx.actor.char_id) + " AND balance=" + to_string(c.balance);
	return detail::change(tx.db, "UPDATE cz_market_claims SET version=version+1,balance=" +
		to_string(c.balance - amount) + where);
}

// Both deletion reservation and final deletion must hold the same character
// lock as trading until their write completes. Fail closed on ANY non-ok result.
[[nodiscard]] inline Result check_delete(Sql& db, uint32 char_id) {
	if (!char_id)
		return Result::invalid;
	for (const char* query : {
		"SELECT order_id FROM cz_market_orders WHERE state=0 AND char_id=",
		"SELECT order_id FROM cz_market_orders WHERE state=0 AND bid_char_id=",
		"SELECT claim_id FROM cz_market_claims WHERE balance>0 AND char_id="}) {
		bool found = false;
		Result r = detail::rows(db, query + std::to_string(char_id) + " LIMIT 1 FOR UPDATE",
			[&](detail::Row& row) { found = true; return row.get<uint64>() != 0; });
		if (r != Result::ok)
			return r;
		if (found)
			return Result::blocked;
	}
	return Result::ok;
}

// Keyset pagination, after_id=0 for the first page. Discard output on non-ok.
[[nodiscard]] inline Result list_orders(Sql& db, Party viewer, std::vector<Listing>& out, uint64 after_id = 0,
	uint32 limit = max_page, Scope scope = Scope::all, t_itemid nameid = 0) {
	out.clear();
	if (!viewer.valid() || !limit || limit > max_page)
		return Result::invalid;
	using std::to_string;
	std::string query = detail::order_query() + " AND expires_at>UNIX_TIMESTAMP() AND order_id>" + to_string(after_id);
	if (scope == Scope::mine)
		query += " AND account_id=" + to_string(viewer.account_id) + " AND char_id=" + to_string(viewer.char_id);
	else if (scope == Scope::leading)
		query += " AND bid_account_id=" + to_string(viewer.account_id) + " AND bid_char_id=" + to_string(viewer.char_id);
	else if (scope != Scope::all)
		return Result::invalid;
	if (nameid)
		query += " AND nameid=" + to_string(nameid);
	return detail::rows(db, query + " ORDER BY order_id LIMIT " + to_string(limit), [&](detail::Row& row) {
		detail::Order o;
		if (!detail::read_order(row, o))
			return false;
		o.goods.amount = static_cast<int16>(o.remaining);
		out.push_back({o.ref, o.kind, detail::preview(o.goods), o.price, o.step, o.leader.valid() ? o.held : 0,
			o.expires_at, detail::same(viewer, o.owner), detail::same(viewer, o.leader),
			!detail::overlaps(viewer,o.owner) && !detail::overlaps(viewer,o.leader) &&
			o.split && detail::allowed(o.goods) && detail::plain_material(o.goods), o.gross});
		return true;
	});
}

[[nodiscard]] inline Result list_claims(Sql& db, Party viewer, std::vector<Claim>& out,
	uint64 after_id = 0, uint32 limit = max_page) {
	out.clear();
	if (!viewer.valid() || !limit || limit > max_page)
		return Result::invalid;
	return detail::rows(db, detail::claim_query(viewer) + " AND c.claim_id>" + std::to_string(after_id) +
		" ORDER BY c.claim_id LIMIT " + std::to_string(limit), [&](detail::Row& row) {
		Claim c{};
		if (!detail::read_claim(row, c))
			return false;
		c.goods = detail::preview(c.goods);
		out.push_back(c);
		return true;
	});
}

} // namespace cz_market

#endif /* CZ_MARKET_HPP */
