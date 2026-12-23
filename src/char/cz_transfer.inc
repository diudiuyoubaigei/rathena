// Copyright (c) rAthena Dev Teams - Licensed under GNU GPL
// This file is included inside cz_char. The caller holds the account and character
// locks. Never apply a paged directory, or a map packet, as a full SQL inventory.
struct Transfer {
	Movement action{};
	std::vector<MoveLine> lines;
};
inline bool decode_transfer(Reader& r, Transfer& t) {
	auto& a = t.action;
	if (!r.get(a) || a.pack_version == UINT64_MAX || !a.count || a.count > batch_limit || a.storage >= slots) return false;
	if (a.action == Action::take) {
		if (a.count != 1 || a.storage_version == UINT64_MAX || a.digest == Digest{} || !a.capacity) return false;
	} else if (a.action != Action::deposit || a.storage || a.storage_version || a.digest != Digest{} || a.unit_weight) return false;
	t.lines.resize(a.count);
	std::array<bool,MAX_INVENTORY> used{};
	for (auto& line : t.lines) {
		if (!r.get(line) || line.index >= MAX_INVENTORY || used[line.index] || !line.amount || !line.maximum || line.maximum > MAX_AMOUNT ||
			line.source.amount <= 0 || line.source.amount > MAX_AMOUNT || line.amount > line.source.amount || !line.source.nameid) return false;
		used[line.index] = true;
		if (a.action == Action::deposit) {
			if (!plain_material(line.source) || line.pack_before != line.source.amount) return false;
		} else {
			const auto& s = line.source;
			if (s.id <= 0 || s.bound < BOUND_NONE || s.bound > BOUND_ACCOUNT || s.expire_time || s.equip || s.equipSwitch || s.favorite ||
				s.identify < 0 || s.identify > 1 || (s.unique_id && (s.amount != 1 || line.pack_before || line.maximum != 1)) ||
				uint32(line.pack_before)+line.amount > line.maximum || uint64(a.weight)+uint64(a.unit_weight)*line.amount > a.capacity) return false;
		}
	}
	return r.done();
}

