// Copyright (c) rAthena Dev Teams - Licensed under GNU GPL
#pragma once

#include <array>
#include <charconv>
#include <climits>
#include <cstring>
#include <string>
#include <utility>
#include <vector>
#include <common/cz_checkpoint.hpp>
#include <common/sql.hpp>

namespace cz_directory {
using cz_save::Result;
using Versions = std::array<uint64, cz_save::slots>;
using Digest = std::array<uint8, 32>;
inline constexpr uint16 max_candidates = 128, page_size = 50;
inline constexpr int16 any_bound = -1;

// Server-side keyset cursor. A zero-initialised cursor starts a new search.
struct Cursor {
	Versions versions{};
	uint64 filter{};
	uint32 account_id{}, row_id{};
	uint8 storage_id{};
};
struct Query {
	std::vector<t_itemid> candidates; // Empty means browse all; never pass unresolved name text.
	int16 bound = any_bound;
	uint16 limit = page_size;
	Cursor after{};
};
struct Row {
	uint8 storage_id{};
	uint64 version{};
	Digest digest{};
	item data{}; // data.id is the SQL row, not a UI slot. Keep unique_id as uint64 on the server.
};
struct Page {
	std::vector<Row> rows;
	Cursor next{};
	uint32 total{}; // All matching units, independent of which 50 instances are visible.
	bool more{};
};

namespace detail {
static_assert(cz_save::slots == 16 && MAX_STORAGE == 600 && MAX_SLOTS == 4 && MAX_ITEM_RDM_OPT == 5);
static_assert(MAX_AMOUNT == 30000 && BOUND_MAX == 5, "Update cz_directory.sql constraints");
inline constexpr const char* tables[] = {
	"storage", "cz_storage_01", "cz_storage_02", "cz_storage_03", "cz_storage_04", "cz_storage_05",
	"cz_storage_06", "cz_storage_07", "cz_storage_08", "cz_storage_09", "cz_storage_10", "cz_storage_11",
	"cz_storage_12", "cz_storage_13", "cz_storage_14", "cz_storage_15"
};
static_assert(sizeof(tables) / sizeof(*tables) == cz_save::slots);

// Canonical, delimited decimal fields (including signed option triples). Hash the actual
// persisted row, never a padded struct, a map slot or a nameid/UID approximation.
inline constexpr char fields[] =
	"s.id,s.nameid,s.amount,s.equip,s.identify,s.refine,s.attribute,s.expire_time,s.bound,s.unique_id,s.enchantgrade,"
	"s.card0,s.card1,s.card2,s.card3,s.option_id0,s.option_val0,s.option_parm0,s.option_id1,s.option_val1,s.option_parm1,"
	"s.option_id2,s.option_val2,s.option_parm2,s.option_id3,s.option_val3,s.option_parm3,s.option_id4,s.option_val4,s.option_parm4";
inline const std::string hash_sql = std::string("UNHEX(SHA2(CONCAT_WS(':',s.account_id,") + fields + "),256))";

struct Reader {
	Sql* db;
	size_t col{};
	bool valid = true;
	template<class T> T get() {
		char* p = nullptr;
		size_t n = 0;
		T v{};
		if (!valid || Sql_GetData(db,col++,&p,&n) != SQL_SUCCESS || !p || !n) {
			valid = false;
			return {};
		}
		const auto r = std::from_chars(p,p+n,v);
		valid = r.ec == std::errc{} && r.ptr == p+n;
		return v;
	}
	bool digest(Digest& out) {
		char* p = nullptr;
		size_t n = 0;
		if (Sql_GetData(db,col++,&p,&n) != SQL_SUCCESS || !p || n != out.size()) return false;
		std::memcpy(out.data(),p,n);
		return true;
	}
};

template<class F> inline bool read(Sql* db, int32 status, size_t min_rows, size_t max_rows, F parse) {
	struct Cleanup { Sql* db; ~Cleanup() { Sql_FreeResult(db); } } cleanup{db};
	if (status != SQL_SUCCESS) return false;
	const auto n = Sql_NumRows(db);
	if (n < min_rows || n > max_rows) return false;
	for (uint64 i = 0; i < n; ++i) {
		if (Sql_NextRow(db) != SQL_SUCCESS) return false;
		Reader r{db};
		if (!parse(r) || !r.valid || r.col != Sql_NumColumns(db)) return false;
	}
	return Sql_NextRow(db) == SQL_NO_DATA;
}

inline bool instance(Reader& r, item& i) {
	i.id = r.get<int32>();
	i.nameid = r.get<t_itemid>();
	i.amount = r.get<int16>();
	i.equip = r.get<uint32>();
	i.identify = r.get<char>();
	i.refine = r.get<char>();
	i.attribute = r.get<char>();
	i.expire_time = r.get<uint32>();
	i.bound = r.get<char>();
	i.unique_id = r.get<uint64>();
	i.enchantgrade = r.get<uint8>();
	for (int j = 0; j < MAX_SLOTS; ++j) i.card[j] = r.get<t_itemid>();
	for (int j = 0; j < MAX_ITEM_RDM_OPT; ++j) {
		i.option[j].id = r.get<int16>();
		i.option[j].value = r.get<int16>();
		i.option[j].param = static_cast<char>(r.get<int8>());
	}
	return r.valid && i.id > 0 && i.nameid && i.amount > 0 && i.amount <= MAX_AMOUNT && i.bound >= 0 && i.bound < BOUND_MAX;
}

// The account fence is already locked. Materialise absent revision-zero containers
// in the same order as checkpoint saves, then read every actual locked revision.
inline bool lock_versions(Sql* db, uint32 aid, Versions& versions) {
	std::string insert = "INSERT INTO cz_checkpoint_container(account_id,owner_id,kind,storage_id) VALUES ";
	const auto owner = std::to_string(aid);
	for (uint8 i = 0; i < cz_save::slots; ++i) {
		if (i) insert += ',';
		insert += '(' + owner + ',' + owner + ',' + std::to_string(TABLE_STORAGE) + ',' + std::to_string(i) + ')';
	}
	insert += " ON DUPLICATE KEY UPDATE revision=revision";
	if (Sql_QueryStr(db,insert.c_str()) != SQL_SUCCESS) return false;
	size_t i = 0;
	return read(db,Sql_Query(db,"SELECT storage_id,revision FROM cz_checkpoint_container WHERE account_id=%u "
		"AND owner_id=%u AND kind=%u ORDER BY storage_id LIMIT 17 FOR UPDATE",aid,aid,unsigned(TABLE_STORAGE)),
		versions.size(),versions.size(),[&](Reader& r) {
			if (r.get<uint8>() != i) return false;
			versions[i] = r.get<uint64>();
			return versions[i++] != UINT64_MAX;
		});
}
} // namespace detail

// Both entry points run inside the caller's pinned transaction. On false, non-success
// or exception roll it back. Publish results only after the outer COMMIT succeeds.
// Call refresh after the inventory diff and revision bump, under account + container locks.
inline bool refresh(Sql* db, uint32 aid, uint8 storage_id, uint64 version) {
	using namespace detail;
	if (!db || !aid || storage_id >= cz_save::slots || version == UINT64_MAX) return false;
	const unsigned sid = storage_id;
	if (!read(db,Sql_Query(db,"SELECT revision FROM cz_checkpoint_container WHERE account_id=%u AND owner_id=%u "
		"AND kind=%u AND storage_id=%u FOR UPDATE",aid,aid,unsigned(TABLE_STORAGE),sid),1,1,
		[&](Reader& r) { return r.get<uint64>() == version; })) return false;

	// Bound the source before replacing anything. Do not silently filter bad/overflow rows.
	unsigned count = 0;
	if (!read(db,Sql_Query(db,"SELECT (s.id BETWEEN 1 AND %d AND s.nameid>0 AND s.amount BETWEEN 1 AND %d "
		"AND s.bound<%d AND s.identify<=%d AND s.refine<=%d AND s.attribute<=%d AND s.enchantgrade<=%d) "
		"FROM `%s` s WHERE s.account_id=%u ORDER BY s.id LIMIT 601 FOR UPDATE",
		INT32_MAX,MAX_AMOUNT,int(BOUND_MAX),CHAR_MAX,CHAR_MAX,CHAR_MAX,INT8_MAX,tables[sid],aid),0,MAX_STORAGE,
		[&](Reader& r) { ++count; return r.get<uint8>() == 1; })) return false;
	if (Sql_Query(db,"DELETE FROM cz_directory WHERE account_id=%u AND storage_id=%u",aid,sid) != SQL_SUCCESS ||
		Sql_Query(db,"INSERT INTO cz_directory(account_id,storage_id,version,row_id,nameid,amount,bound,instance_digest) "
			"SELECT s.account_id,%u,%" PRIu64 ",s.id,s.nameid,s.amount,s.bound,%s FROM `%s` s "
			"WHERE s.account_id=%u ORDER BY s.id LIMIT 601",sid,version,hash_sql.c_str(),tables[sid],aid) != SQL_SUCCESS ||
		Sql_NumRowsAffected(db) != count) return false;
	// A no-op rebuild may legitimately report zero affected rows on the marker upsert.
	return Sql_Query(db,"INSERT INTO cz_directory_state(account_id,storage_id,version,row_count) VALUES(%u,%u,%" PRIu64 ",%u) "
		"ON DUPLICATE KEY UPDATE version=VALUES(version),row_count=VALUES(row_count)",aid,sid,version,count) == SQL_SUCCESS;
}

// Authenticate the account/character and lock their fence first, as for read_storage.
// No character assets are read here. 'committed' means the page is staged, not sent.
inline Result search(Sql* db, uint32 aid, const Query& query, Page& out) {
	using namespace detail;
	const auto after = query.after;
	out = {};
	if (!db || !aid || !query.limit || query.limit > page_size || query.candidates.size() > max_candidates ||
		query.bound < any_bound || query.bound >= BOUND_MAX || after.storage_id >= cz_save::slots || after.row_id > INT32_MAX)
		return Result::invalid;
	std::string where;
	if (query.bound != any_bound) where = " AND d.bound=" + std::to_string(query.bound);
	// This tag detects changed filters, not authentication. The account always comes from the fence.
	uint64 filter = UINT64_C(14695981039346656037) ^ uint64(query.bound + 2);
	for (size_t i = 0; i < query.candidates.size(); ++i) {
		const auto id = query.candidates[i];
		if (!id) return Result::invalid;
		where += i ? "," : " AND d.nameid IN (";
		where += std::to_string(id);
		filter = (filter * UINT64_C(1099511628211)) ^ id;
	}
	if (!query.candidates.empty()) where += ')';
	if (!after.row_id && (after.account_id || after.filter || after.storage_id || after.versions != Versions{})) return Result::invalid;
	if (after.row_id && (after.account_id != aid || after.filter != filter)) return Result::stale;

	uint8 enabled{};
	if (!read(db,Sql_Query(db,"SELECT allow_directory FROM cz_checkpoint_gate WHERE schema_rev=%u",unsigned(cz_save::schema)),
		1,1,[&](Reader& r) { enabled = r.get<uint8>(); return enabled <= 1; })) return Result::retry;
	if (!enabled) return Result::unavailable;
	Versions versions{};
	if (!lock_versions(db,aid,versions)) return Result::retry;
	if (after.row_id && after.versions != versions) return Result::stale;

	// A missing/stale marker or missing index rows are not evidence of an empty warehouse.
	std::array<bool,cz_save::slots> ready{}, empty{};
	if (!read(db,Sql_Query(db,"SELECT m.storage_id,m.version,m.row_count,COUNT(d.row_id),COUNT(IF(d.version=m.version,1,NULL)) "
		"FROM cz_directory_state m LEFT JOIN cz_directory d ON d.account_id=m.account_id AND d.storage_id=m.storage_id "
		"WHERE m.account_id=%u GROUP BY m.storage_id,m.version,m.row_count ORDER BY m.storage_id LIMIT 17 FOR UPDATE",aid),
		0,ready.size(),[&](Reader& r) {
			const auto sid = r.get<uint8>();
			if (sid >= ready.size()) return false;
			const auto version = r.get<uint64>();
			const auto expected = r.get<uint16>();
			const auto actual = r.get<uint64>();
			const auto current = r.get<uint64>();
			ready[sid] = version == versions[sid] && expected <= MAX_STORAGE && actual == expected && current == expected;
			empty[sid] = ready[sid] && !expected;
			return true;
		})) return Result::retry;
	for (uint8 sid = 0; sid < cz_save::slots; ++sid)
		if (!ready[sid] && !refresh(db,aid,sid,versions[sid])) return Result::retry;

	// Hydrate from the authoritative table only for the current page. LEFT JOIN makes
	// missing or mismatched source rows an error instead of hiding a broken index.
	Page page;
	if (!read(db,Sql_Query(db,"SELECT COALESCE(SUM(d.amount),0) FROM cz_directory d "
		"JOIN cz_directory_state m ON m.account_id=d.account_id AND m.storage_id=d.storage_id AND m.version=d.version "
		"WHERE d.account_id=%u%s",aid,where.c_str()),1,1,[&](Reader& r) {
			page.total = r.get<uint32>();
			return page.total <= uint32(MAX_AMOUNT) * MAX_STORAGE * cz_save::slots;
		})) return Result::retry;
	page.rows.reserve(query.limit);
	for (unsigned sid = after.storage_id; sid < cz_save::slots && !page.more; ++sid) {
		if (empty[sid]) continue;
		const unsigned limit = unsigned(query.limit) + 1 - unsigned(page.rows.size());
		const uint32 last = sid == after.storage_id ? after.row_id : 0;
		if (!read(db,Sql_Query(db,"SELECT %s,d.instance_digest,(d.instance_digest=%s AND d.nameid=s.nameid "
			"AND d.amount=s.amount AND d.bound=s.bound) FROM cz_directory d LEFT JOIN `%s` s "
			"ON s.account_id=d.account_id AND s.id=d.row_id WHERE d.account_id=%u AND d.storage_id=%u "
			"AND d.version=%" PRIu64 " AND d.row_id>%u%s ORDER BY d.row_id LIMIT %u FOR UPDATE",
			fields,hash_sql.c_str(),tables[sid],aid,sid,versions[sid],last,where.c_str(),limit),0,limit,[&](Reader& r) {
				Row row{};
				row.storage_id = static_cast<uint8>(sid);
				row.version = versions[sid];
				if (!instance(r,row.data) || !r.digest(row.digest) || r.get<uint8>() != 1) return false;
				if (page.rows.size() == query.limit) page.more = true;
				else page.rows.push_back(row);
				return true;
			})) return Result::retry;
	}
	if (page.more) {
		const auto& last = page.rows.back();
		page.next = {versions,filter,aid,static_cast<uint32>(last.data.id),last.storage_id};
	}
	out = std::move(page);
	return Result::committed;
}
} // namespace cz_directory
