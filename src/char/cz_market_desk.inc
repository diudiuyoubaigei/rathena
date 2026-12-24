// Copyright (c) rAthena Dev Teams - Licensed under GNU GPL
// Included once in int_storage.cpp. Browsing and cancellation never write online
// balances. Only the separate frozen checkpoint can debit or credit assets.
#include "cz_market_desk.hpp"
#include "cz_market_runtime.hpp"
#include "cz_market_payout.hpp"
#include "cz_market_trade.hpp"

bool cz_char::market_accounts(const Image& image, MarketLocks& locks, Fence& actor) {
	const auto& k = image.manifest.key;
	const auto& p = image.payout;
	const cz_market::Party who{k.aid,k.cid};
	auto& members = locks.members;
	members.push_back(who);
	if (!p.trade.hours) {
		auto& hint = locks.parties;
		const auto found = cz_market::participants(*sql_handle,{p.order,p.version},hint);
		if (found == cz_market::Result::database) locks.status = Result::retry;
		else if (found != cz_market::Result::ok || hint.ref.id != p.order ||
			cz_market::detail::overlaps(who,hint.owner) || cz_market::detail::overlaps(who,hint.leader))
			locks.status = Result::changed;
		else {
			members.push_back(hint.owner);
			if (hint.leader.valid()) members.push_back(hint.leader);
		}
	}
	std::sort(members.begin(),members.end(),[](auto a, auto b) { return a.account_id < b.account_id; });
	for (const auto& member : members) {
		if (member.account_id == k.aid) {
			if (!lock_account(k.aid,actor)) return false;
		} else if (!cz_market_runtime::lock_account(member.account_id,false)) locks.status = Result::unavailable;
	}
	return true;
}

cz_save::Result cz_char::market_characters(MarketLocks& locks) {
	if (locks.status != Result::committed) return locks.status;
	auto& members = locks.members;
	std::sort(members.begin(),members.end(),[](auto a, auto b) { return a.char_id < b.char_id; });
	for (const auto& member : members)
		if (!cz_market_runtime::lock_character(member,false)) return Result::unavailable;
	return Result::committed;
}

cz_save::Result cz_char::market_payout(const Transaction& tx, Image& image, int32 wallet, const cz_market::Participants& parties) {
	const auto& k = image.manifest.key;
	uint8 gate{};
	// Existing escrow is releasable even if the operator has stopped new trades.
	if (!tx.active || Sql_Query(sql_handle,"SELECT allow_market FROM cz_checkpoint_gate WHERE schema_rev=%u "
		"AND allow_sessions=1 LOCK IN SHARE MODE",unsigned(cz_save::schema)) != SQL_SUCCESS ||
		!one() || !column(0,gate) || gate > 1 || cz_market_runtime::tables() != cz_market_runtime::Tables::installed)
		return Result::unavailable;
	const auto& p = image.payout;
	if (p.trade.kind && !gate) return Result::denied;
	if (!p.trade.kind && !cz_market_runtime::lock_character({k.aid,k.cid},false)) return Result::unavailable;
	if (image.status.zeny != wallet) return Result::stale;
	const Container inv{TABLE_INVENTORY,0,p.pack_version};
	transfer_detail::Rows bag;
	if (changes_pack(p)) {
		uint64 version{};
		if (!lock_container(k,inv,version)) return Result::retry;
		if (version != inv.version) return Result::stale;
		if (!transfer_detail::pack_rows(k,bag)) return Result::retry;
	}
	Result result;
	if (p.trade.kind)
		result = cz_market::stage_trade(*sql_handle,k,p,parties,bag,wallet,image.status.zeny,
			schema_config.char_db,schema_config.inventory_db,gate == 1);
	else if (p.goods.nameid) result = cz_market::stage_goods(*sql_handle,k,p,bag,schema_config.inventory_db);
	else result = cz_market::stage_payout(*sql_handle,k,p,wallet,image.status.zeny,schema_config.char_db);
	if (result != Result::committed) return result;
	return !changes_pack(p) || bump(k,inv) ? Result::committed : Result::retry;
}

namespace cz_desk {
static Status conduct(int32 fd, const Request& q, const std::vector<t_itemid>& names, Reply& out) {
	if (!valid(q)) return Status::stale;
	cz_char::Transaction tx;
	cz_char::Fence fence;
	uint8 gate{};
	if (!tx.active || Sql_Query(sql_handle,"SELECT allow_market FROM cz_checkpoint_gate WHERE schema_rev=%u "
		"AND allow_sessions=1 LOCK IN SHARE MODE",unsigned(cz_save::schema)) != SQL_SUCCESS ||
		!cz_char::one() || !cz_char::column(0,gate) || gate > 1) return Status::unavailable;
	// Disabling new trades hides public offers. The owner can still inspect and
	// release outstanding escrow and reconcile a previous cancellation.
	if (!gate && q.mode == Mode::all) return Status::disabled;
	const auto schema = cz_market_runtime::tables();
	if (schema == cz_market_runtime::Tables::absent) return Status::disabled;
	if (schema != cz_market_runtime::Tables::installed) return Status::unavailable;
	const Party viewer{q.key.aid,q.key.cid};
	if (!cz_char::lock_account(viewer.account_id,fence) || !cz_char::belongs(fd,q.key,fence) ||
		!cz_market_runtime::lock_character(viewer,false)) return Status::stale;
	Status status;
	if (q.mode == Mode::cancel) status = release_order(*sql_handle,viewer,q);
	else if (q.mode == Mode::receipt) status = receipt(*sql_handle,viewer,q);
	else status = browse(*sql_handle,viewer,q,names,out);
	if (status != Status::ok && status != Status::released && status != Status::not_released) return status;
	if (!tx.commit()) return release_mode(q.mode) ? Status::uncertain : Status::unavailable;
	return status;
}

static bool receive(int32 fd) {
	if (RFIFOREST(fd) < 4+sizeof(Request) || RFIFOW(fd,0) != request) return false;
	Request q{};
	std::memcpy(&q,RFIFOP(fd,4),sizeof(q));
	const size_t len = 4+sizeof(q)+q.names*sizeof(t_itemid);
	if (RFIFOW(fd,2) != len || RFIFOREST(fd) < len) return false;
	std::vector<t_itemid> names(q.names);
	if (q.names) std::memcpy(names.data(),RFIFOP(fd,4+sizeof(q)),names.size()*sizeof(t_itemid));
	Reply out{};
	Status status;
	try { status = conduct(fd,q,names,out); }
	catch (...) { status = release_mode(q.mode) ? Status::uncertain : Status::unavailable; }
	if (status != Status::ok) out = {};
	out.query = q;
	out.status = status;
	cz_char::reply(fd,result,out);
	return true;
}
} // namespace cz_desk