namespace transfer_detail {
using cz_directory::detail::read;
using RowReader = cz_directory::detail::Reader;
using Rows = std::vector<item>;
struct Warehouse {
	uint16 count{};
	Rows matches;
};
// Fetch all inventory rows, but only matching storage stacks and the actual slot
// count for each target. No 16-warehouse inventory is sent to (or cached on) map.
inline bool pack_rows(const Key& k, Rows& rows) {
	return read(sql_handle,Sql_Query(sql_handle,"SELECT %s,s.favorite,s.equip_switch FROM `%s` s "
		"WHERE s.char_id=%u ORDER BY s.id LIMIT 601 FOR UPDATE",cz_directory::detail::fields,schema_config.inventory_db,k.cid),
		0,MAX_INVENTORY,[&](RowReader& r) {
			item entry{};
			if (!cz_directory::detail::instance(r,entry)) return false;
			entry.favorite = r.get<char>();
			entry.equipSwitch = r.get<uint32>();
			rows.push_back(entry);
			return true;
		});
}
inline bool adjust(const char* table, const char* owner_field, uint32 owner, const item& old, int32 delta) {
	const int32 after = int32(old.amount) + delta;
	if (!delta || old.id < 1 || after < 0 || after > MAX_AMOUNT) return false;
	if (!after) return changed(Sql_Query(sql_handle,"DELETE FROM `%s` WHERE `%s`=%u AND id=%d AND nameid=%u AND amount=%d LIMIT 1",
		table,owner_field,owner,old.id,old.nameid,old.amount));
	return changed(Sql_Query(sql_handle,"UPDATE `%s` SET amount=%d WHERE `%s`=%u AND id=%d AND nameid=%u AND amount=%d LIMIT 1",
		table,after,owner_field,owner,old.id,old.nameid,old.amount));
}
// A unique piece must be unambiguous across physical holdings. Global UID absence
// or conflict is not an invitation to assign a new serial or select by item name.
inline bool unique_source(uint64 uid) {
	if (!uid) return true;
	std::string query = "SELECT ";
	auto add = [&](const char* table) {
		if (query.size() > 7) query += '+';
		query += "(SELECT COUNT(*) FROM `" + std::string(table) + "` WHERE unique_id=" + std::to_string(uid) + ')';
	};
	add(schema_config.inventory_db);
	add(schema_config.cart_db);
	add(schema_config.guild_storage_db);
	add(schema_config.mail_attachment_db);
	for (const auto* name : cz_directory::detail::tables) add(name);
	return read(sql_handle,Sql_QueryStr(sql_handle,query.c_str()),1,1,[](RowReader& r) { return r.get<uint64>() == 1; });
}
inline Result take(const Key& k, const Transfer& t, const Rows& bag, uint16& touched) {
	const auto& a = t.action;
	const auto& line = t.lines.front();
	const auto* table = cz_directory::detail::tables[a.storage];
	item source{};
	Digest actual{};
	if (!read(sql_handle,Sql_Query(sql_handle,"SELECT %s,%s FROM `%s` s WHERE s.account_id=%u AND s.id=%d FOR UPDATE",
		cz_directory::detail::fields,cz_directory::detail::hash_sql.c_str(),table,k.aid,line.source.id),0,1,
		[&](RowReader& r) { return cz_directory::detail::instance(r,source) && r.digest(actual); })) return Result::retry;
	if (!source.id || a.digest != actual || !equivalent(source,line.source)) return Result::changed;
	if (!unique_source(source.unique_id)) return Result::denied;
	const item* target = nullptr;
	for (const auto& row : bag) {
		if (!same_stack(source,row)) continue;
		if (target || !line.pack_before || row.amount != line.pack_before || row.equipSwitch || row.equip || row.favorite || row.unique_id) return Result::changed;
		target = &row;
	}
	if (line.pack_before && !target) return Result::changed;
	if (!target && bag.size() >= MAX_INVENTORY) return Result::full;
	if (target) {
		if (!adjust(schema_config.inventory_db,"char_id",k.cid,*target,line.amount)) return Result::retry;
	} else {
		// Copy every attribute from the locked physical source, excluding its table-local id.
		std::string columns = cz_directory::detail::fields;
		columns.erase(0,5); // skip s.id,
		for (size_t p = 0; (p=columns.find("s.",p)) != std::string::npos;) columns.erase(p,2);
		std::string values = std::string(cz_directory::detail::fields).substr(5);
		values.replace(values.find("s.amount"),8,std::to_string(line.amount));
		if (!changed(Sql_Query(sql_handle,"INSERT INTO `%s` (char_id,%s) SELECT %u,%s FROM `%s` s "
			"WHERE s.account_id=%u AND s.id=%d AND s.amount=%d",schema_config.inventory_db,columns.c_str(),k.cid,values.c_str(),
			table,k.aid,source.id,source.amount))) return Result::retry;
		const auto id = Sql_LastInsertId(sql_handle);
		if (!id || id > INT32_MAX) return Result::invalid;
	}
	if (!adjust(table,"account_id",k.aid,source,-int32(line.amount))) return Result::retry;
	touched = uint16(1u << a.storage);
	return Result::committed;
}

inline Result deposit(const Key& k, const Transfer& t, const Rows& bag, uint16& touched) {
	std::string ids;
	std::array<bool,MAX_INVENTORY> used{};
	std::vector<size_t> sources;
	for (const auto& line : t.lines) {
		size_t index = 0;
		// UI slot numbers do not survive SQL insertion/reordering. Match an unused
		// neutral, fully identical stack (including its original quantity) only.
		while (index < bag.size() && (used[index] || !equivalent(bag[index],line.source))) ++index;
		if (index == bag.size() || !plain_material(bag[index])) return Result::changed;
		used[index] = true;
		sources.push_back(index);
		if (!ids.empty()) ids += ',';
		ids += std::to_string(line.source.nameid);
	}
	std::array<Warehouse,slots> stores{};
	for (uint8 n=0; n<slots; ++n) {
		auto& store = stores[n];
		const auto* table = cz_directory::detail::tables[n];
		if (!read(sql_handle,Sql_Query(sql_handle,"SELECT COUNT(*) FROM `%s` WHERE account_id=%u FOR UPDATE",table,k.aid),1,1,
			[&](RowReader& r) { store.count = r.get<uint16>(); return store.count <= MAX_STORAGE; })) return Result::retry;
		if (!store.count) continue;
		if (!read(sql_handle,Sql_Query(sql_handle,"SELECT %s FROM `%s` s WHERE s.account_id=%u AND s.nameid IN (%s) "
			"ORDER BY s.id LIMIT 601 FOR UPDATE",cz_directory::detail::fields,table,k.aid,ids.c_str()),0,store.count,
			[&](RowReader& r) {
				item it{};
				if (!cz_directory::detail::instance(r,it)) return false;
				if (plain_material(it)) store.matches.push_back(it);
				return true;
			})) return Result::retry;
	}
	for (size_t i=0; i<sources.size(); ++i) {
		const auto& line = t.lines[i];
		const auto& from = bag[sources[i]];
		uint32 left = line.amount;
		// Fill compatible existing stacks in every warehouse before consuming any
		// empty slot. A partial allocation is never committed on its own.
		for (int pass=0; pass<2 && left; ++pass) for (uint8 n=0; n<slots && left; ++n) {
			auto& store = stores[n];
			const auto* table = cz_directory::detail::tables[n];
			bool existing = false;
			for (auto& row : store.matches) {
				if (!same_stack(row,from)) continue;
				existing = true;
				if (pass || !left || row.amount >= line.maximum) continue;
				const uint32 add = std::min<uint32>(left,line.maximum-row.amount);
				if (!adjust(table,"account_id",k.aid,row,add)) return Result::retry;
				row.amount += add;
				left -= add;
				touched |= uint16(1u << n);
			}
			if (!pass || existing || store.count >= MAX_STORAGE) continue;
			const uint32 add = std::min<uint32>(left,line.maximum);
			if (!changed(Sql_Query(sql_handle,"INSERT INTO `%s` (account_id,nameid,amount,identify) VALUES(%u,%u,%u,1)",
				table,k.aid,from.nameid,add))) return Result::retry;
			const auto id = Sql_LastInsertId(sql_handle);
			if (!id || id > INT32_MAX) return Result::invalid;
			item dest = from;
			dest.id = static_cast<int32>(id);
			dest.amount = static_cast<int16>(add);
			store.matches.push_back(dest);
			++store.count;
			left -= add;
			touched |= uint16(1u << n);
		}
		if (left) return Result::full;
		if (!adjust(schema_config.inventory_db,"char_id",k.cid,from,-int32(line.amount))) return Result::retry;
	}
	return Result::committed;
}
} // namespace transfer_detail

