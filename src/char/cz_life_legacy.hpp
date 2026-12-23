// Copyright (c) rAthena Dev Teams - Licensed under GNU GPL
#pragma once
#include "char.hpp"
#include "cz_directory.hpp"
#include "cz_life.hpp"

namespace cz_life::legacy {
using Values = std::array<int64,9>;
struct Snapshot {
	Values raw{}, saved{};
	uint32 owner{};
	uint8 state{};
	bool exists{};
	bool matches(const Tx& tx) const {
		return exists && owner == tx.account_id && raw == saved && state == 1;
	}
};
// Lock all nine original values (including signed corrupt values) in a single
// read. Missing keys mean zero. Never clear or rewrite a legacy registry key.
inline bool read(const Tx& tx, Snapshot& s) {
	using cz_directory::detail::Reader;
	constexpr auto names = "'cz_farm1','cz_farm1_t','cz_farm1_w','cz_farm2','cz_farm2_t','cz_farm2_w',"
		"'cz_farm3','cz_farm3_t','cz_farm3_w'";
	uint16 seen = 0;
	if (!cz_directory::detail::read(tx.sql,Sql_Query(tx.sql,
		"SELECT FIELD(`key`,%s),`value` FROM `%s` WHERE char_id=%u AND `index`=0 "
		"AND `key` IN (%s) ORDER BY `key` FOR UPDATE",names,schema_config.char_reg_num_table,tx.char_id,names),
		0,9,[&](Reader& r) {
			const auto n = r.get<uint32>();
			if (!n || n > 9 || (seen & (1u<<n))) return false;
			seen |= 1u<<n;
			s.raw[n-1] = r.get<int64>();
			return true;
		})) return false;
	return cz_directory::detail::read(tx.sql,Sql_Query(tx.sql,
		"SELECT account_id,migration_state,crop_1,started_1,watered_1,crop_2,started_2,watered_2,"
		"crop_3,started_3,watered_3 FROM cz_life_farm_legacy WHERE char_id=%u FOR UPDATE",tx.char_id),
		0,1,[&](Reader& r) {
			s.exists = true;
			s.owner = r.get<uint32>();
			s.state = r.get<uint8>();
			for (auto& v : s.saved) v = r.get<int64>();
			return true;
		});
}
inline bool valid(const Values& v, uint64 now) {
	for (size_t i=0; i<v.size(); i+=3) {
		if (!v[i]) continue; // Old harvest/uproot left stale time/water behind.
		if (v[i] < 1 || uint64(v[i]) > std::size(rules::crops) || v[i+1] <= 0 ||
			uint64(v[i+1]) > now || v[i+2] < 0 || v[i+2] > 1) return false;
	}
	return true;
}
// Only status may bootstrap a character. Check ALL slots before drawing or
// inserting any round. A blocked audit snapshot is the only permitted refusal
// write; the caller must roll back on any SQL failure, including the last slot.
inline Code migrate(const Tx& tx, bool bootstrap) {
	Snapshot s;
	if (!read(tx,s)) return Code::error;
	if (s.exists && (s.owner != tx.account_id || s.state > 1)) return Code::legacy;
	if (s.matches(tx)) return Code::ok;
	if (!bootstrap && (!s.exists || !s.state)) return Code::legacy;
	State time;
	if (!detail::clock(time)) return Code::error;
	const auto& v = s.raw;
	bool blocked = (s.exists && s.saved != v) || !valid(v,time.now);
	if (!blocked) {
		if (!detail::query(tx.sql,"SELECT round_no FROM cz_life_round WHERE char_id=%u AND source_id=1 LIMIT 1 FOR UPDATE",tx.char_id)) return Code::error;
		blocked = Sql_NumRows(tx.sql) != 0; // a missing marker cannot re-import history
		Sql_FreeResult(tx.sql);
	}
	if (!s.exists && !detail::change(tx.sql,
		"INSERT INTO cz_life_farm_legacy(char_id,account_id,crop_1,started_1,watered_1,crop_2,started_2,watered_2,"
		"crop_3,started_3,watered_3,snapshot_at) VALUES(%u,%u,%" PRId64 ",%" PRId64 ",%" PRId64
		",%" PRId64 ",%" PRId64 ",%" PRId64 ",%" PRId64 ",%" PRId64 ",%" PRId64 ",%" PRIu64 ")",
		tx.char_id,tx.account_id,v[0],v[1],v[2],v[3],v[4],v[5],v[6],v[7],v[8],time.now)) return Code::error;
	if (!blocked) {
		for (uint32 i=0; i<3; ++i) {
			const auto choice = static_cast<uint32>(v[i*3]);
			if (!choice) continue;
			const Key key{Source::farm,i+1,1};
			const auto reward = detail::draw(Source::farm,choice,0,0);
			if (!detail::save(tx,key,choice,uint64(v[i*3+1]),rules::crops[choice-1].hours*3600,0,0,reward)) return Code::error;
			if (v[i*3+2] && !detail::change(tx.sql,"UPDATE cz_life_round SET watered=1 WHERE account_id=%u "
				"AND char_id=%u AND source_id=1 AND slot_id=%u AND round_no=1 AND phase=1 AND watered=0",
				tx.account_id,tx.char_id,i+1)) return Code::error;
		}
	}
	if (!detail::change(tx.sql,"UPDATE cz_life_farm_legacy SET migration_state=%u WHERE char_id=%u "
		"AND account_id=%u AND migration_state=%u",blocked ? 2u : 1u,tx.char_id,tx.account_id,unsigned(s.state))) return Code::error;
	return blocked ? Code::legacy : Code::ok;
}
} // namespace cz_life::legacy
