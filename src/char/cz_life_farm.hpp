// Copyright (c) rAthena Dev Teams - Licensed under GNU GPL
#pragma once

#include <algorithm>
#include <array>
#include <cstddef>
#include <cstdint>
#include <cstring>
#include <utility>
#include <set>
#include <string>

#include <common/cz_life_farm.hpp>
#include "cz_checkpoint.hpp"
#include "cz_life_assets.hpp"

namespace cz_char {
using namespace cz_save;

namespace farm_detail {

// No writes before checking the gate and every transactional participant.
inline bool enabled_and_ready(bool query_only) {
	if (Sql_Query(sql_handle, "SELECT 1 FROM cz_checkpoint_gate WHERE schema_rev=%u AND allow_sessions=1 "
		"AND (allow_life=1 OR %u=1) AND (FIND_IN_SET('STRICT_TRANS_TABLES',@@sql_mode) OR "
		"FIND_IN_SET('STRICT_ALL_TABLES',@@sql_mode)) LOCK IN SHARE MODE", schema, unsigned(query_only)) != SQL_SUCCESS || !one())
		return false;
	std::set<std::string> required = {
		"cz_checkpoint_gate", "cz_checkpoint_account", "cz_checkpoint_container", "cz_checkpoint_receipt",
		"cz_life_round", "cz_life_item", "cz_life_progress", "cz_life_farm_legacy", "cz_life_receipt"
	};
	for (auto name : {schema_config.char_db, schema_config.inventory_db, schema_config.char_reg_num_table}) {
		if (!*name || std::strspn(name,"abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789_") != std::strlen(name) ||
			!required.insert(name).second) return false;
	}
	if (Sql_QueryStr(sql_handle, "SELECT TABLE_NAME FROM information_schema.TABLES WHERE TABLE_SCHEMA=DATABASE() AND ENGINE='InnoDB'") != SQL_SUCCESS)
		return false;
	int32 row;
	while ((row = Sql_NextRow(sql_handle)) == SQL_SUCCESS) {
		char* table = nullptr;
		if (Sql_GetData(sql_handle, 0, &table, nullptr) != SQL_SUCCESS || !table) break;
		required.erase(table);
	}
	Sql_FreeResult(sql_handle);
	return row == SQL_NO_DATA && required.empty();
}

// The normal pack load has already established this row. Do not upsert here:
// a blocked cutover must be able to commit just its audit record.
inline bool lock_pack(const Key& key, uint64& version) {
	return Sql_Query(sql_handle, "SELECT revision FROM cz_checkpoint_container WHERE account_id=%u "
		"AND owner_id=%u AND kind=%u AND storage_id=0 FOR UPDATE", key.aid, key.cid, unsigned(TABLE_INVENTORY)) == SQL_SUCCESS &&
		one() && column(0,version) && version < UINT64_MAX;
}

inline Bytes intent_bytes(const FarmIntent& intent) {
	Bytes bytes(sizeof(intent));
	std::memcpy(bytes.data(), &intent, sizeof(intent));
	return bytes;
}

inline std::string hex(const void* data, size_t size) {
	static constexpr char digits[] = "0123456789abcdef";
	const auto* bytes = static_cast<const uint8*>(data);
	std::string result;
	result.resize(size * 2);
	for (size_t i = 0; i < size; ++i) {
		result[i * 2] = digits[bytes[i] >> 4];
		result[i * 2 + 1] = digits[bytes[i] & 15];
	}
	return result;
}

inline std::string reply_hex(const FarmReply& reply) {
	return hex(&reply, sizeof(reply));
}

inline void seed(FarmReply& reply, const FarmIntent& intent, uint32 crc) {
	reply = {};
	reply.key = intent.key;
	reply.revision = intent.key.expected;
	reply.pack_version = intent.pack_version;
	reply.wallet = -1; // No authoritative balance on a transport failure.
	reply.checksum = crc;
	reply.protocol = farm_protocol;
}

// Only these deterministic farm decisions may be recorded after rewinding
// the action. Unknown outcomes and SQL errors must abort the outer transaction.
inline int8 refusal_code(cz_life::Code code) {
	switch (code) {
		case cz_life::Code::denied: return -1;
		case cz_life::Code::insufficient: return -2;
		case cz_life::Code::legacy: return -3;
		case cz_life::Code::stale_round:
		case cz_life::Code::occupied:
		case cz_life::Code::not_ready:
		case cz_life::Code::closed:
		case cz_life::Code::already_done:
		case cz_life::Code::daily_limit: return -4;
		default: return 0;
	}
}

inline Result reject(FarmReply& reply, const FarmIntent& intent, uint32 crc, Result result,
	int8 code, const Fence* fence = nullptr, int32 wallet = -1, uint64 pack_version = UINT64_MAX) {
	seed(reply, intent, crc);
	reply.result = result;
	reply.code = code;
	if (fence)
		reply.revision = fence->revision;
	if (pack_version != UINT64_MAX)
		reply.pack_version = pack_version;
	if (wallet >= 0)
		reply.wallet = wallet;
	return result;
}

inline bool read_plot(const cz_life::State& state, FarmPlot& plot) {
	plot = {};
	plot.round = state.key.round; // Closed slots still fence the next round.
	if (!state.active())
		return true;
	if (!state.choice || state.choice > std::size(cz_life::rules::crops) || !state.key.round)
		return false;
	const auto& crop = cz_life::rules::crops[state.choice - 1];
	plot.crop = crop.id;
	plot.watered = state.watered ? 1 : 0;
	if (state.phase == cz_life::Phase::pending) {
		if (state.reward.count != 1 || !state.reward.items[0].amount || state.reward.items[0].amount > UINT16_MAX)
			return false;
		plot.due = static_cast<uint16>(state.reward.items[0].amount);
		return true;
	}
	if (state.ready_at > state.now) {
		const uint64 left = state.ready_at - state.now;
		if (left > UINT32_MAX)
			return false;
		plot.left = static_cast<uint32>(left);
	}
	return true;
}

inline bool read_plots(const cz_life::Tx& tx, FarmReply& reply, const std::array<uint16,3>& gains) {
	for (uint32 i = 0; i < gains.size(); ++i) {
		cz_life::State state;
		if (cz_life::status(tx, cz_life::Source::farm, i + 1, state) != cz_life::Code::ok ||
			!read_plot(state, reply.plots[i])) return false;
		if (reply.code == 1) reply.plots[i].gain = gains[i];
	}
	return true;
}

// Require the immediately preceding ordinary checkpoint of this same writer.
// The pinned character row, not packet coordinates, supplies the NPC location.
// Queries never re-authorize a transaction that already has a durable receipt.
using Authorize = cz_life::Admission (*)(const cz_life::Tx&, const FarmIntent&, const Fence&, cz_life::assets::Policy&);
inline cz_life::Admission authorize_farm(const cz_life::Tx& tx, const FarmIntent& f, const Fence& fence,
	cz_life::assets::Policy& policy) {
	using cz_life::Admission;
	const auto& k = f.key;
	if (!fence.last || k.operation != fence.last+1 || tx.sql != sql_handle ||
		tx.account_id != k.aid || tx.char_id != k.cid) return Admission::denied;
	if (Sql_Query(tx.sql, "SELECT c.last_x,c.last_y FROM `%s` c JOIN cz_checkpoint_receipt r "
		"ON r.account_id=c.account_id AND r.char_id=c.char_id WHERE c.account_id=%u AND c.char_id=%u "
		"AND BINARY c.last_map='%s' AND c.last_instanceid=0 AND c.hp>0 AND r.epoch=%" PRIu64
		" AND r.operation_id=%" PRIu64 " AND r.revision=%" PRIu64 " AND r.flags=0 AND r.bank_delta=0 "
		"AND r.touched=0 AND r.wallet=c.zeny FOR UPDATE", schema_config.char_db, k.aid, k.cid,
		farm_map, k.epoch, fence.last, k.expected) != SQL_SUCCESS) return Admission::error;
	int32 x{}, y{};
	const bool present = one() && column(0,x) && column(1,y);
	Sql_FreeResult(tx.sql);
	if (!present || !farm_near(x,y)) return Admission::denied;
	// Dynamic carrying capacity belongs to the authenticated map. Both peers
	// check item weights against the explicit policy; an override may only lower
	// the native stack cap. Never accept a custom, equipped or favorited stack.
	const auto owner = [tx](const cz_life::Tx& t) {
		return t.sql == tx.sql && t.account_id == tx.account_id && t.char_id == tx.char_id;
	};
	policy.access = [owner](const cz_life::Tx& t, const item& it) {
		return owner(t) && farm_plain(it) && (it.id > 0 || (!it.id && it.amount == 1)) ? Admission::ok : Admission::denied;
	};
	if (f.action == FarmAction::start) {
		policy.admit = [owner,slot=f.slot,round=f.rounds[f.slot-1],choice=f.choice]
			(const cz_life::Tx& t, const cz_life::Key& plot, uint32 seed, bool progress) {
			return owner(t) && !progress && plot.source == cz_life::Source::farm && plot.slot == slot &&
				plot.round == round && seed == choice ? Admission::ok : Admission::denied;
		};
	}
	return Admission::ok;
}

enum class ReceiptState { absent, committed, invalid, retry };

inline ReceiptState life_receipt(const FarmIntent& intent, uint32 crc, const std::string& digest,
	FarmReply& reply) {
	if (Sql_Query(sql_handle,
		"SELECT char_id,request_digest=UNHEX('%s'),revision,pack_revision,wallet,result,response "
		"FROM cz_life_receipt WHERE account_id=%u AND epoch=%" PRIu64 " AND operation_id=%" PRIu64 " FOR UPDATE",
		digest.c_str(), intent.key.aid, intent.key.epoch, intent.key.operation) != SQL_SUCCESS)
		return ReceiptState::retry;
	if (Sql_NumRows(sql_handle) == 0) {
		Sql_FreeResult(sql_handle);
		return ReceiptState::absent;
	}
	uint32 cid = 0;
	uint8 matched = 0;
	uint64 revision = 0, pack_revision = 0;
	int32 wallet = -1, stored_code = 0;
	char* response = nullptr;
	size_t response_size = 0;
	const bool read = one() && column(0, cid) && column(1, matched) && column(2, revision) &&
		column(3, pack_revision) && column(4, wallet) && column(5, stored_code) &&
		Sql_GetData(sql_handle, 6, &response, &response_size) == SQL_SUCCESS && response &&
		response_size == sizeof(FarmReply);
	if (!read) {
		Sql_FreeResult(sql_handle);
		return ReceiptState::retry;
	}
	FarmReply stored{};
	std::memcpy(&stored, response, sizeof(stored));
	Sql_FreeResult(sql_handle);
	if (cid != intent.key.cid || matched != 1 || revision != intent.key.expected + 1 ||
		pack_revision != stored.pack_version || wallet != stored.wallet || stored_code != stored.code ||
		stored.result != Result::committed || stored.checksum != crc || stored.protocol != farm_protocol ||
		!valid_farm_reply(intent, stored, crc))
		return ReceiptState::invalid;
	reply = stored;
	return ReceiptState::committed;
}

inline ReceiptState checkpoint_receipt(const FarmIntent& intent, const std::string& digest,
	const FarmReply& reply) {
	if (Sql_Query(sql_handle,
		"SELECT char_id,request_digest=UNHEX('%s'),revision,flags,wallet,bank_balance,touched,bank_delta "
		"FROM cz_checkpoint_receipt WHERE account_id=%u AND epoch=%" PRIu64 " AND operation_id=%" PRIu64 " FOR UPDATE",
		digest.c_str(), intent.key.aid, intent.key.epoch, intent.key.operation) != SQL_SUCCESS)
		return ReceiptState::retry;
	if (!Sql_NumRows(sql_handle)) {
		Sql_FreeResult(sql_handle);
		return ReceiptState::absent;
	}
	uint32 cid = 0;
	uint8 matched = 0, flags = 0;
	uint64 revision = 0;
	int32 wallet = -1, bank = -1, delta = -1;
	uint16 stored_touched = 0;
	const bool result = one() && column(0, cid) && column(1, matched) && column(2, revision) &&
		column(3, flags) && column(4, wallet) && column(5, bank) && column(6, stored_touched) && column(7, delta);
	Sql_FreeResult(sql_handle);
	if (!result) return ReceiptState::retry;
	return cid == intent.key.cid && matched == 1 && revision == reply.revision && flags == farm_flag &&
		wallet == reply.wallet && !bank && !delta && stored_touched == farm_credit(intent,reply.code)
		? ReceiptState::committed : ReceiptState::invalid;
}

inline bool persist_life(const FarmIntent& intent, const std::string& digest,
	const FarmReply& reply) {
	return changed(Sql_Query(sql_handle,
		"INSERT INTO cz_life_receipt(account_id,epoch,operation_id,char_id,request_digest,revision,pack_revision,wallet,result,response) "
		"VALUES(%u,%" PRIu64 ",%" PRIu64 ",%u,UNHEX('%s'),%" PRIu64 ",%" PRIu64 ",%u,%d,UNHEX('%s'))",
		intent.key.aid, intent.key.epoch, intent.key.operation, intent.key.cid, digest.c_str(),
		reply.revision, reply.pack_version, unsigned(reply.wallet), int(reply.code), reply_hex(reply).c_str()));
}

inline void publish(const FarmIntent& intent, const FarmReply& reply) {
	auto it = char_get_chardb().find(intent.key.cid);
	if (it != char_get_chardb().end() && it->second && it->second->account_id == intent.key.aid)
		it->second->zeny = reply.wallet;
}

} // namespace farm_detail

// One pinned transaction for the entire farm operation. Query mode never creates a
// missing receipt and never advances the checkpoint revision.
inline Result commit_farm(int32 fd, const FarmIntent& intent, uint32 crc, bool query_only,
	FarmReply& reply_out, farm_detail::Authorize authorize) {
	using namespace farm_detail;
	const auto& key = intent.key;
	auto bytes = intent_bytes(intent);
	if (!valid_farm(intent) || checksum(bytes) != crc)
		return reject(reply_out, intent, crc, Result::invalid, -1);
	seed(reply_out, intent, crc);
	Transaction tx;
	if (!tx.active) return reject(reply_out, intent, crc, Result::retry, -1);
	// Closing the write gate must not strand a committed operation awaiting lookup.
	if (!enabled_and_ready(query_only)) return reject(reply_out, intent, crc, Result::unavailable, -1);
	Fence fence;
	std::string hash;
	if (!lock_account(key.aid, fence) || !digest(bytes, hash))
		return reject(reply_out, intent, crc, Result::retry, -1);
	int32 wallet = -1;
	uint64 pack_version = UINT64_MAX;
	const auto fail = [&](Result result = Result::retry, int8 code = -1) {
		return reject(reply_out, intent, crc, result, code, &fence, wallet, pack_version);
	};
	// Verify endpoint, epoch and active character even for a historical receipt.
	Key session = key;
	session.expected = fence.revision;
	if (!belongs(fd, session, fence)) return fail(Result::stale, -4);
	const auto prior = life_receipt(intent, crc, hash, reply_out);
	if (prior == ReceiptState::retry) return fail();
	if (prior == ReceiptState::invalid) return fail(Result::invalid);
	const auto checkpoint = checkpoint_receipt(intent, hash, reply_out);
	if (checkpoint == ReceiptState::invalid) return fail(Result::invalid);
	if (checkpoint != prior) return fail(); // Never execute over a partial ledger.
	if (prior == ReceiptState::committed) {
		const bool current = fence.revision == reply_out.revision && fence.last == key.operation;
		if (!current && (fence.revision <= reply_out.revision || fence.last <= key.operation)) return fail();
		if (!tx.commit()) return fail();
		if (current) farm_detail::publish(intent, reply_out);
		return Result::committed;
	}
	if (key.expected != fence.revision || key.operation <= fence.last) return fail(Result::stale, -4);
	if (query_only) return fail(Result::absent);
	if (!lock_character(key.aid, key.cid, wallet) || !lock_pack(key, pack_version)) return fail();
	if (wallet != intent.wallet || pack_version != intent.pack_version) return fail(Result::stale, -4);

	const cz_life::Tx life{sql_handle, key.aid, key.cid};
	cz_life::assets::Policy checks;
	if (!authorize) return fail(Result::denied);
	const auto admission = authorize(life, intent, fence, checks);
	if (admission == cz_life::Admission::error) return fail();
	if (admission != cz_life::Admission::ok || !checks.access ||
		(intent.action == FarmAction::start && !checks.admit)) return fail(Result::denied);
	// Both successful actions and deterministic decisions own exactly one ledger
	// entry. A failed SQL operation or an uncertain COMMIT is NEVER a refusal.
	const auto finish = [&](int8 code, int32 balance, bool changed_pack) {
		reply_out.result = Result::committed;
		reply_out.code = code;
		reply_out.revision = key.expected + 1;
		reply_out.pack_version = pack_version + changed_pack;
		reply_out.wallet = balance;
		if (!valid_farm_reply(intent, reply_out, crc)) return fail();
		if (changed_pack && !bump(key, Container{TABLE_INVENTORY, 0, pack_version})) return fail();
		Manifest manifest{};
		manifest.key = key;
		manifest.flags = farm_flag;
		Receipt ack{};
		ack.key = key;
		ack.revision = reply_out.revision;
		ack.wallet = balance;
		ack.touched = changed_pack;
		if (!persist(key, manifest, hash, ack) || !persist_life(intent, hash, reply_out) || !tx.commit()) return fail();
		farm_detail::publish(intent, reply_out);
		return Result::committed;
	};
	const auto migration = cz_life::legacy::migrate(life, intent.action == FarmAction::status);
	// migrate() checks all original plots before importing. On legacy refusal
	// only its intentional blocked audit marker may accompany the decision.
	if (migration == cz_life::Code::legacy) return finish(-3,wallet,false);
	if (migration != cz_life::Code::ok) return fail();
	cz_life::assets::Input input;
	input.weight = intent.weight;
	input.capacity = intent.capacity;
	for (const auto& limit : intent.limits) {
		const t_itemid id = limit.id;
		if (!input.items.emplace(id, cz_life::assets::Limit{limit.maximum, limit.weight}).second)
			return fail(Result::invalid);
	}
	cz_life::assets::Adapter adapter(life, wallet, std::move(input), std::move(checks));
	const auto hooks = adapter.hooks();
	const cz_life::Key plot{cz_life::Source::farm, intent.slot, intent.slot ? intent.rounds[intent.slot - 1] : 0};
	std::array<uint16,3> gains{};
	cz_life::Code code;
	// harvest may already have prepared a preceding plot when a later one
	// proves stale. Keep the outer account/character locks and rewind the batch.
	if (Sql_QueryStr(sql_handle,"SAVEPOINT cz_farm_action") != SQL_SUCCESS) return fail();
	switch (intent.action) {
		case FarmAction::status: code = cz_life::Code::ok; break;
		case FarmAction::start: code = cz_life::start(life, plot, intent.choice, hooks); break;
		case FarmAction::water: code = cz_life::care(life, plot, cz_life::Care::water); break;
		case FarmAction::uproot: code = cz_life::care(life, plot, cz_life::Care::uproot); break;
		case FarmAction::claim: // valid_farm restricts this to exactly one round.
		case FarmAction::harvest:
			code = cz_life::harvest(life, {intent.rounds[0], intent.rounds[1], intent.rounds[2]}, hooks, gains);
			break;
		default: return fail(Result::invalid);
	}
	if (code != cz_life::Code::ok && code != cz_life::Code::pending_full) {
		if (code == cz_life::Code::invalid) return fail(Result::invalid);
		const int8 decision = refusal_code(code);
		if (!decision || Sql_QueryStr(sql_handle,"ROLLBACK TO SAVEPOINT cz_farm_action") != SQL_SUCCESS) return fail();
		return finish(decision,wallet,false);
	}
	reply_out.code = code == cz_life::Code::pending_full ? 2 : 1;
	if (!read_plots(life, reply_out, gains)) return fail();
	return finish(reply_out.code,adapter.wallet(),!adapter.deltas().empty());
}

inline bool receive_farm(int32 fd, farm_detail::Authorize authorize) {
	static_assert(4 + sizeof(FarmReply) <= UINT16_MAX && 4 + sizeof(FarmFrame) <= UINT16_MAX);
	if (RFIFOREST(fd) < 4 || RFIFOW(fd, 0) != farm_request) return false;
	const uint16 length = RFIFOW(fd, 2);
	if (length != 4 + sizeof(FarmFrame)) {
		if (length < 4 || RFIFOREST(fd) < length) return false;
		FarmReply malformed{};
		FarmIntent empty{};
		farm_detail::reject(malformed, empty, 0, Result::invalid, -1);
		reply(fd, farm_result, malformed);
		return true;
	}
	if (RFIFOREST(fd) < length) return false;
	FarmFrame frame{};
	std::memcpy(&frame, RFIFOP(fd, 4), sizeof(frame));
	FarmReply response{};
	if (frame.query > 1 || !cz_save::valid_farm(frame.intent) ||
		cz_save::checksum(farm_detail::intent_bytes(frame.intent)) != frame.checksum) {
		farm_detail::reject(response, frame.intent, frame.checksum, Result::invalid, -1);
		reply(fd, farm_result, response);
		return true;
	}
	try {
		commit_farm(fd, frame.intent, frame.checksum, frame.query != 0, response, authorize);
	} catch (...) {
		farm_detail::reject(response, frame.intent, frame.checksum, Result::retry, -1);
	}
	reply(fd, farm_result, response);
	return true;
}

} // namespace cz_char
