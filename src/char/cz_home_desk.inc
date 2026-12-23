// Copyright (c) rAthena Dev Teams - Licensed under GNU GPL
// Included once by int_storage.cpp. Reads never charge; changes share the
// ordinary checkpoint's pinned transaction, durable receipt and session fence.
#include "cz_home_counter.hpp"

namespace cz_house {
static bool ready(Policy& policy) {
	const char* character = schema_config.char_db;
	const char* friends = schema_config.friend_db;
	for (const char* name : {character,friends})
		if (!*name || std::strspn(name,"abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789_") != std::strlen(name)) return false;
	// Never assume a previous offline schema was upgraded, or read obsolete
	// account-only grants as character invitations. Missing tables fail closed.
	uint32 count{};
	if (Sql_Query(sql_handle,"SELECT COUNT(*) FROM information_schema.TABLES WHERE TABLE_SCHEMA=DATABASE() "
		"AND ENGINE='InnoDB' AND TABLE_NAME IN ('cz_checkpoint_gate','cz_checkpoint_account','cz_checkpoint_receipt',"
		"'cz_home_policy','cz_home','cz_home_acl','cz_home_catalog','cz_home_layout','%s','%s')",character,friends) != SQL_SUCCESS ||
		!one() || !column(0,count) || count != 10) return false;
	if (Sql_QueryStr(sql_handle,"SELECT COUNT(*) FROM information_schema.COLUMNS WHERE TABLE_SCHEMA=DATABASE() "
		"AND TABLE_NAME='cz_home_acl' AND COLUMN_NAME IN ('owner_char_id','guest_char_id')") != SQL_SUCCESS ||
		!one() || !column(0,count) || count != 2) return false;
	if (Sql_Query(sql_handle,"SELECT p.starter,p.bed,p.bookshelf,p.fireplace,p.chest,p.achievement,p.boss "
		"FROM cz_home_policy p JOIN cz_checkpoint_gate g ON g.schema_rev=%u WHERE p.schema_rev=1 AND p.allow_home=1 "
		"AND g.allow_sessions=1 AND (FIND_IN_SET('STRICT_TRANS_TABLES',@@sql_mode) OR "
		"FIND_IN_SET('STRICT_ALL_TABLES',@@sql_mode)) LOCK IN SHARE MODE",unsigned(cz_save::schema)) != SQL_SUCCESS || !one()) return false;
	for (uint8 i=0; i<=designs; ++i) if (!column(i,policy.cost[i])) return false;
	return true; // A zero or excessive price disables only that article.
}

static Code conduct(int32 fd, const Request& q, Reply& out) {
	if (!valid(q)) return stale;
	cz_char::Transaction outer;
	cz_char::Fence fence;
	const auto& k = q.key;
	if (!outer.active || !cz_char::lock_account(k.aid,fence)) return unknown;
	if (!cz_char::belongs(fd,k,fence) || k.operation <= fence.last) return stale;
	Policy policy;
	if (!ready(policy)) return closed;
	if (Sql_Query(sql_handle,"SELECT 1 FROM `%s` WHERE account_id=%u AND char_id=%u AND delete_date=0 "
		"LIMIT 1 LOCK IN SHARE MODE",schema_config.char_db,k.aid,k.cid) != SQL_SUCCESS || !one()) return denied;
	const Actor actor{k.aid,k.cid};
	const auto h = hooks(actor,{q.peer,q.character},policy);
	const Tx tx{outer,actor,h,true};
	const H answer = view(tx,q,out);
	if (answer != H::ok) return status(answer);
	out.query = q;
	out.code = ok;
	return matches(out,q) && outer.commit() ? ok : unknown;
}
static bool receive(int32 fd) {
	if (RFIFOREST(fd) < 4+sizeof(Request) || RFIFOW(fd,0) != request || RFIFOW(fd,2) != 4+sizeof(Request)) return false;
	Request q{};
	std::memcpy(&q,RFIFOP(fd,4),sizeof(q));
	Reply out{};
	Code code;
	try { code = conduct(fd,q,out); }
	catch (...) { code = unknown; }
	if (code != ok) out = {}; // No partial ACL data, grid or price on refusal.
	out.query = q;
	out.code = code;
	cz_char::reply(fd,result,out);
	return true;
}
} // namespace cz_house

cz_save::Result cz_char::home_change(Transaction& tx, Image& image, int32 wallet, const Fence& fence) {
	const auto& k = image.manifest.key;
	const auto& pt = image.status.last_point;
	if (!tx.active || !fence.last || k.operation != fence.last+1 || image.status.zeny != wallet ||
		image.status.last_point_instanceid || std::strncmp(pt.map,"prontera",sizeof(pt.map)) ||
		pt.x < 174 || pt.x > 182 || pt.y < 185 || pt.y > 193) return Result::changed;
	cz_house::Policy policy;
	if (!cz_house::ready(policy)) return Result::unavailable;
	// Prove the exact immediately preceding ordinary save, including wallet,
	// bank, character and square. Never trust a writable location in a new intent.
	if (Sql_Query(sql_handle,"SELECT 1 FROM `%s` c JOIN cz_checkpoint_receipt r ON "
		"r.account_id=c.account_id AND r.char_id=c.char_id WHERE c.account_id=%u AND c.char_id=%u "
		"AND c.delete_date=0 AND c.hp>0 AND BINARY c.last_map='prontera' AND c.last_instanceid=0 "
		"AND c.last_x=%d AND c.last_y=%d AND r.epoch=%" PRIu64 " AND r.operation_id=%" PRIu64
		" AND r.revision=%" PRIu64 " AND r.flags=0 AND r.bank_delta=0 AND r.touched=0 "
		"AND r.wallet=c.zeny AND r.bank_balance=%d FOR UPDATE",schema_config.char_db,k.aid,k.cid,
		int(pt.x),int(pt.y),k.epoch,fence.last,k.expected,image.manifest.bank_before) != SQL_SUCCESS) return Result::retry;
	if (!one()) return Result::changed;
	using H = cz_house::H;
	switch (cz_house::change(tx,k,image.home,policy,wallet,image.status.zeny)) {
		case H::ok: return Result::committed;
		case H::database: return Result::retry;
		case H::disabled: case H::unavailable: return Result::unavailable;
		case H::denied: return Result::denied;
		case H::missing: return Result::home_missing;
		case H::already_owned: return Result::home_owned;
		case H::expired: return Result::home_expired;
		case H::blocked: case H::limit: return Result::home_blocked;
		case H::insufficient: return Result::full;
		default: return Result::changed;
	}
}
