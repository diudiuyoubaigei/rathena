// Copyright (c) rAthena Dev Teams - Licensed under GNU GPL
#pragma once

#include <charconv>
#include <limits>
#include <memory>
#include <set>
#include <string>
#include <unordered_set>
#include <common/cz_checkpoint.hpp>
#include <common/cz_home_desk.hpp>
#include <common/sql.hpp>
#include <common/strlib.hpp>
#include <common/socket.hpp>
#include <common/timer.hpp>
#include "char.hpp"
#include "inter.hpp"
#include "cz_directory.hpp"
#include "cz_market.hpp"

namespace cz_char {
using namespace cz_save;

// Only the outer coordinator owns the connection. Never begin a second transaction in a business hook.
struct Transaction {
	bool active = Sql_BeginPinned(sql_handle);
	Transaction() = default;
	Transaction(const Transaction&) = delete;
	Transaction& operator=(const Transaction&) = delete;
	~Transaction() { if (active) Sql_EndPinned(sql_handle, false); }
	bool commit() {
		if (!active) return false;
		active = false;
		return Sql_EndPinned(sql_handle, true);
	}
};

template<class T> inline bool column(size_t index, T& out) {
	char* value = nullptr;
	size_t length = 0;
	if (Sql_GetData(sql_handle, index, &value, &length) != SQL_SUCCESS || !value || !length) return false;
	auto parsed = std::from_chars(value, value + length, out);
	return parsed.ec == std::errc{} && parsed.ptr == value + length;
}
inline bool one() { return Sql_NumRows(sql_handle) == 1 && Sql_NextRow(sql_handle) == SQL_SUCCESS; }
inline bool changed(int32 result) { return result == SQL_SUCCESS && Sql_NumRowsAffected(sql_handle) == 1; }

// Validate the actual configured schema, not just table names in the distribution SQL.
inline bool ready() {
	std::set<std::string> required;
	for (auto name : {schema_config.char_db, schema_config.cart_db, schema_config.inventory_db,
		schema_config.memo_db, schema_config.skill_db, schema_config.friend_db, schema_config.hotkey_db,
		schema_config.mercenary_owner_db, schema_config.acc_reg_num_table, schema_config.acc_reg_str_table,
		schema_config.char_reg_num_table, schema_config.char_reg_str_table, schema_config.guild_storage_db, schema_config.mail_attachment_db})
		if (!*name || !required.insert(name).second) return false;
	for (auto name : {"cz_checkpoint_account", "cz_checkpoint_container", "cz_checkpoint_gate", "cz_checkpoint_receipt", "cz_directory", "cz_directory_state"})
		if (!required.insert(name).second) return false;
	for (uint8 i = 0; i < slots; ++i) {
		auto def = interServerDb.find(i);
		const std::string table = !i ? "storage" : std::string("cz_storage_") + (i < 10 ? "0" : "") + std::to_string(i);
		if (!def || def->id != i || def->max_num != MAX_STORAGE || def->table != table || !required.insert(table).second) return false;
	}
	if (Sql_QueryStr(sql_handle, "SELECT TABLE_NAME FROM information_schema.TABLES WHERE TABLE_SCHEMA=DATABASE() AND ENGINE='InnoDB'") != SQL_SUCCESS) return false;
	int32 row;
	while ((row = Sql_NextRow(sql_handle)) == SQL_SUCCESS) {
		char* table = nullptr;
		if (Sql_GetData(sql_handle, 0, &table, nullptr) != SQL_SUCCESS || !table) return false;
		required.erase(table);
	}
	Sql_FreeResult(sql_handle);
	if (row != SQL_NO_DATA || !required.empty()) return false;
	return Sql_Query(sql_handle, "SELECT 1 FROM cz_checkpoint_gate WHERE schema_rev=%u AND allow_sessions=1 "
		"AND LENGTH(UNHEX(SHA2('checkpoint',256)))=32 AND (FIND_IN_SET('STRICT_TRANS_TABLES',@@sql_mode) OR FIND_IN_SET('STRICT_ALL_TABLES',@@sql_mode))", schema) == SQL_SUCCESS && one();
}

struct Fence {
	uint64 epoch{}, revision{}, last{};
	uint32 cid{}, ip{};
	uint16 port{};
	uint8 held{};
};
inline bool lock_account(uint32 aid, Fence& f) {
	return Sql_Query(sql_handle, "SELECT epoch,revision,last_operation,active_char,map_ip,map_port,held FROM cz_checkpoint_account WHERE account_id=%u FOR UPDATE", aid) == SQL_SUCCESS &&
		one() && column(0,f.epoch) && column(1,f.revision) && column(2,f.last) && column(3,f.cid) &&
		column(4,f.ip) && column(5,f.port) && column(6,f.held);
}
inline bool lock_character(uint32 aid, uint32 cid, int32& wallet) {
	uint16 capacity{};
	return Sql_Query(sql_handle, "SELECT inventory_slots,zeny FROM `%s` WHERE account_id=%u AND char_id=%u FOR UPDATE", schema_config.char_db, aid, cid) == SQL_SUCCESS &&
		one() && column(0, capacity) && capacity == MAX_INVENTORY && column(1, wallet) && wallet >= 0;
}
inline bool open(int32 server, const mmo_charstatus& status, Session& out) {
	if (!status.account_id || !status.char_id || status.inventory_slots != MAX_INVENTORY || server < 0 || server >= MAX_MAP_SERVERS || !map_server[server].checkpoint_ready) return false;
	Transaction tx;
	Fence f;
	int32 wallet;
	if (!tx.active || Sql_Query(sql_handle, "SELECT allow_bank,allow_directory,allow_transfer FROM cz_checkpoint_gate WHERE schema_rev=%u AND allow_sessions=1", schema) != SQL_SUCCESS ||
		!one() || !column(0, out.bank_enabled) || out.bank_enabled > 1 ||
		!column(1,out.directory_enabled) || out.directory_enabled > 1 || !column(2,out.transfer_enabled) || out.transfer_enabled > 1 ||
		Sql_Query(sql_handle, "INSERT INTO cz_checkpoint_account(account_id) VALUES(%u) ON DUPLICATE KEY UPDATE account_id=account_id", status.account_id) != SQL_SUCCESS ||
		!lock_account(status.account_id, f) || f.held || f.cid || f.epoch == UINT64_MAX || !lock_character(status.account_id, status.char_id, wallet) || wallet != status.zeny) return false;
	// Called only after the normal one-time char authentication (or the original autotrade check).
	out.epoch = f.epoch + 1;
	out.revision = f.revision;
	return changed(Sql_Query(sql_handle, "UPDATE cz_checkpoint_account SET epoch=epoch+1,last_operation=0,active_char=%u,map_ip=%u,map_port=%u WHERE account_id=%u AND epoch=%" PRIu64,
		status.char_id, map_server[server].ip, map_server[server].port, status.account_id, f.epoch)) && tx.commit();
}
inline bool belongs(int32 fd, const Key& k, const Fence& f) {
	if (f.held || !k.epoch || !k.operation || k.epoch != f.epoch || f.cid != k.cid || f.revision != k.expected || f.revision == UINT64_MAX) return false;
	for (const auto& peer : map_server)
		if (peer.checkpoint_ready && peer.fd == fd && peer.ip == f.ip && peer.port == f.port) return true;
	return false;
}
// First request on each authenticated map connection: reconcile the complete roster before
// accepting any new sessions. An old process cannot reconnect through an already-owned endpoint.
inline bool reconcile(int32 server, const std::vector<Resume>& roster) {
	if (server < 0 || server >= MAX_MAP_SERVERS || map_server[server].checkpoint_ready) return false;
	const auto& peer = map_server[server];
	std::set<uint32> retained;
	for (const auto& entry : roster) {
		const auto& k = entry.key;
		if (!k.aid || !k.cid || !k.epoch || entry.leaving > 1 || !retained.insert(k.aid).second) return false;
	}
	Transaction tx;
	if (!tx.active || Sql_Query(sql_handle, "SELECT account_id,active_char,epoch,revision,last_operation,held "
		"FROM cz_checkpoint_account WHERE map_ip=%u AND map_port=%u AND active_char<>0 ORDER BY account_id FOR UPDATE",
		peer.ip,peer.port) != SQL_SUCCESS) return false;
	struct Previous { uint32 aid,cid; uint64 epoch,revision,last; uint8 held; };
	std::vector<Previous> previous;
	int32 rc;
	while ((rc = Sql_NextRow(sql_handle)) == SQL_SUCCESS) {
		Previous p{};
		if (!column(0,p.aid) || !column(1,p.cid) || !column(2,p.epoch) || !column(3,p.revision) || !column(4,p.last) || !column(5,p.held)) return false;
		previous.push_back(p);
	}
	Sql_FreeResult(sql_handle);
	if (rc != SQL_NO_DATA) return false;
	for (const auto& entry : roster) {
		const auto& k = entry.key;
		Fence f;
		if (!lock_account(k.aid,f)) return false;
		if (entry.leaving && k.operation && f.epoch > k.epoch) {
			// A completed departure may already have been followed by a login elsewhere.
			// Permit receipt lookup only; belongs()/finalised() still require the current epoch.
			if (Sql_Query(sql_handle,"SELECT 1 FROM cz_checkpoint_receipt WHERE account_id=%u AND char_id=%u "
				"AND epoch=%" PRIu64 " AND operation_id=%" PRIu64 " AND (flags & %u)<>0 AND "
				"(revision=%" PRIu64 " OR revision=%" PRIu64 ") FOR UPDATE",k.aid,k.cid,k.epoch,k.operation,quit|handoff,k.expected,k.expected+1) != SQL_SUCCESS || !one()) return false;
			retained.erase(k.aid);
			continue;
		}
		if (f.epoch != k.epoch || f.ip != peer.ip || f.port != peer.port || f.held ||
			(f.cid != k.cid && (!entry.leaving || f.cid || !k.operation || f.last != k.operation))) return false;
		// The only acceptable gap is the one immutable request still held by this map.
		if (f.revision != k.expected && (!k.operation || f.last != k.operation || k.expected == UINT64_MAX || f.revision != k.expected+1)) return false;
		if (!entry.leaving && Sql_Query(sql_handle,"UPDATE `%s` SET online=1 WHERE account_id=%u AND char_id=%u",schema_config.char_db,k.aid,k.cid) != SQL_SUCCESS) return false;
	}
	for (const auto& p : previous) {
		if (p.held || retained.count(p.aid)) continue;
		// No surviving map snapshot. The account lock serialises against any lost COMMIT.
		// Only release a fence whose latest operation is provably in the durable ledger.
		if (p.last && (Sql_Query(sql_handle,"SELECT 1 FROM cz_checkpoint_receipt WHERE account_id=%u AND char_id=%u "
			"AND epoch=%" PRIu64 " AND operation_id=%" PRIu64 " AND revision=%" PRIu64 " FOR UPDATE",p.aid,p.cid,p.epoch,p.last,p.revision) != SQL_SUCCESS || !one())) return false;
		if (!changed(Sql_Query(sql_handle,"UPDATE cz_checkpoint_account SET active_char=0 WHERE account_id=%u AND active_char=%u AND epoch=%" PRIu64 " AND held=0",p.aid,p.cid,p.epoch))) return false;
	}
	if (!tx.commit()) return false;
	for (const auto& p : previous) {
		if (p.held || retained.count(p.aid)) continue;
		auto it = char_get_onlinedb().find(p.aid);
		if (it != char_get_onlinedb().end() && it->second && it->second->char_id == p.cid) char_set_char_offline(p.cid,p.aid);
		else char_get_chardb().erase(p.cid);
	}
	return true;
}

// A socket can be gone before the login loads, or after a committed handoff. A late
// disconnect must never clear another character or an already superseded epoch.
inline bool release(int32 fd, uint32 aid, uint32 cid, uint64 epoch, uint64 operation) {
	if (!aid || !cid || !epoch) return false;
	Transaction tx;
	Fence f;
	if (!tx.active || !lock_account(aid,f) || f.held || f.epoch != epoch || f.last != operation) return false;
	bool peer = false;
	for (const auto& m : map_server) if (m.fd == fd && m.checkpoint_ready && m.ip == f.ip && m.port == f.port) peer = true;
	if (!peer) return false;
	if (operation) {
		if (f.cid || Sql_Query(sql_handle,"SELECT 1 FROM cz_checkpoint_receipt WHERE account_id=%u AND epoch=%" PRIu64
			" AND operation_id=%" PRIu64 " AND char_id=%u AND (flags & %u)<>0",aid,epoch,operation,cid,handoff|selection) != SQL_SUCCESS || !one()) return false;
	} else if (f.cid != cid || !changed(Sql_Query(sql_handle,"UPDATE cz_checkpoint_account SET active_char=0 WHERE account_id=%u AND active_char=%u AND epoch=%" PRIu64 " AND last_operation=0",aid,cid,epoch))) return false;
	return tx.commit();
}
inline bool finalised(int32 fd, uint32 aid, uint32 cid, uint64 epoch, uint64 operation, uint8 flag) {
	if (!operation || !epoch || !aid || !cid) return false;
	for (const auto& m : map_server) {
		if (m.fd != fd || !m.checkpoint_ready) continue;
		return Sql_Query(sql_handle,"SELECT 1 FROM cz_checkpoint_account a JOIN cz_checkpoint_receipt r ON "
			"r.account_id=a.account_id AND r.epoch=a.epoch AND r.operation_id=a.last_operation AND r.revision=a.revision "
			"WHERE a.account_id=%u AND a.epoch=%" PRIu64 " AND a.active_char=0 AND a.held=0 AND a.map_ip=%u AND a.map_port=%u "
			"AND r.char_id=%u AND r.operation_id=%" PRIu64 " AND (r.flags & %u)<>0",aid,epoch,m.ip,m.port,cid,operation,flag) == SQL_SUCCESS && one();
	}
	return false;
}

inline bool lock_container(const Key& k, const Container& c, uint64& version) {
	if (slot(c.kind,c.number) >= caches) return false;
	const auto id = owner(k, c.kind);
	return Sql_Query(sql_handle, "INSERT INTO cz_checkpoint_container(account_id,owner_id,kind,storage_id) VALUES(%u,%u,%u,%u) ON DUPLICATE KEY UPDATE revision=revision", k.aid,id,c.kind,c.number) == SQL_SUCCESS &&
		Sql_Query(sql_handle, "SELECT revision FROM cz_checkpoint_container WHERE account_id=%u AND owner_id=%u AND kind=%u AND storage_id=%u FOR UPDATE", k.aid,id,c.kind,c.number) == SQL_SUCCESS &&
		one() && column(0,version) && version < UINT64_MAX;
}
inline bool bump(const Key& k, const Container& c) {
	return changed(Sql_Query(sql_handle, "UPDATE cz_checkpoint_container SET revision=revision+1 WHERE account_id=%u AND owner_id=%u AND kind=%u AND storage_id=%u AND revision=%" PRIu64,
		k.aid,owner(k,c.kind),c.kind,c.number,c.version));
}

inline Result read_storage(int32 fd, const Load& req, s_storage& data, uint64& current) {
	const auto& k = req.key;
	const auto& c = req.target;
	if (!k.aid || !k.cid || slot(c.kind,c.number) >= caches || req.mode > STOR_MODE_ALL) return Result::invalid;
	Transaction tx;
	Fence f;
	int32 wallet;
	if (!tx.active || !lock_account(k.aid,f)) return Result::retry;
	if (!belongs(fd,k,f)) return Result::stale;
	if (!lock_character(k.aid,k.cid,wallet) || !lock_container(k,c,current)) return Result::retry;
	if (c.version != UINT64_MAX && c.version != current) return Result::stale;
	if (!char_memitemdata_from_sql(&data, c.kind == TABLE_CART ? MAX_CART : MAX_STORAGE, owner(k,c.kind), static_cast<storage_type>(c.kind), c.number)) return Result::retry;
	if (!valid_store(k,c,data,true)) return Result::invalid;
	data.state.get = (req.mode & STOR_MODE_GET) != 0;
	data.state.put = (req.mode & STOR_MODE_PUT) != 0;
	return tx.commit() ? Result::committed : Result::retry;
}

#include "cz_warehouse.inc"
#include "cz_transfer.inc"

struct Change {
	std::string name, value;
	uint32 index = 0;
	int64 number = 0;
	uint8 kind = 0;
};
struct Image {
	HomeEdit home{};
	MarketPayout payout{};
	Manifest manifest{};
	mmo_charstatus status{};
	Container containers[caches]{};
	std::unique_ptr<s_storage> stores[caches];
	std::vector<Change> changes;
	Transfer move;
};
inline bool decode(const Key& key, const Bytes& bytes, Image& image) {
	Reader r{bytes};
	auto& m = image.manifest;
	if (!r.get(m) || !same(m.key,key) || (m.flags & ~(quit|handoff|auto_trade|selection|movement|market_flag|home_flag)) || (m.mask & ~15u) ||
		((m.flags & selection) && !(m.flags & quit)) || (!m.deposit && m.flags != movement && m.flags != market_flag && m.flags != home_flag && (m.mask & 3) != 3) ||
		(m.flags & quit && m.flags & handoff) || m.changes > 65535 || !r.get(image.status) ||
		image.status.account_id != key.aid || image.status.char_id != key.cid || image.status.inventory_slots != MAX_INVENTORY ||
		image.status.zeny < 0 || m.bank_before < 0 || (m.deposit && (m.flags || m.mask || m.changes)) ||
		((m.mask & 12) && (m.mask & 3) != 3)) return false;
	if (m.flags & home_flag) return m.flags == home_flag && !m.mask && !m.changes && !m.deposit &&
		r.get(image.home) && r.done() && cz_house::valid_edit(key,image.home);
	if (m.flags & market_flag) return m.flags == market_flag && !m.mask && !m.changes && !m.deposit &&
		r.get(image.payout) && r.done() && valid_counter(image.payout) && key.expected < UINT64_MAX-1;
	if (m.flags & movement) return m.flags == movement && !m.mask && !m.changes && !m.deposit && decode_transfer(r,image.move);
	std::unordered_set<uint64> ids;
	for (uint8 i = 0; i < caches; ++i) {
		if (!(m.mask & (1u << i))) continue;
		auto& c = image.containers[i];
		auto& s = image.stores[i];
		s = std::make_unique<s_storage>();
		if (!r.get(c) || slot(c.kind,c.number) != i || !r.get(*s) || !valid_store(key,c,*s,false)) return false;
		const item* rows = i == cart ? s->u.items_cart : i == pack ? s->u.items_inventory : s->u.items_storage;
		for (int j = 0; j < s->max_amount; ++j)
			if (rows[j].nameid && rows[j].unique_id && !ids.insert(rows[j].unique_id).second) return false;
	}
	std::set<std::pair<std::string,uint32>> seen;
	for (uint32 i = 0; i < m.changes; ++i) {
		Registry reg{};
		if (!r.get(reg) || !reg.name_len || reg.name_len > 32 || reg.data_len > 254 || reg.kind > 3 ||
			(reg.kind == 0 && reg.data_len != sizeof(int64)) || (reg.kind == 2 && !reg.data_len) || ((reg.kind & 1) && reg.data_len)) return false;
		Change c;
		c.index = reg.index;
		c.kind = reg.kind;
		c.name.resize(reg.name_len);
		if (!r.read(c.name.data(),reg.name_len) || c.name.find(char(0)) != std::string::npos || c.name.front() == '\x40' ||
			c.name.compare(0,2,"##") == 0 || strcmpi(c.name.c_str(),"#BANKVAULT") == 0 || !seen.emplace(c.name,c.index).second) return false;
		if (!c.kind) { if (!r.get(c.number) || !c.number) return false; }
		if (c.kind == 2) {
			c.value.resize(reg.data_len);
			if (!r.read(c.value.data(),reg.data_len) || c.value.find(char(0)) != std::string::npos) return false;
		}
		image.changes.push_back(std::move(c));
	}
	return r.done();
}

inline bool apply_change(const Key& k, Change& c) {
	const bool account = c.name.front() == '#';
	const char* table = account ? (c.kind >= 2 ? schema_config.acc_reg_str_table : schema_config.acc_reg_num_table) :
		(c.kind >= 2 ? schema_config.char_reg_str_table : schema_config.char_reg_num_table);
	const char* owner_col = account ? "account_id" : "char_id";
	uint32 id = account ? k.aid : k.cid;
	SqlStmt stmt{*sql_handle};
	if (c.kind & 1) {
		if (stmt.Prepare("DELETE FROM `%s` WHERE `%s`=? AND `key`=? AND `index`=?",table,owner_col) != SQL_SUCCESS) return false;
	} else {
		if (stmt.Prepare("INSERT INTO `%s` (`%s`,`key`,`index`,`value`) VALUES(?,?,?,?) ON DUPLICATE KEY UPDATE `value`=VALUES(`value`)",table,owner_col) != SQL_SUCCESS ||
			(c.kind ? stmt.BindParam(3,SQLDT_STRING,c.value.data(),c.value.size()) : stmt.BindParam(3,SQLDT_INT64,&c.number,0)) != SQL_SUCCESS) return false;
	}
	return stmt.BindParam(0,SQLDT_UINT32,&id,0) == SQL_SUCCESS && stmt.BindParam(1,SQLDT_STRING,c.name.data(),c.name.size()) == SQL_SUCCESS &&
		stmt.BindParam(2,SQLDT_UINT32,&c.index,0) == SQL_SUCCESS && stmt.Execute() == SQL_SUCCESS;
}

// The bank is not a writable generic registry variable. Validate both old balances under the account lock.
inline Result bank(Image& image, int32 wallet, Receipt& reply) {
	const auto& m = image.manifest;
	if (!m.deposit) return Result::committed;
	if (Sql_Query(sql_handle, "SELECT allow_bank FROM cz_checkpoint_gate WHERE schema_rev=%u",schema) != SQL_SUCCESS || !one()) return Result::retry;
	uint8 enabled = 0;
	if (!column(0,enabled) || enabled != 1) return Result::unavailable;
	if (Sql_Query(sql_handle, "SELECT `value` FROM `%s` WHERE account_id=%u AND `key`='#BANKVAULT' AND `index`=0 FOR UPDATE",schema_config.acc_reg_num_table,m.key.aid) != SQL_SUCCESS) return Result::retry;
	int32 before = 0;
	if (Sql_NumRows(sql_handle) && (!one() || !column(0,before))) return Result::invalid;
	if (wallet != image.status.zeny || before != m.bank_before) return Result::stale;
	int64 after = int64(before) + m.deposit, remaining = int64(wallet) - m.deposit;
	if (after < 0 || after > MAX_BANK_ZENY || remaining < 0 || remaining > MAX_ZENY) return Result::invalid;
	Change reg{"#BANKVAULT", "", 0, after, static_cast<uint8>(after ? 0 : 1)};
	if (!apply_change(m.key,reg)) return Result::retry;
	reply.bank = static_cast<int32>(after);
	image.status.zeny = static_cast<int32>(remaining);
	return Result::committed;
}

// CRC only detects broken framing. Bind the durable idempotency key to SHA-256 of the exact bytes,
// including account, character, epoch, expected versions and all container/variable deltas.
inline bool digest(Bytes& data, std::string& out) {
	SqlStmt stmt{*sql_handle};
	char text[65]{};
	if (stmt.PrepareStr("SELECT SHA2(?,256)") != SQL_SUCCESS || stmt.BindParam(0, SQLDT_BLOB, data.data(), data.size()) != SQL_SUCCESS ||
		stmt.Execute() != SQL_SUCCESS || stmt.BindColumn(0,SQLDT_STRING,text,sizeof(text)) != SQL_SUCCESS || stmt.NextRow() != SQL_SUCCESS ||
		std::strlen(text) != 64 || std::strspn(text,"0123456789abcdefABCDEF") != 64) return false;
	out.assign(text,64);
	return true;
}
inline Result receipt(const Key& k, const std::string& hash, Receipt& ack) {
	if (Sql_Query(sql_handle, "SELECT char_id,request_digest=UNHEX('%s'),revision,wallet,bank_balance,touched FROM cz_checkpoint_receipt "
		"WHERE account_id=%u AND epoch=%" PRIu64 " AND operation_id=%" PRIu64 " FOR UPDATE",hash.c_str(),k.aid,k.epoch,k.operation) != SQL_SUCCESS) return Result::retry;
	if (Sql_NumRows(sql_handle) == 0) return Result::absent;
	uint32 cid;
	uint8 match;
	if (!one() || !column(0,cid) || !column(1,match) || !column(2,ack.revision) || !column(3,ack.wallet) || !column(4,ack.bank) || !column(5,ack.touched)) return Result::retry;
	return cid == k.cid && match == 1 && ack.revision == k.expected + 1 ? Result::committed : Result::invalid;
}
inline bool persist(const Key& k, const Manifest& m, const std::string& hash, const Receipt& ack) {
	if (!changed(Sql_Query(sql_handle, "UPDATE cz_checkpoint_account SET revision=revision+1,last_operation=%" PRIu64 ",active_char=%u "
		"WHERE account_id=%u AND active_char=%u AND epoch=%" PRIu64 " AND revision=%" PRIu64 " AND held=0",
		k.operation, (m.flags & (quit|handoff)) ? 0u : k.cid, k.aid,k.cid,k.epoch,k.expected))) return false;
	return changed(Sql_Query(sql_handle, "INSERT INTO cz_checkpoint_receipt(account_id,epoch,operation_id,char_id,request_digest,revision,flags,wallet,bank_balance,bank_delta,touched) "
		"VALUES(%u,%" PRIu64 ",%" PRIu64 ",%u,UNHEX('%s'),%" PRIu64 ",%u,%d,%d,%d,%u)",k.aid,k.epoch,k.operation,k.cid,hash.c_str(),ack.revision,m.flags,ack.wallet,ack.bank,m.deposit,unsigned(ack.touched)));
}

// Publish only after COMMIT, or after a fenced lookup has proved the very same commit.
// A late answer must never remove a new character or reissue an old login transition.
inline void publish(const Key& k, const Image& image, const Receipt& ack) {
	const auto& m = image.manifest;
	auto& cache = char_get_chardb();
	auto it = cache.find(k.cid);
	if (it != cache.end() && it->second && it->second->account_id == k.aid) {
		if (m.deposit || m.flags == market_flag || m.flags == home_flag) it->second->zeny = ack.wallet;
		else if (m.flags != movement) *it->second = image.status;
	}
	if (!(m.flags & quit)) return;
	auto online = char_get_onlinedb().find(k.aid);
	if (online != char_get_onlinedb().end() && online->second && online->second->char_id == k.cid) {
		char_set_char_offline(k.cid,k.aid,(m.flags & selection) != 0);
	} else if (online == char_get_onlinedb().end() || !online->second || online->second->char_id == UINT32_MAX) {
		cache.erase(k.cid);
	}
}

// New trades may affect the owner's escrow and a previous bidder's refund.
// Never put these internal identities on a map or client packet.
struct MarketLocks {
	cz_market::Participants parties{};
	std::vector<cz_market::Party> members;
	Result status = Result::committed;
};
Result home_change(Transaction& tx, Image& image, int32 wallet, const Fence& fence);
bool market_accounts(const Image& image, MarketLocks& locks, Fence& actor);
Result market_characters(MarketLocks& locks);
Result market_payout(const Transaction& tx, Image& image, int32 wallet, const cz_market::Participants& parties);

inline Result commit(int32 fd, Bytes& bytes, bool query_only, Receipt& ack) {
	const Key& k = ack.key;
	Image image;
	if (!decode(k,bytes,image)) return Result::invalid;
	const auto& m = image.manifest;
	std::string hash;
	Fence fence;
	Transaction tx;
	if (!tx.active || !digest(bytes,hash)) return Result::retry;
	MarketLocks locks;
	const bool trade = m.flags == market_flag && image.payout.trade.kind && !query_only;
	// A receipt lookup never depends on the order still being open, on its
	// current leader, or on the new-trade switch. For a duplicate write, defer
	// even a failed order hint until after looking up the immutable receipt.
	if (trade ? !market_accounts(image,locks,fence) : !lock_account(k.aid,fence)) return Result::retry;
	// Look up a prior commit before checking today's revision. Never perform its writes twice.
	Result prior = receipt(k,hash,ack);
	if (prior != Result::absent) {
		if (prior != Result::committed) return prior;
		const bool current = !fence.held && fence.epoch == k.epoch && fence.revision == ack.revision && fence.last == k.operation;
		if (m.flags == market_flag || m.flags == home_flag) {
			Key successor = k;
			successor.expected = ack.revision;
			if (!current || !belongs(fd,successor,fence) || (m.flags == home_flag ?
				!cz_house::receipt(m,image.home,image.status.zeny,ack) : !payout_receipt(m,image.payout,image.status.zeny,ack)))
				return Result::stale;
		}
		if (!tx.commit()) return Result::retry;
		if (current) publish(k,image,ack);
		return Result::committed;
	}
	if (!belongs(fd,k,fence) || k.operation <= fence.last) return Result::stale;
	if (query_only) return Result::absent;
	if (trade) {
		const auto ready = market_characters(locks);
		if (ready != Result::committed) return ready;
	}
	int32 wallet;
	if (!lock_character(k.aid,k.cid,wallet)) return Result::retry;
	auto& cache = char_get_chardb();
	if (cache.find(k.cid) == cache.end()) {
		// Char may have restarted while the map process retained the immutable request.
		mmo_charstatus snapshot{};
		if (!char_mmo_char_fromsql(k.cid, &snapshot, true)) return Result::retry;
	}
	auto it = cache.find(k.cid);
	if (it == cache.end() || !it->second || it->second->account_id != k.aid || it->second->zeny != wallet) return Result::stale;
	for (uint8 i = 0; i < caches; ++i) {
		if (!image.stores[i]) continue;
		uint64 current;
		if (!lock_container(k,image.containers[i],current)) return Result::retry;
		if (image.containers[i].version != current) return Result::stale;
	}
	if (m.flags == home_flag) {
		const auto result = home_change(tx,image,wallet,fence);
		if (result != Result::committed) return result;
	} else if (m.flags == market_flag) {
		const auto result = market_payout(tx,image,wallet,locks.parties);
		if (result != Result::committed) return result;
	}
	ack.bank = m.bank_before;
	if (m.flags == movement) {
		if (image.status.zeny != wallet) return Result::stale;
		const auto result = transfer(k,image.move,ack);
		if (result != Result::committed) return result;
	} else if (m.deposit) {
		const Result result = bank(image,wallet,ack);
		if (result != Result::committed) return result;
		if (!changed(Sql_Query(sql_handle, "UPDATE `%s` SET zeny=%d WHERE char_id=%u AND account_id=%u AND zeny=%d",schema_config.char_db,image.status.zeny,k.cid,k.aid,wallet))) return Result::retry;
	} else if (m.flags != market_flag && m.flags != home_flag && char_mmo_char_tosql(k.cid,&image.status)) return Result::retry;
	for (uint8 i = 0; i < caches; ++i) {
		if (!image.stores[i]) continue;
		auto& s = *image.stores[i];
		const item* rows = i == pack ? s.u.items_inventory : i == cart ? s.u.items_cart : s.u.items_storage;
		if (char_memitemdata_to_sql(rows,s.max_amount,s.id,s.type,s.stor_id) || !bump(k,image.containers[i])) return Result::retry;
		if (s.type == TABLE_STORAGE && !cz_directory::refresh(sql_handle,k.aid,s.stor_id,image.containers[i].version+1)) return Result::retry;
	}
	for (auto& c : image.changes) if (!apply_change(k,c)) return Result::retry;
	ack.wallet = image.status.zeny;
	ack.revision = k.expected + 1;
	if (!persist(k,m,hash,ack) || !tx.commit()) return Result::retry;
	publish(k,image,ack);
	return Result::committed;
}

template<class T> inline void reply(int32 fd, uint16 cmd, const T& header, const s_storage* body = nullptr) {
	const size_t size = 4 + sizeof(header) + (body ? sizeof(*body) : 0);
	WFIFOHEAD(fd,size);
	WFIFOW(fd,0) = cmd;
	WFIFOW(fd,2) = static_cast<uint16>(size);
	std::memcpy(WFIFOP(fd,4),&header,sizeof(header));
	if (body) std::memcpy(WFIFOP(fd,4+sizeof(header)),body,sizeof(*body));
	WFIFOSET(fd,size);
}

// A map sends all parts of one bounded frame consecutively on its ordered TCP link.
// One assembler per authenticated map, not per player or user-supplied request id.
struct Assembly {
	Fragment head{};
	uint16 next = 0, command = 0;
	t_tick deadline = 0;
	Bytes data;
};
inline std::array<Assembly, MAX_MAP_SERVERS> incoming{};
inline void reset(int32 server) { if (server >= 0 && server < MAX_MAP_SERVERS) incoming[server] = {}; }
inline void expire(t_tick now) {
	for (auto& a : incoming) if (a.next && DIFF_TICK(now,a.deadline) >= 0) a = {};
}
inline bool receive(int32 fd) {
	const uint16 cmd = RFIFOW(fd,0), len = RFIFOW(fd,2);
	if (cmd == index_request) return receive_index(fd,len);
	if (cmd == load_request) {
		if (len != 4 + sizeof(Load)) return false;
		Loaded response{};
		std::memcpy(&response.request,RFIFOP(fd,4),sizeof(Load));
		s_storage data{};
		try { response.result = read_storage(fd,response.request,data,response.version); }
		catch (...) { response.result = Result::retry; }
		reply(fd,load_result,response,response.result == Result::committed ? &data : nullptr);
		return true;
	}
	if ((cmd != save_request && cmd != check_request) || len < 4 + sizeof(Fragment)) return false;
	int32 server;
	ARR_FIND(0,MAX_MAP_SERVERS,server,map_server[server].fd == fd);
	if (server >= MAX_MAP_SERVERS) return false;
	Fragment h{};
	std::memcpy(&h,RFIFOP(fd,4),sizeof(h));
	const size_t n = len - 4 - sizeof(h);
	if (!valid_frame(h,n)) return false;
	auto& a = incoming[server];
	const auto now = gettick();
	expire(now);
	if (h.index == 0) {
		a = {};
		a.head = h;
		a.command = cmd;
		a.deadline = now + 15000;
		a.data.reserve(h.bytes);
	}
	if (h.index != a.next || cmd != a.command || !same(h.key,a.head.key) || h.bytes != a.head.bytes || h.checksum != a.head.checksum ||
		!append(a.data,RFIFOP(fd,4+sizeof(h)),n)) { reset(server); return false; }
	if (++a.next < h.count) return true;
	Receipt ack{h.key,0,h.checksum,0,0,Result::invalid};
	if (a.data.size() == h.bytes && checksum(a.data) == h.checksum) {
		try { ack.result = commit(fd,a.data,cmd == check_request,ack); }
		catch (...) { ack.result = Result::retry; }
	}
	reset(server);
	reply(fd,save_result,ack);
	return true;
}
} // namespace cz_char
