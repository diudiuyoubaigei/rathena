// Copyright (c) rAthena Dev Teams - Licensed under GNU GPL
// Included inside cz_map before the counter: which goods the market takes, how they are
// shown to the NPC, and the one plan that every movement in or out of the bag must pass.
constexpr int32 list_rows = 10;

// 1 gear, 2 card, 3 consumable, 4 material
static uint8 shelf(const item_data& data) {
	switch (data.type) {
		case IT_WEAPON: case IT_ARMOR: case IT_SHADOWGEAR: case IT_PETARMOR: return 1;
		case IT_CARD: return 2;
		case IT_HEALING: case IT_USABLE: case IT_DELAYCONSUME: case IT_CASH: case IT_AMMO: return 3;
		default: return 4;
	}
}
static bool stacks(const item_data& data, const item& it) {
	return itemdb_isstackable2(&data) && !data.flag.guid && !it.unique_id;
}
static uint16 stack_limit(const item_data& data) {
	return data.stack.inventory ? std::min<uint16>(MAX_AMOUNT,data.stack.amount) : MAX_AMOUNT;
}
// Why a thing cannot be sold: 1 worn, 2 in the switch set, 3 locked, 4 bound, 5 rented, 6 pet egg, 7 no trading.
static uint8 sell_block(const item& it, const item_data& data) {
	if (it.equip) return 1;
	if (it.equipSwitch) return 2;
	if (it.favorite) return 3;
	if (it.bound) return 4;
	if (it.expire_time) return 5;
	if (data.type == IT_PETEGG || it.card[0] == CARD0_PET) return 6;
	return itemdb_cantrade(&it,0,0) && free_item(it) ? 0 : 7;
}
static bool wantable(const item_data& data) {
	const item it = bare(data.nameid);
	return !data.ename.empty() && stacks(data,it) && !sell_block(it,data);
}

// Item names are GBK. Lower-case only the single-byte letters and compare from character
// to character, never from the second half of one.
static std::string folded(std::string s) {
	for (size_t i = 0; i < s.size(); ++i) {
		if (static_cast<uint8>(s[i]) > 0x80) ++i;
		else s[i] = TOLOWER(s[i]);
	}
	return s;
}
static bool name_has(const std::string& name, const std::string& part) {
	const std::string text = folded(name);
	for (size_t i = 0; i + part.size() <= text.size(); i += static_cast<uint8>(text[i]) > 0x80 ? 2 : 1)
		if (!text.compare(i,part.size(),part)) return true;
	return false;
}
static std::string search_text(const char* text) {
	std::string part = folded(text);
	part.erase(0,part.find_first_not_of(' '));
	part.erase(part.find_last_not_of(' ')+1);
	return part;
}
// Items whose name holds the text, best match (shortest name) first; a number is an item id.
static std::vector<t_itemid> find_items(const char* text, bool wanted) {
	std::vector<std::pair<size_t,t_itemid>> found;
	const std::string part = search_text(text);
	if (part.empty()) return {};
	if (part.size() < 10 && part.find_first_not_of("0123456789") == std::string::npos) {
		const auto data = item_db.find(static_cast<t_itemid>(std::stoul(part)));
		if (data && (!wanted || wantable(*data))) return {data->nameid};
	}
	for (const auto& [id, data] : item_db)
		if (name_has(data->ename,part) && (!wanted || wantable(*data))) found.emplace_back(data->ename.size(),id);
	std::sort(found.begin(),found.end());
	std::vector<t_itemid> ids;
	ids.reserve(found.size());
	for (const auto& f : found) ids.push_back(f.second);
	return ids;
}

