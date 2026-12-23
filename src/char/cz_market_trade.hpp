// Copyright (c) rAthena Dev Teams - Licensed under GNU GPL
#pragma once
#include <common/cz_checkpoint.hpp>
#include "cz_market.hpp"

namespace cz_market {
// The caller pins the connection, locks every party, then locks the actor's
// inventory version if needed. No delivery touches an offline player's wallet.
inline cz_save::Result stage_trade(Sql& db, const cz_save::Key& k, const cz_save::MarketPayout& p,
	const Participants& parties, const std::vector<item>& bag, int32 wallet, int32& snapshot,
	const char* character, const char* inventory, bool enabled) {
	using Save = cz_save::Result;
	using std::to_string;
	const Party actor{k.aid,k.cid};
	if (!enabled) return Save::unavailable;
	if (!actor.valid() || !k.epoch || !k.operation || k.expected >= UINT64_MAX-1 || !p.trade.kind ||
		!cz_save::valid_counter(p) || !character || !*character || !inventory || !*inventory ||
		bag.size() > MAX_INVENTORY) return Save::invalid;
	if (snapshot != wallet || wallet < 0) return Save::stale;
	const auto cost = cz_save::market_cost(p);
	if (cost > uint64(wallet)) return Save::full;
	const auto& t = p.trade;
	const Ref ref{p.order,p.version};
	const auto kind = static_cast<Kind>(t.kind);
	const bool supply = cz_save::sends_goods(p);
	const item* stack = nullptr;
	if (supply) {
		for (const auto& it : bag) {
			if (it.nameid != p.item_id) continue;
			if (stack || it.id <= 0 || it.amount != p.before || !detail::allowed(it) || !detail::plain_material(it))
				return Save::changed;
			stack = &it;
		}
		if (!stack) return Save::changed;
	}
	if (!t.hours) {
		// Lock hints are not authority. Recheck the full quote before any asset
		// callback. The same row stays locked through buy/fill/bid and persist.
		if (parties.ref.id != ref.id || parties.ref.version != ref.version || !parties.owner.valid() ||
			detail::overlaps(actor,parties.owner) || detail::overlaps(actor,parties.leader)) return Save::changed;
		detail::Order o;
		const auto got = detail::lock(db,ref,o);
		if (got == Result::database) return Save::retry;
		if (got != Result::ok || o.ref.id != ref.id || !detail::same(o.owner,parties.owner) ||
			!detail::same(o.leader,parties.leader) || o.expires_at != parties.expires_at || o.kind != kind ||
			o.price != t.listed || o.remaining != t.remaining || o.step != t.step || o.gross != t.gross ||
			(o.leader.valid() ? o.held : 0u) != t.high || o.goods.nameid != p.item_id ||
			!o.split || !detail::allowed(o.goods) || !detail::plain_material(o.goods)) return Save::changed;
	}
	bool debited = false;
	Hooks hooks{};
	// The map has checked the live Renewal DB for this exact material, twice.
	// Never certify a substitute or an item made plain only for display.
	hooks.policy = [&](const item& it) {
		return it.nameid == p.item_id && detail::allowed(it) && detail::plain_material(it)
			? Policy{IT_ETC,true,true} : Policy{};
	};
	if (stack) {
		hooks.take_item = [&](Sql& conn, Party owner, uint32 source, uint32 qty, item& original) {
			if (&conn != &db || debited || !detail::same(actor,owner) || source != uint32(stack->id) ||
				qty != p.balance || qty > p.before) return Result::denied;
			original = *stack;
			const auto name = std::string("`") + inventory + "`";
			const auto statement = qty == p.before ? "DELETE FROM " + name :
				"UPDATE " + name + " SET amount=" + to_string(p.before-qty);
			const auto result = detail::change(conn,statement + " WHERE char_id=" + to_string(k.cid) +
				" AND id=" + to_string(stack->id) + " AND nameid=" + to_string(p.item_id) +
				" AND amount=" + to_string(p.before) + " LIMIT 1");
			debited = result == Result::ok;
			return result;
		};
	} else {
		hooks.take_zeny = [&](Sql& conn, Party owner, uint32 amount) {
			if (&conn != &db || debited || !detail::same(actor,owner) || !amount || amount != cost) return Result::denied;
			const auto result = detail::change(conn,std::string("UPDATE `") + character + "` SET zeny=" +
				to_string(wallet-amount) + " WHERE account_id=" + to_string(k.aid) + " AND char_id=" + to_string(k.cid) +
				" AND delete_date=0 AND zeny=" + to_string(wallet));
			debited = result == Result::ok;
			return result;
		};
	}
	const Tx tx{db,actor,hooks,enabled};
	const uint32 source = stack ? static_cast<uint32>(stack->id) : 0;
	Result result;
	if (t.hours) {
		Ref created;
		result = publish(tx,{kind,p.item_id,source,p.balance,t.hours,t.price,t.step},created);
	} else if (kind == Kind::fixed) result = buy(tx,ref);
	else if (kind == Kind::request) result = fill(tx,ref,source,p.balance);
	else result = bid(tx,ref,t.price);
	if (result == Result::database) return Save::retry;
	if (result == Result::limit) return Save::market_limit;
	if (result != Result::ok || !debited) return Save::changed;
	snapshot = wallet - static_cast<int32>(cost);
	return Save::committed;
}
} // namespace cz_market