inline Result transfer(const Key& k, const Transfer& t, Receipt& ack) {
	if (Sql_Query(sql_handle,"SELECT allow_sessions,allow_directory,allow_transfer FROM cz_checkpoint_gate WHERE schema_rev=%u LOCK IN SHARE MODE",schema) != SQL_SUCCESS || !one()) return Result::retry;
	for (size_t i=0; i<3; ++i) {
		uint8 gate{};
		if (!column(i,gate) || gate != 1) return Result::unavailable;
	}
	const Container inv{TABLE_INVENTORY,0,t.action.pack_version};
	uint64 v;
	Versions versions{};
	if (!lock_container(k,inv,v) || !cz_directory::detail::lock_versions(sql_handle,k.aid,versions)) return Result::retry;
	if (v != inv.version) return Result::stale;
	if (t.action.action == Action::take && versions[t.action.storage] != t.action.storage_version) return Result::changed;
	transfer_detail::Rows bag;
	if (!transfer_detail::pack_rows(k,bag)) return Result::retry;
	uint16 touched = 0;
	const auto result = t.action.action == Action::take ? transfer_detail::take(k,t,bag,touched) : transfer_detail::deposit(k,t,bag,touched);
	if (result != Result::committed) return result;
	if (!touched || !bump(k,inv)) return Result::retry;
	for (uint8 n=0; n<slots; ++n) {
		if (!(touched & (1u << n))) continue;
		if (!bump(k,{TABLE_STORAGE,n,versions[n]}) || !cz_directory::refresh(sql_handle,k.aid,n,versions[n]+1)) return Result::retry;
	}
	ack.touched = touched;
	return Result::committed;
}
