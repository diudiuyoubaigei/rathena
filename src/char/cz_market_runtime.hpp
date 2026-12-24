// Copyright (c) rAthena Dev Teams - Licensed under GNU GPL
#pragma once

#include <utility>
#include <vector>

#include "cz_checkpoint.hpp"
#include "cz_market.hpp"

namespace cz_market_runtime {

using cz_market::Party;
using cz_market::Result;

enum class Tables { invalid, absent, installed };

// DDL is offline. Count all matching objects, including views and wrong engines;
// filtering those out in WHERE could mistake a broken installation for absence.
inline Tables tables() {
	char table[2 * sizeof(schema_config.char_db) + 1];
	uint32 total{}, transactional{}, market{};
	if (!*schema_config.char_db || Sql_EscapeString(sql_handle, table, schema_config.char_db) >= sizeof(table) ||
		Sql_Query(sql_handle, "SELECT COUNT(*),SUM(TABLE_TYPE='BASE TABLE' AND ENGINE='InnoDB'),"
			"SUM(TABLE_NAME IN ('cz_market_orders','cz_market_claims')) FROM information_schema.TABLES "
			"WHERE TABLE_SCHEMA=DATABASE() AND TABLE_NAME IN ('%s','cz_checkpoint_account','cz_checkpoint_gate',"
			"'cz_market_orders','cz_market_claims')", table) != SQL_SUCCESS || !cz_char::one() ||
		!cz_char::column(0,total) || !cz_char::column(1,transactional) || !cz_char::column(2,market) ||
		total != transactional || total != 3 + market)
		return Tables::invalid;
	if (!market) return Tables::absent;
	// Resolve the complete column sets without fetching any orders or claims.
	if (market != 2 || Sql_Query(sql_handle, "SELECT %s,%s,created_at,kind,category,state,price,bid_step,held_zeny,"
		"gross_zeny,fee_zeny,remaining FROM cz_market_orders LIMIT 0", cz_market::detail::party_columns,
		cz_market::detail::item_columns) != SQL_SUCCESS || Sql_QueryStr(sql_handle,
		"SELECT claim_id,version,order_id,source_version,account_id,char_id,reason,amount,balance,created_at "
		"FROM cz_market_claims LIMIT 0") != SQL_SUCCESS) return Tables::invalid;
	// A claim is the durable receipt for one (order, pre-transition version, reason).
	if (Sql_QueryStr(sql_handle, "SELECT CONCAT(TABLE_NAME,':',INDEX_NAME,':',GROUP_CONCAT(COLUMN_NAME ORDER BY SEQ_IN_INDEX)) AS key_spec "
		"FROM information_schema.STATISTICS WHERE TABLE_SCHEMA=DATABASE() AND TABLE_NAME IN ('cz_market_orders','cz_market_claims') "
		"AND NON_UNIQUE=0 GROUP BY TABLE_NAME,INDEX_NAME HAVING key_spec IN ('cz_market_orders:PRIMARY:order_id',"
		"'cz_market_claims:PRIMARY:claim_id','cz_market_claims:delivery:order_id,source_version,reason')") != SQL_SUCCESS ||
		Sql_NumRows(sql_handle) != 3) return Tables::invalid;
	return Tables::installed;
}

// INFORMATION_SCHEMA is privilege-filtered. Zero visible market tables alone
// cannot prove absence for a connection with only individual table grants.
inline bool can_see_schema() {
	return Sql_QueryStr(sql_handle, "SELECT 1 FROM ("
		"SELECT GRANTEE FROM information_schema.SCHEMA_PRIVILEGES WHERE TABLE_SCHEMA=DATABASE() AND PRIVILEGE_TYPE='SELECT' "
		"UNION ALL SELECT GRANTEE FROM information_schema.USER_PRIVILEGES WHERE PRIVILEGE_TYPE='SELECT') AS acl "
		"WHERE BINARY GRANTEE=CONCAT(CHAR(39),REPLACE(CURRENT_USER(),'@',CONCAT(CHAR(39),'@',CHAR(39))),CHAR(39)) LIMIT 1")
		== SQL_SUCCESS && cz_char::one();
}

inline bool lock_account(uint32 aid, bool deleting) {
	cz_char::Fence f;
	return cz_char::lock_account(aid, f) && !f.held && (!deleting || !f.cid);
}

inline bool lock_character(Party p, bool deleting) {
	return Sql_Query(sql_handle, "SELECT 1 FROM `%s` WHERE account_id=%u AND char_id=%u AND %s FOR UPDATE",
		schema_config.char_db, p.account_id, p.char_id, deleting ? "online=0" : "delete_date=0") == SQL_SUCCESS && cz_char::one();
}

// Both callers keep this transaction through their guarded UPDATE/DELETE. A
// never-played account can lack a fence; materialise it exactly as open() does.
inline bool lock_delete(const cz_char::Transaction& tx, const char_session_data& sd, uint32 cid) noexcept {
	if (!tx.active || !sd.auth || !sd.account_id || !cid || cid > INT32_MAX) return false;
	try {
		const Tables state = tables();
		uint8 enabled{};
		if (state == Tables::invalid || Sql_Query(sql_handle,
			"SELECT allow_market FROM cz_checkpoint_gate WHERE schema_rev=%u LOCK IN SHARE MODE", unsigned(cz_save::schema)) != SQL_SUCCESS ||
			!cz_char::one() || !cz_char::column(0,enabled) || enabled > 1 ||
			(state == Tables::absent && (enabled || !can_see_schema()))) return false;
		if (Sql_Query(sql_handle, "INSERT INTO cz_checkpoint_account(account_id) VALUES(%u) "
			"ON DUPLICATE KEY UPDATE account_id=account_id", sd.account_id) != SQL_SUCCESS ||
			!lock_account(sd.account_id, true) || !lock_character({sd.account_id, cid}, true)) return false;
		return state == Tables::absent || cz_market::check_delete(*sql_handle, cid) == Result::ok;
	} catch (...) {
		return false;
	}
}

inline bool settle(cz_market::Ref ref) {
	cz_char::Transaction tx;
	cz_market::Participants p;
	if (!tx.active || cz_market::participants(*sql_handle, ref, p) != Result::ok) return false;
	Party a = p.owner, b = p.leader;
	if (b.valid() && b.account_id < a.account_id) std::swap(a,b);
	if (!lock_account(a.account_id, false) || (b.valid() && !lock_account(b.account_id, false))) return false;
	if (b.valid() && b.char_id < a.char_id) std::swap(a,b);
	if (!lock_character(a, false) || (b.valid() && !lock_character(b, false))) return false;

	// Recheck even the identities under the order lock, not just the scan hint.
	// Only escrow and claims change. No map-owned wallet/container revision moves.
	cz_market::detail::Order locked;
	if (cz_market::detail::lock(*sql_handle, ref, locked, true) != Result::ok ||
		!cz_market::detail::same(locked.owner, p.owner) || !cz_market::detail::same(locked.leader, p.leader)) return false;
	return cz_market::settle_due(*sql_handle, ref) == Result::ok && tx.commit();
}

// One bounded page per char event-loop tick, even when new trades are disabled.
// Advance past failed rows, then revisit open orders on wrap (or after a restart).
inline void sweep() noexcept {
	static uint64 after_time = 0, after_id = 0;
	constexpr uint32 batch = 8;
	try {
		std::vector<cz_market::Participants> page;
		const Tables state = tables();
		Sql_FreeResult(sql_handle);
		if (state != Tables::installed || cz_market::scan_due(*sql_handle, page, batch, after_time, after_id) != Result::ok) return;
		for (const auto& hint : page) {
			after_time = hint.expires_at;
			after_id = hint.ref.id;
			settle(hint.ref);
		}
		if (page.size() < batch) after_time = after_id = 0;
	} catch (...) {
		// The pinned transaction has rolled back. Never replay a write in place.
	}
}

} // namespace cz_market_runtime