// .@<what>_name$[] is the line for a list. .@<what>_spec$[] holds the instance for F_CzMarketSpec:
// refine|grade|identified|broken|4 cards|5 times option, value, parameter
static void show_item(script_state& st, const std::string& what, int32 i, const item& it) {
	const auto data = item_db.find(it.nameid);
	std::string name = data ? data->ename : "#" + std::to_string(it.nameid);
	for (size_t at = 0; (at = name.find(':',at)) != std::string::npos; at += 2) name.replace(at,1,"\xa3\xba"); // splits menus
	if (it.refine) name = "+" + std::to_string(it.refine) + " " + name;
	if (data && data->slots) name += "[" + std::to_string(data->slots) + "]";
	std::string spec = std::to_string(it.refine) + "|" + std::to_string(it.enchantgrade) + "|" +
		std::to_string(it.identify) + "|" + std::to_string(it.attribute);
	for (int32 j = 0; j < MAX_SLOTS; ++j) spec += "|" + std::to_string(it.card[j]);
	for (const auto& o : it.option)
		spec += "|" + std::to_string(o.id) + "|" + std::to_string(o.value) + "|" + std::to_string(o.param);
	setd_sub_num(&st,nullptr,(what + "_item").c_str(),i,it.nameid,nullptr);
	setd_sub_str(&st,nullptr,(what + "_name$").c_str(),i,name.c_str(),nullptr);
	setd_sub_str(&st,nullptr,(what + "_spec$").c_str(),i,spec.c_str(),nullptr);
}

// One page of the bag for the seller. Group 0 lists what cannot be sold, with the reason,
// group 5 everything that can be sold and has the text in its name.
int32 market_bag(script_state& st, int64 group, int64 page, const char* text) {
	const auto* sd = map_id2sd(st.rid);
	if (!sd || group < 0 || group > 5 || page < 0 || page > MAX_INVENTORY) return 0;
	const std::string part = search_text(text);
	int32 total[6]{}, rows = 0;
	for (int32 i = 0; i < MAX_INVENTORY; ++i) {
		const auto& it = sd->inventory.u.items_inventory[i];
		const auto data = it.nameid ? item_db.find(it.nameid) : nullptr;
		if (!data) continue;
		const uint8 why = sell_block(it,*data);
		const uint8 g = why ? 0 : group < 5 ? shelf(*data) : !part.empty() && name_has(data->ename,part) ? 5 : 4;
		if (g == group && total[g] >= page*list_rows && rows < list_rows) {
			show_item(st,".@bag",rows,it);
			setd_sub_num(&st,nullptr,".@bag_slot",rows,i,nullptr);
			setd_sub_num(&st,nullptr,".@bag_qty",rows,it.amount,nullptr);
			setd_sub_num(&st,nullptr,".@bag_whole",rows,!stacks(*data,it),nullptr);
			setd_sub_num(&st,nullptr,".@bag_why",rows,why,nullptr);
			++rows;
		}
		++total[g];
	}
	for (int32 i = 0; i < 6; ++i) setd_sub_num(&st,nullptr,".@bag_total",i,total[i],nullptr);
	return rows;
}
// One page of the items a buy request can ask for. .@find_twin[] numbers things of the same name.
int32 market_find(script_state& st, const char* text, int64 page) {
	const auto ids = find_items(text,true);
	setd_sub_num(&st,nullptr,".@find_total",0,static_cast<int64>(ids.size()),nullptr);
	if (page < 0 || page > UINT16_MAX) return 0;
	int32 rows = 0;
	const auto name = [&](size_t i) -> const std::string& { return item_db.find(ids[i])->ename; };
	for (size_t i = static_cast<size_t>(page)*list_rows; i < ids.size() && rows < list_rows; ++i) {
		int32 twins = 0, number = 0;
		for (size_t j = 0; j < ids.size(); ++j) {
			if (name(j) != name(i)) continue;
			++twins;
			if (j <= i) ++number;
		}
		setd_sub_num(&st,nullptr,".@find_twin",rows,twins > 1 ? number : 0,nullptr);
		show_item(st,".@find",rows++,bare(ids[i]));
	}
	return rows;
}

