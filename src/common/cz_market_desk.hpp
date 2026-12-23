// Copyright (c) rAthena Dev Teams - Licensed under GNU GPL
#pragma once

#include "cz_checkpoint.hpp"

// Private map <-> char messages. Never send an inventory blob, player identity,
// creator, UID, free-form search string or a browser-selected order reference.
namespace cz_desk {
constexpr uint16 request = 0x30a5, result = 0x38a5;
constexpr uint8 protocol = 3, page_size = 5;
enum class Mode : uint8 { all, mine, leading, claims, cancel, receipt };
enum class Status : int8 { ok = 0, unavailable = -1, disabled = -2, stale = -3, bid = -4,
	uncertain = -5, released = -6, not_released = -7, busy = -8 };
#pragma pack(push, 1)
struct Request {
	cz_save::Key key;
	uint64 after, order, version;
	uint32 filter;
	Mode mode;
	uint8 format;
};
struct Row {
	uint64 id, version, order, expires;
	uint32 item_id, quantity, price, high, step;
	uint8 type, mine, leading, plain; // kind for orders, reason for claims
	uint32 gross; // executed request value; needed for cumulative fee rounding
};
struct Reply {
	Request query;
	Status status;
	uint8 count, more;
	Row rows[page_size];
};
#pragma pack(pop)
static_assert(sizeof(Request) == 62 && sizeof(Row) == 60 && sizeof(Reply) == 365);
inline bool release_mode(Mode m) { return m == Mode::cancel || m == Mode::receipt; }
inline bool valid(const Request& q) {
	if (q.format != protocol || !q.key.aid || !q.key.cid || !q.key.epoch || !q.key.operation ||
		q.key.expected == UINT64_MAX || q.mode > Mode::receipt) return false;
	if (release_mode(q.mode)) return q.order && q.version && q.version != UINT64_MAX && !q.after && !q.filter;
	return !q.order && !q.version && (q.mode != Mode::claims || !q.filter) && q.filter <= INT32_MAX;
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
		if (r.id <= last || !r.version || !r.order || !r.type || !r.quantity || r.item_id > INT32_MAX) return false;
		last = r.id;
		if (q.mode == Mode::claims) {
			const bool goods = r.type == 1 || r.type == 4;
			if (r.gross || r.plain > 1 || (r.plain && (!goods || !cz_market::material(r.item_id))) || r.type > 4 || r.expires || r.price || r.high || r.step || r.mine || r.leading ||
				(goods ? !r.item_id || r.quantity > MAX_AMOUNT : r.item_id || r.quantity > MAX_ZENY)) return false;
			continue;
		}
		if (r.plain > 1 || (r.plain && (q.mode != Mode::all || r.mine || r.leading || !cz_market::material(r.item_id))) ||
			r.order != r.id || r.type > 3 || !r.item_id || (q.filter && r.item_id != q.filter) ||
			r.quantity > MAX_AMOUNT || !r.price || r.price > MAX_ZENY || !r.expires || r.expires > INT64_MAX ||
			r.mine > 1 || r.leading > 1 || (r.mine && r.leading) || (q.mode == Mode::mine && !r.mine) ||
			(q.mode == Mode::leading && !r.leading) || (r.type == 2 ? uint64(r.price)*r.quantity + r.gross > MAX_ZENY ||
			 r.gross % r.price || uint64(r.gross)/r.price + r.quantity > MAX_AMOUNT : r.gross != 0)) return false;
		if (r.type == 3) {
			if (!r.step || r.step > MAX_ZENY || r.high > MAX_ZENY || (r.high && r.high < r.price) ||
				(r.leading && !r.high)) return false;
		} else if (r.step || r.high || r.leading) return false;
	}
	return true;
}
// The NPC selects a position, never a claim ID or an amount to credit. Rebuild
// the intent from the original authenticated page, including its full balance.
inline bool payout_row(const Reply& page, const Request& sent, int64 row, int64 shown, int64 reason,
	cz_save::MarketPayout& out) {
	if (sent.mode != Mode::claims || page.status != Status::ok || !matches(page,sent) || row < 1 || row > page.count)
		return false;
	const auto& r = page.rows[row-1];
	const cz_save::MarketPayout p{r.id,r.version,r.order,r.quantity,r.type,cz_save::market_protocol};
	if (r.item_id || shown != r.quantity || reason != r.type || !cz_save::valid_payout(p)) return false;
	out = p;
	return true;
}
// Only the original unredacted claim can mark a row eligible. The map server
// fills the inventory version and policy after a fresh item DB capacity check.
inline bool material_row(const Reply& page, const Request& sent, int64 row, int64 shown, int64 reason,
	int64 item_id, cz_save::MarketPayout& out) {
	if (sent.mode != Mode::claims || page.status != Status::ok || !matches(page,sent) || row < 1 || row > page.count)
		return false;
	const auto& r = page.rows[row-1];
	if (!r.plain || r.version == UINT64_MAX || item_id != r.item_id || shown != r.quantity || reason != r.type) return false;
	out = {r.id,r.version,r.order,r.quantity,r.type,cz_save::market_protocol,r.item_id};
	return true;
}
// A quote can only reference an authenticated public page. For a new offer
// the server must have returned a page filtered to exactly the requested item.
inline bool trade_row(const Reply& page, const Request& sent, int64 kind, int64 row, int64 id,
	int64 quantity, int64 price, int64 step, int64 hours, cz_save::MarketPayout& out) {
	if (sent.mode != Mode::all || page.status != Status::ok || !matches(page,sent) || row < 0 || row > page.count ||
		kind < 1 || kind > 3 || id < 1 || id > INT32_MAX || quantity < 1 || quantity > MAX_AMOUNT ||
		price < 1 || price > MAX_ZENY || step < 0 || step > MAX_ZENY) return false;
	cz_save::MarketPayout p{};
	p.protocol = cz_save::market_protocol;
	p.item_id = static_cast<uint32>(id);
	p.balance = static_cast<uint32>(quantity);
	auto& t = p.trade;
	t.kind = static_cast<uint8>(kind);
	t.price = static_cast<uint32>(price);
	if (!row) {
		if (sent.filter != id || sent.after || (hours != 24 && hours != 72)) return false;
		t.hours = static_cast<uint8>(hours);
		t.step = static_cast<uint32>(step);
	} else {
		const auto& r = page.rows[row-1];
		if (hours || step || !r.plain || r.mine || r.leading || r.type != kind || r.item_id != id) return false;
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
