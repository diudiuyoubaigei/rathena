// Copyright (c) rAthena Dev Teams - Licensed under GNU GPL
#pragma once

#include "cz_checkpoint.hpp"

// Private map <-> char messages. Another player's goods arrive without serial number and
// maker, and the map server never passes an order's owner or a claim id on to a client.
namespace cz_desk {
constexpr uint16 request = 0x30a5, result = 0x38a5;
constexpr uint8 protocol = 5, page_size = 8;
constexpr uint16 name_limit = 12000; // item ids one search can carry
enum class Mode : uint8 { all, mine, leading, claims, cancel, receipt };
enum class Side : uint8 { any, sale, wanted }; // wanted = buy requests
enum class Status : int8 { ok = 0, unavailable = -1, disabled = -2, stale = -3, bid = -4,
	uncertain = -5, released = -6, not_released = -7, busy = -8 };
#pragma pack(push, 1)
// Followed by "names" item ids; none = any item.
struct Request {
	cz_save::Key key;
	uint64 after; // rows before this page, but for claims the last id shown
	uint64 order, version;
	Mode mode;
	uint8 format;
	Side side;
	uint8 group; // shelf 1..4, 0 = all
	uint16 names;
};
struct Row {
	uint64 id, version, order, expires;
	uint32 quantity, price, high, step;
	uint32 gross; // executed request value; needed for cumulative fee rounding
	uint8 type, mine, leading; // type: kind for orders, reason for claims
	uint8 open; // somebody else's order this account may act on
	item goods; // identity only
};
struct Reply {
	Request query;
	Status status;
	uint8 count, more;
	// All open orders of the one item asked for: sales, their lowest price per hundred
	// pieces and the highest price somebody pays for a piece.
	uint32 sales, wanted;
	uint64 lowest;
	Row rows[page_size];
};
#pragma pack(pop)
static_assert(sizeof(Request) == 62 && sizeof(Row) == 56 + sizeof(item) && sizeof(Reply) < 2048);
static_assert(4 + sizeof(Request) + name_limit * sizeof(t_itemid) < UINT16_MAX);
inline bool release_mode(Mode m) { return m == Mode::cancel || m == Mode::receipt; }
inline bool valid(const Request& q) {
	if (q.format != protocol || !q.key.aid || !q.key.cid || !q.key.epoch || !q.key.operation ||
		q.key.expected == UINT64_MAX || q.mode > Mode::receipt || q.side > Side::wanted || q.group > 4 || q.names > name_limit) return false;
	const bool plain = q.side == Side::any && !q.group && !q.names;
	if (release_mode(q.mode)) return q.order && q.version && q.version != UINT64_MAX && !q.after && plain;
	return !q.order && !q.version && (q.mode == Mode::all || plain);
}
inline bool matches(const Reply& p, const Request& q) {
	if (!valid(q) || std::memcmp(&p.query,&q,sizeof(q)) || p.count > page_size || p.more > 1 ||
		(p.more && p.count != page_size)) return false;
	if (p.status != Status::ok) {
		if (p.count || p.more) return false;
		switch (p.status) {
			case Status::unavailable: case Status::disabled: case Status::stale: return true;
			case Status::bid: return q.mode == Mode::cancel;
			case Status::not_released: return q.mode == Mode::receipt;
			case Status::uncertain: case Status::released: return release_mode(q.mode);
			default: return false; // busy is local to the map server
		}
	}
	if (release_mode(q.mode)) return false;
	uint64 last = q.after;
	for (uint8 i = 0; i < p.count; ++i) {
		const auto& r = p.rows[i];
		if (!r.id || (q.mode == Mode::claims && r.id <= last) || !r.version || !r.order || !r.type || !r.quantity || r.goods.id || r.goods.amount) return false;
		last = r.id;
		if (q.mode == Mode::claims) {
			const bool goods = r.type == 1 || r.type == 4;
			if (r.type > 4 || r.gross || r.expires || r.price || r.high || r.step || r.mine || r.leading || r.open ||
				(goods ? !cz_save::free_item(r.goods) || r.quantity > MAX_AMOUNT : r.goods.nameid || r.quantity > MAX_ZENY)) return false;
			continue;
		}
		if (r.order != r.id || r.type > 3 || !cz_save::free_item(r.goods) || r.goods.unique_id ||
			r.quantity > MAX_AMOUNT || !r.price || r.price > MAX_ZENY || !r.expires || r.expires > INT64_MAX ||
			r.mine > 1 || r.leading > 1 || r.open > 1 || r.mine + r.leading + r.open > 1 || (q.mode == Mode::mine && !r.mine) ||
			(q.mode == Mode::leading && !r.leading) || (r.type == 2 ? uint64(r.price)*r.quantity + r.gross > MAX_ZENY ||
			 r.gross % r.price || uint64(r.gross)/r.price + r.quantity > MAX_AMOUNT : r.gross != 0)) return false;
		if (r.type == 3) {
			if (!r.step || r.step > MAX_ZENY || r.high > MAX_ZENY || (r.high && r.high < r.price) ||
				(r.leading && !r.high)) return false;
		} else if (r.step || r.high || r.leading) return false;
	}
	return true;
}
// The NPC selects a position, never a claim id. Stackable goods and gold can be taken in
// parts; the claim's version ties the rest to the very row that was shown.
inline bool claim_row(const Reply& page, const Request& sent, int64 row, int64 amount, cz_save::MarketPayout& out) {
	if (sent.mode != Mode::claims || page.status != Status::ok || !matches(page,sent) || row < 1 || row > page.count)
		return false;
	const auto& r = page.rows[row-1];
	if (r.version == UINT64_MAX || amount < 1 || amount > r.quantity) return false;
	out = {};
	out.claim_id = r.id;
	out.version = r.version;
	out.order = r.order;
	out.balance = static_cast<uint32>(amount);
	out.reason = r.type;
	out.protocol = cz_save::market_protocol;
	out.goods = r.goods;
	return true;
}
// A quote can only reference a page this character was just shown (row 0 = a new order).
inline bool trade_row(const Reply& page, const Request& sent, int64 kind, int64 row, const item& goods,
	int64 quantity, int64 price, int64 step, int64 hours, cz_save::MarketPayout& out) {
	if (sent.mode != Mode::all || page.status != Status::ok || !matches(page,sent) || row < 0 || row > page.count ||
		kind < 1 || kind > 3 || quantity < 1 || quantity > MAX_AMOUNT ||
		price < 1 || price > MAX_ZENY || step < 0 || step > MAX_ZENY) return false;
	cz_save::MarketPayout p{};
	p.protocol = cz_save::market_protocol;
	p.balance = static_cast<uint32>(quantity);
	auto& t = p.trade;
	t.kind = static_cast<uint8>(kind);
	t.price = static_cast<uint32>(price);
	if (!row) {
		if (hours != 24 && hours != 72) return false;
		p.goods = cz_save::identity(goods);
		t.hours = static_cast<uint8>(hours);
		t.step = static_cast<uint32>(step);
	} else {
		const auto& r = page.rows[row-1];
		if (hours || step || !r.open || r.type != kind) return false;
		p.goods = r.goods;
		p.order = r.id;
		p.version = r.version;
		t.listed = r.price;
		t.remaining = r.quantity;
		t.step = r.step;
		t.high = r.high;
		t.gross = r.gross;
	}
	if (!cz_save::valid_terms(p)) return false;
	out = p;
	return true;
}
} // namespace cz_desk