// The biggest loose stack a request can be filled from.
static int16 bare_slot(const map_session_data& sd, t_itemid id) {
	const auto* slots = sd.inventory.u.items_inventory;
	const item want = bare(id);
	int16 best = -1;
	for (int16 i = 0; i < MAX_INVENTORY; ++i)
		if (identical(slots[i],want) && (best < 0 || slots[i].amount > slots[best].amount)) best = i;
	return best;
}
static std::vector<t_itemid> carried(const map_session_data& sd) {
	std::vector<t_itemid> ids;
	for (const auto& it : sd.inventory.u.items_inventory) {
		const auto data = it.nameid ? item_db.find(it.nameid) : nullptr;
		if (data && identical(it,bare(it.nameid)) && wantable(*data)) ids.push_back(it.nameid);
	}
	return ids;
}
// How much of a claim fits right now. why: 1 no room, 2 too heavy, 3 purse full.
static uint32 claim_room(const map_session_data& sd, const cz_desk::Row& r, uint8& why) {
	const uint32 want = r.quantity;
	if (!r.goods.nameid) {
		const uint32 fit = static_cast<uint32>(MAX_ZENY - sd.status.zeny);
		if (fit < want) why = 3;
		return std::min(fit,want);
	}
	const auto data = item_db.find(r.goods.nameid);
	if (!data) return 0;
	const bool stack = stacks(*data,r.goods);
	const auto* slots = sd.inventory.u.items_inventory;
	uint32 fit = 0;
	for (int32 i = 0; i < MAX_INVENTORY; ++i) {
		if (!slots[i].nameid) fit = stack_limit(*data);
		else if (stack && same_stack(slots[i],r.goods)) {
			fit = std::max<int32>(0,stack_limit(*data)-slots[i].amount);
			break;
		}
	}
	if (fit < want) why = 1;
	const uint32 left = sd.max_weight > sd.weight ? sd.max_weight - sd.weight : 0;
	if (data->weight && left/data->weight < std::min(fit,want)) {
		fit = left/data->weight;
		why = 2;
	}
	return stack || fit >= want ? std::min(fit,want) : 0;
}

