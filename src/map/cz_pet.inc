// Copyright (c) rAthena Dev Teams - Licensed under GNU GPL
// Included in cz_map. A pet on an expedition leaves the bag or warehouse as an egg and waits in
// cz_petexp_egg[], so the item and the variables always land in the same checkpoint. The pet's own
// row (name, intimacy, hunger, accessory) is not touched while it is away.
enum Kept : uint32 { kept_item, kept_pet, kept_card, kept_bound, kept_walked, kept_fields };

static int64 kept_var(uint32 field) {
	return reference_uid(add_str("cz_petexp_egg"),field);
}
static int32 egg_pet(const item& it) {
	if (!it.nameid || it.amount != 1 || it.card[0] != CARD0_PET || it.expire_time || itemdb_type(it.nameid) != IT_PETEGG) return 0;
	return static_cast<int32>(MakeDWord(it.card[1],it.card[2]));
}
static void keep_egg(map_session_data& sd, const item& egg, bool walked) {
	const int64 fields[kept_fields] = {egg.nameid,egg_pet(egg),egg.card[3],egg.bound,walked};
	for (uint32 i = 0; i < kept_fields; ++i) pc_setregistry(&sd,kept_var(i),fields[i]);
}
static bool pet_ready(const map_session_data& sd) {
	const auto& state = sd.checkpoint;
	if (state.pet_fetch && DIFF_TICK(gettick(),state.pet_fetch_tick) <= pet_fetch_ms) return false;
	return state.initialised() && !state.busy() && sd.vars_ok && !sd.state.storage_flag && !sd.state.trading &&
		!sd.state.vending && !sd.state.buyingstore && !sd.state.prevend && !sd.state.mail_writing && !sd.mail.pending_slots;
}

// Every pet that can be sent: the one at the player's side, then eggs in the bag, the warehouse and
// the numbered warehouses, which are only known to the database until they are opened.
std::vector<std::pair<int32,uint8>> pet_list(map_session_data& sd) {
	std::vector<std::pair<int32,uint8>> found;
	if (!sd.checkpoint.initialised()) return found;
	if (sd.pd && sd.status.pet_id > 0) found.emplace_back(sd.status.pet_id,pet_walking);
	// The egg of a pet that is out stays in the bag, hidden
	for (const auto& it : sd.inventory.u.items_inventory)
		if (const int32 id = egg_pet(it); id && id != sd.status.pet_id) found.emplace_back(id,pet_bag);
	for (const auto& it : sd.storage.u.items_storage)
		if (const int32 id = egg_pet(it)) found.emplace_back(id,pet_warehouse);
	std::string query;
	for (const auto& [id, table] : storage_db) {
		if (!id || id >= cz_save::slots) continue;
		if (!query.empty()) query += " UNION ALL ";
		query += "SELECT " + std::to_string(id) + ",`card1`,`card2` FROM `" + table->table + "` WHERE `account_id`=" +
			std::to_string(sd.status.account_id) + " AND `card0`=" + std::to_string(CARD0_PET) + " AND `expire_time`=0";
	}
	if (query.empty()) return found;
	if (Sql_QueryStr(mmysql_handle,query.c_str()) != SQL_SUCCESS) {
		Sql_ShowDebug(mmysql_handle);
		return found;
	}
	while (Sql_NextRow(mmysql_handle) == SQL_SUCCESS) {
		uint32 value[3]{};
		for (size_t i = 0; i < 3; ++i) {
			char* data = nullptr;
			Sql_GetData(mmysql_handle,i,&data,nullptr);
			if (data) value[i] = static_cast<uint32>(strtoul(data,nullptr,10));
		}
		found.emplace_back(static_cast<int32>(MakeDWord(value[1],value[2])),static_cast<uint8>(pet_warehouse + value[0]));
	}
	Sql_FreeResult(mmysql_handle);
	return found;
}

