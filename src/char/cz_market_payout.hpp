// Copyright (c) rAthena Dev Teams - Licensed under GNU GPL
#pragma once

#include <common/cz_checkpoint.hpp>
#include "cz_market.hpp"

namespace cz_market {
// Caller has already pinned this connection and locked the session and character.
// A staged credit is not an acknowledgement: the caller must roll back every
// non-success, including a zero-row claim update AFTER a staged wallet update.
inline cz_save::Result stage_payout(Sql& db, const cz_save::Key& key, const cz_save::MarketPayout& p,
	int32 locked, int32& snapshot, const char* char_table) {
	using Save = cz_save::Result;
	const Party who{key.aid,key.cid};
	if (!who.valid() || !key.epoch || !key.operation || key.expected >= UINT64_MAX-1 ||
		!cz_save::valid_payout(p) || p.item_id || !char_table || !*char_table) return Save::invalid;
	if (locked < 0 || snapshot != locked) return Save::stale;
	const int64 after = int64(locked) + p.balance;
	if (after > MAX_ZENY) return Save::full;
	Hooks only_cash{};
	only_cash.give_zeny = [&](Sql& conn, Party owner, uint32 amount) {
		if (&conn != &db || !detail::same(who,owner) || amount != p.balance) return Result::denied;
		using std::to_string;
		return detail::change(conn,std::string("UPDATE `") + char_table + "` SET zeny=" + to_string(after) +
			" WHERE account_id=" + to_string(who.account_id) + " AND char_id=" + to_string(who.char_id) +
			" AND delete_date=0 AND zeny=" + to_string(locked));
	};
	const WholeClaim whole{p.order,static_cast<Reason>(p.reason)};
	const auto result = claim({db,who,only_cash,false},{p.claim_id,p.version},p.balance,&whole);
	if (result == Result::database) return Save::retry;
	if (result != Result::ok) return Save::changed;
	snapshot = static_cast<int32>(after);
	return Save::committed;
}
// Rows are the complete inventory, read under the version lock by the caller.
// The hooks can change only a canonical unprotected stack, never a row chosen
// by the browser. A failed claim CAS rolls back this write and the version bump.
inline cz_save::Result stage_material(Sql& db, const cz_save::Key& k, const cz_save::MarketPayout& p,
	const std::vector<item>& bag, const char* inventory_table) {
	using Save = cz_save::Result;
	const Party who{k.aid,k.cid};
	if (!who.valid() || !k.epoch || !k.operation || k.expected >= UINT64_MAX-1 || !p.item_id ||
		!cz_save::valid_payout(p) || !inventory_table || !*inventory_table || bag.size() > MAX_INVENTORY) return Save::invalid;
	const item* target = nullptr;
	for (const auto& it : bag) {
		if (it.nameid != p.item_id) continue;
		if (target || it.id <= 0 || !detail::allowed(it) || !detail::plain_material(it) || it.amount != p.before)
			return Save::changed;
		target = &it;
	}
	if (p.before && !target) return Save::changed;
	if (!target && bag.size() == MAX_INVENTORY) return Save::full;
	Hooks goods{};
	goods.give_item = [&](Sql& conn, Party owner, const item& incoming) {
		if (&conn != &db || !detail::same(owner,who) || incoming.nameid != p.item_id || !detail::allowed(incoming) ||
			!detail::plain_material(incoming) || incoming.amount != static_cast<int32>(p.balance)) return Result::denied;
		using std::to_string;
		if (target) return detail::change(db,std::string("UPDATE `") + inventory_table + "` SET amount=" +
			to_string(p.before+p.balance) + " WHERE char_id=" + to_string(k.cid) + " AND id=" + to_string(target->id) +
			" AND nameid=" + to_string(p.item_id) + " AND amount=" + to_string(p.before) + " LIMIT 1");
		const auto added = detail::change(db,std::string("INSERT INTO `") + inventory_table +
			"` (char_id,nameid,amount,identify) VALUES (" + to_string(k.cid) + "," + to_string(p.item_id) + "," +
			to_string(p.balance) + ",1)");
		if (added != Result::ok) return added;
		const auto id = Sql_LastInsertId(&db);
		return id && id <= INT32_MAX ? Result::ok : Result::database;
	};
	const WholeClaim whole{p.order,static_cast<Reason>(p.reason),p.item_id};
	const auto result = claim({db,who,goods,false},{p.claim_id,p.version},p.balance,&whole);
	return result == Result::ok ? Save::committed : result == Result::database ? Save::retry : Save::changed;
}
} // namespace cz_market