// Validate the same instance at preview, at confirmation, after the pre-save and on the
// committed successor. 1 = go ahead, otherwise the counter's refusal code. With
// "expected" the bag as it must look afterwards is written there.
static int32 goods_plan(map_session_data& sd, MarketPayout& f, int16& slot, uint64 version, s_storage* expected = nullptr) {
	constexpr int32 changed = -10, no_room = -13, heavy = -14, refused = -15;
	const auto data = item_db.find(f.goods.nameid);
	if (!data) return refused;
	const bool selling = sends_goods(f);
	f.group = shelf(*data);
	f.stacks = stacks(*data,f.goods);
	// Whatever is already in escrow is always handed out; trade rules only guard the deals.
	if (f.trade.kind && (sell_block(f.goods,*data) || (f.trade.kind == 2 && !f.stacks))) return refused;
	if (!changes_pack(f)) return !expected && valid_counter(f) ? 1 : changed;
	if (!f.balance || f.balance > MAX_AMOUNT || !sd.max_weight || sd.status.inventory_slots != MAX_INVENTORY ||
		sd.inventory.lock || sd.inventory.status || sd.inventory.type != TABLE_INVENTORY || sd.inventory.stor_id ||
		sd.inventory.id != sd.status.char_id) return changed;
	const auto* slots = sd.inventory.u.items_inventory;
	if (selling) {
		if (slot < 0 || slot >= MAX_INVENTORY || !identical(slots[slot],f.goods) || slots[slot].amount < static_cast<int32>(f.balance) ||
			(!f.stacks && slots[slot].amount != static_cast<int32>(f.balance))) return changed;
	} else if (pc_inventory_destination(slots,MAX_INVENTORY,f.goods,f.balance,data.get(),slot) != ADDITEM_SUCCESS || slot < 0) return no_room;
	uint64 weight = 0;
	for (int32 i = 0; i < MAX_INVENTORY; ++i) {
		if (!slots[i].nameid) continue;
		const auto def = item_db.find(slots[i].nameid);
		if (!def || slots[i].amount <= 0 || slots[i].amount > MAX_AMOUNT) return changed;
		weight += uint64(def->weight)*slots[i].amount;
	}
	if (weight > UINT32_MAX) return changed;
	if (!selling && weight + uint64(data->weight)*f.balance > sd.max_weight) return heavy;
	f.maximum = stack_limit(*data);
	f.capacity = sd.max_weight;
	f.unit_weight = data->weight;
	f.weight = static_cast<uint32>(weight);
	f.pack_version = version;
	f.before = slots[slot].nameid ? slots[slot].amount : 0;
	if (!valid_counter(f)) return changed;
	if (expected) {
		*expected = sd.inventory;
		auto& target = expected->u.items_inventory[slot];
		if (!selling) {
			if (!target.nameid) target = f.goods;
			target.amount += static_cast<int16>(f.balance);
		} else if (target.amount == static_cast<int32>(f.balance)) target = {};
		else target.amount -= static_cast<int16>(f.balance);
	}
	return 1;
}
static bool goods_unchanged(const map_session_data& sd, const Payout& p) {
	return p.before && !sd.inventory.dirty && !sd.inventory.lock && !sd.inventory.status &&
		sd.inventory.id == p.key.cid && sd.inventory.type == TABLE_INVENTORY && !sd.inventory.stor_id &&
		sd.status.inventory_slots == MAX_INVENTORY && sd.status.zeny == p.wallet && sd.bank_vault == p.bank &&
		(!sd.checkpoint.departing || sd.checkpoint.departing->zeny == p.wallet) &&
		!std::memcmp(p.before->u.items_inventory,sd.inventory.u.items_inventory,sizeof(sd.inventory.u.items_inventory));
}
static bool goods_read(map_session_data& sd, const Receipt& ack) {
	auto& s = sd.checkpoint;
	auto& p = *s.payout;
	if (p.loading || !goods_unchanged(sd,p) || s.version[pack] != p.intent.pack_version || has_read(s)) return false;
	p.loading = true;
	p.timed_out = false;
	s.reconciling = true;
	s.session.revision = ack.revision;
	s.pending.reset();
	const auto& bag = sd.inventory;
	const uint8 mode = (bag.state.get ? STOR_MODE_GET : 0) | (bag.state.put ? STOR_MODE_PUT : 0);
	auto& q = s.reads[pack];
	q = {{key(sd),{TABLE_INVENTORY,0,p.intent.pack_version+1},mode},0,0};
	send_read(q);
	return true;
}
// Never add or remove the lot twice. Verify the complete successor
// multiset before changing even a single live slot or acknowledging the NPC.
static bool goods_apply(map_session_data& sd, uint8 i, const Loaded& response, const s_storage& snapshot) {
	auto& s = sd.checkpoint;
	const auto& p = *s.payout;
	if (i != pack || !p.loading || !p.sent || !changes_pack(p.intent) || s.pending || !goods_unchanged(sd,p) ||
		s.session.revision != p.key.expected+1 || s.version[pack] != p.intent.pack_version || snapshot.lock ||
		response.version != p.intent.pack_version+1) return false;
	auto aligned = std::make_unique<s_storage>(snapshot);
	auto expected = std::make_unique<s_storage>();
	auto check = p.intent;
	int16 slot = p.slot;
	uint32 weight = 0;
	if (goods_plan(sd,check,slot,p.intent.pack_version,expected.get()) != 1 || std::memcmp(&check,&p.intent,sizeof(check)) ||
		!match_inventory(*expected,*aligned,weight)) return false;
	const int64 delta = int64(check.unit_weight)*check.balance;
	if (int64(check.weight) + (sends_goods(check) ? -delta : delta) != weight) return false;
	s.applying = true;
	s.reads[pack] = {};
	s.version[pack] = response.version;
	sd.inventory = *aligned;
	pc_setinventorydata(sd);
	sd.weight = weight;
	log_pick_pc(&sd,LOG_TYPE_AUCTION,sends_goods(check) ? -int32(check.balance) : int32(check.balance),&check.goods);
	if (npc_asset_online(sd)) {
		clif_inventorylist(&sd);
		clif_equipswitch_list(&sd);
		clif_updatestatus(sd,SP_WEIGHT);
		pc_updateweightstatus(sd);
		pc_show_questinfo(&sd);
	}
	s.applying = false;
	return true;
}
