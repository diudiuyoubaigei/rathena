// Copyright (c) rAthena Dev Teams - Licensed under GNU GPL
#pragma once

#include <common/cz_market_desk.hpp>
#include "cz_market.hpp"

namespace cz_desk {
using cz_market::Party;
using cz_market::Result;

// Called only inside the caller's pinned transaction, after authenticating the
// actor from the live fence. The extra row is only a next-page sentinel.
inline Status browse(Sql& db, Party viewer, const Request& q, const std::vector<t_itemid>& names, Reply& out) {
	static_assert(page_size + 1 <= cz_market::max_page);
	if (!valid(q) || release_mode(q.mode) || viewer.account_id != q.key.aid || viewer.char_id != q.key.cid ||
		names.size() != q.names) return Status::stale;
	Reply page{};
	page.query = q;
	if (q.mode == Mode::claims) {
		std::vector<cz_market::Claim> claims;
		if (cz_market::list_claims(db,viewer,claims,q.after,page_size+1) != Result::ok) return Status::unavailable;
		for (const auto& c : claims) {
			if (page.count == page_size) { page.more = 1; break; }
			page.rows[page.count++] = {c.ref.id,c.ref.version,c.order_id,0,c.balance,0,0,0,0,
				static_cast<uint8>(c.reason),0,0,0,cz_save::identity(c.goods)};
		}
	} else {
		const auto scope = q.mode == Mode::all ? cz_market::Scope::all :
			q.mode == Mode::mine ? cz_market::Scope::mine : cz_market::Scope::leading;
		constexpr uint8 sale = 1 << uint8(cz_market::Kind::fixed) | 1 << uint8(cz_market::Kind::auction);
		const cz_market::Filter filter{static_cast<uint8>(q.side == Side::sale ? sale :
			q.side == Side::wanted ? 1 << uint8(cz_market::Kind::request) : 0),q.group,names};
		std::vector<cz_market::Listing> orders;
		if (cz_market::list_orders(db,viewer,orders,q.after,page_size+1,scope,filter) != Result::ok ||
			(q.names == 1 && cz_market::prices(db,names[0],page.sales,page.lowest,page.wanted) != Result::ok))
			return Status::unavailable;
		for (const auto& o : orders) {
			if (page.count == page_size) { page.more = 1; break; }
			page.rows[page.count++] = {o.ref.id,o.ref.version,o.ref.id,o.expires_at,
				static_cast<uint32>(o.goods.amount),o.price,o.high_bid,o.bid_step,o.gross,static_cast<uint8>(o.kind),o.mine,
				o.leading,o.open,cz_save::identity(o.goods)};
		}
	}
	if (!matches(page,q)) return Status::unavailable;
	out = page;
	return Status::ok;
}

// No inventory/wallet hooks. Only the *owner's* unbid, unexpired, exact
// version can move from escrow to its claim. No follow-up retry of a write.
inline Status release_order(Sql& db, Party viewer, const Request& q) {
	if (!valid(q) || q.mode != Mode::cancel || viewer.account_id != q.key.aid || viewer.char_id != q.key.cid)
		return Status::stale;
	const cz_market::Hooks none{};
	const cz_market::Tx tx{db,viewer,none,false};
	switch (cz_market::cancel(tx,{q.order,q.version})) {
		case Result::ok: return Status::released;
		case Result::has_bid: return Status::bid;
		case Result::database: return Status::uncertain;
		default: return Status::stale;
	}
}

// A cancellation is identified by the immutable (order, prior version,
// reason) delivery key, including a claim already spent. Expiry has a different
// terminal state. Check order + recipient, not the disappearance of a listing.
inline Status receipt(Sql& db, Party viewer, const Request& q) {
	if (!valid(q) || q.mode != Mode::receipt || viewer.account_id != q.key.aid || viewer.char_id != q.key.cid)
		return Status::stale;
	using std::to_string;
	const auto sql = std::string("SELECT o.state,o.version,EXISTS(SELECT 1 FROM cz_market_claims c WHERE "
		"c.order_id=o.order_id AND c.source_version=") + to_string(q.version) +
		" AND c.account_id=o.account_id AND c.char_id=o.char_id AND c.reason=IF(o.kind=2,3,4)) "
		"FROM cz_market_orders o WHERE o.order_id=" + to_string(q.order) + " AND o.account_id=" +
		to_string(viewer.account_id) + " AND o.char_id=" + to_string(viewer.char_id) + " FOR UPDATE";
	Status status = Status::uncertain;
	auto result = cz_market::detail::rows(db,sql,[&](cz_market::detail::Row& row) {
		const auto state = row.get<uint8>();
		const auto version = row.get<uint64>();
		const auto delivered = row.get<uint8>();
		if (!row.ok || !version || version < q.version || state > 3 || delivered > 1) return false;
		using State = cz_market::detail::State;
		const auto current = static_cast<State>(state);
		// A terminal transition advances the order exactly once. Only cancellation
		// and expiry can create this owner's return for the queried source version.
		if (current != State::open && version == q.version) return false;
		if (delivered && (version != q.version + 1 || (current != State::cancelled && current != State::expired)))
			return false;
		if (current == State::cancelled && version == q.version + 1)
			status = delivered ? Status::released : Status::uncertain;
		else status = Status::not_released;
		return true;
	});
	return result == Result::ok ? status : Status::uncertain;
}
} // namespace cz_desk