static bool egg_from_store(map_session_data& sd, s_storage& store, int32 pet_id) {
	for (int32 i = 0; i < MAX_STORAGE; ++i) {
		const item egg = store.u.items_storage[i];
		if (egg_pet(egg) != pet_id) continue;
		if (storage_delitem(&sd,&store,i,1)) return false;
		log_pick_pc(&sd,LOG_TYPE_SCRIPT,-1,&egg);
		keep_egg(sd,egg,false);
		return true;
	}
	return false;
}

// 1: the pet is in custody. 2: its numbered warehouse is being fetched, see pet_fetched(). 0: not possible now.
int32 pet_take(map_session_data& sd, int64 pet_id) {
	if (pet_id <= 0 || !pet_ready(sd) || pc_readregistry(&sd,kept_var(kept_pet))) return 0;
	const auto list = pet_list(sd);
	const auto row = std::find_if(list.begin(),list.end(),[&](const auto& p) { return p.first == pet_id; });
	if (row == list.end()) return 0;
	const int32 id = row->first;
	if (row->second == pet_walking || row->second == pet_bag) {
		const bool walked = row->second == pet_walking;
		if (walked && (sd.pd->pet.intimate <= PET_INTIMATE_NONE || !pet_return_egg(&sd,sd.pd))) return 0;
		const int32 i = pet_egg_search(&sd,id);
		if (i < 0 || !egg_pet(sd.inventory.u.items_inventory[i])) return 0;
		const item egg = sd.inventory.u.items_inventory[i];
		if (pc_delitem(&sd,i,1,0,0,LOG_TYPE_SCRIPT)) return 0;
		keep_egg(sd,egg,walked);
		return 1;
	}
	if (row->second == pet_warehouse) return egg_from_store(sd,sd.storage,id);
	sd.checkpoint.pet_fetch = id;
	sd.checkpoint.pet_fetch_tick = gettick();
	if (storage_premiumStorage_load(&sd,row->second - pet_warehouse,STOR_MODE_ALL)) return 2;
	sd.checkpoint.pet_fetch = 0;
	return 0;
}

// A numbered warehouse arrived. True: it was opened for an expedition, so no window appears.
bool pet_fetched(map_session_data& sd) {
	auto& state = sd.checkpoint;
	const int32 id = state.pet_fetch;
	state.pet_fetch = 0;
	if (!id || DIFF_TICK(gettick(),state.pet_fetch_tick) > pet_fetch_ms) return false;
	if (!pc_readregistry(&sd,kept_var(kept_pet))) egg_from_store(sd,sd.premiumStorage,id);
	return true;
}

// 1: the egg is in the bag. 2: it also hatched again, because it left from the player's side. 0: no room. -1: not possible now.
int32 pet_back(map_session_data& sd) {
	const int32 id = static_cast<int32>(pc_readregistry(&sd,kept_var(kept_pet)));
	if (!id || !pet_ready(sd)) return -1;
	item egg{};
	egg.nameid = static_cast<t_itemid>(pc_readregistry(&sd,kept_var(kept_item)));
	egg.identify = 1;
	egg.card[0] = CARD0_PET;
	egg.card[1] = GetWord(id,0);
	egg.card[2] = GetWord(id,1);
	egg.card[3] = static_cast<t_itemid>(pc_readregistry(&sd,kept_var(kept_card)));
	egg.bound = static_cast<char>(pc_readregistry(&sd,kept_var(kept_bound)));
	const bool walked = pc_readregistry(&sd,kept_var(kept_walked)) != 0;
	if (pc_additem(&sd,&egg,1,LOG_TYPE_SCRIPT) != ADDITEM_SUCCESS) return 0;
	for (uint32 i = 0; i < kept_fields; ++i) pc_setregistry(&sd,kept_var(i),0);
	if (!walked || sd.status.pet_id > 0) return 1;
	intif_request_petdata(sd.status.account_id,sd.status.char_id,id);
	return 2;
}
