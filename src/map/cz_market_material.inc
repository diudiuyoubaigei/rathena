// Copyright (c) rAthena Dev Teams - Licensed under GNU GPL
// Included inside cz_map before the shared counter continuation. Validate the
// same Renewal material at preview, confirmation and after the pre-save. Money
// offers need a deliverable lot, not an empty slot in today's inventory.
static bool material_plan(map_session_data& sd, MarketPayout& f, uint64 version, s_storage* expected = nullptr) {
	if (!cz_market::material(f.item_id) || !f.balance || f.balance > MAX_AMOUNT || !sd.max_weight ||
		sd.status.inventory_slots != MAX_INVENTORY || sd.inventory.lock || sd.inventory.status ||
		sd.inventory.type != TABLE_INVENTORY || sd.inventory.stor_id || sd.inventory.id != sd.status.char_id) return false;
	item incoming{};
	incoming.nameid = f.item_id;
	incoming.identify = 1;
	incoming.amount = static_cast<int16>(f.balance);
	const auto data = item_db.find(incoming.nameid);
	if (!data || data->type != IT_ETC || !data->flag.available || data->flag.guid || data->flag.group ||
		data->flag.autoequip || data->flag.bindOnEquip || data->flag.broadcast || data->equip_script || data->unequip_script ||
		data->flag.trade_restriction.trade || data->flag.trade_restriction.auction ||
		!itemdb_isstackable2(data.get()) || !itemdb_cantrade(&incoming,0,0) || !itemdb_canauction(&incoming,0)) return false;
	f.maximum = data->stack.inventory ? std::min<uint16>(MAX_AMOUNT,data->stack.amount) : MAX_AMOUNT;
	f.capacity = sd.max_weight;
	f.unit_weight = data->weight;
	if (!changes_pack(f)) return !expected && valid_counter(f);
	const bool outgoing = sends_goods(f);
	const auto* slots = sd.inventory.u.items_inventory;
	int16 index = -1;
	if (!outgoing && (pc_inventory_destination(slots,sd.status.inventory_slots,incoming,f.balance,data.get(),index) != ADDITEM_SUCCESS ||
		index < 0 || index >= MAX_INVENTORY)) return false;
	uint64 weight = 0;
	for (int i=0; i<MAX_INVENTORY; ++i) {
		const auto& it = slots[i];
		if (!it.nameid) continue;
		const auto def = item_db.find(it.nameid);
		if (!def || def.get() != sd.inventory_data[i] || it.amount <= 0 || it.amount > MAX_AMOUNT) return false;
		weight += uint64(def->weight)*it.amount;
		if (it.nameid != incoming.nameid) continue;
		// Only one matching stack may exist, even if another is protected.
		if (outgoing && index < 0) index = static_cast<int16>(i);
		item plain = incoming;
		plain.amount = it.amount;
		if (i != index || !equivalent(plain,it)) return false;
	}
	if (index < 0 || weight != sd.weight || (slots[index].nameid && slots[index].nameid != incoming.nameid)) return false;
	f.pack_version = version;
	f.weight = sd.weight;
	f.before = slots[index].nameid ? slots[index].amount : 0;
	if (!valid_counter(f)) return false;
	if (expected) {
		*expected = sd.inventory;
		auto& target = expected->u.items_inventory[index];
		if (outgoing) {
			if (f.balance == f.before) target = {};
			else target.amount = static_cast<int16>(f.before - f.balance);
		} else {
			incoming.amount += f.before;
			target = incoming;
		}
	}
	return true;
}
static bool material_unchanged(const map_session_data& sd, const Payout& p) {
	return p.before && !sd.inventory.dirty && !sd.inventory.lock && !sd.inventory.status &&
		sd.inventory.id == p.key.cid && sd.inventory.type == TABLE_INVENTORY && !sd.inventory.stor_id &&
		sd.status.inventory_slots == MAX_INVENTORY && sd.status.zeny == p.wallet && sd.bank_vault == p.bank &&
		(!sd.checkpoint.departing || sd.checkpoint.departing->zeny == p.wallet) &&
		!std::memcmp(p.before->u.items_inventory,sd.inventory.u.items_inventory,sizeof(sd.inventory.u.items_inventory));
}
static bool material_read(map_session_data& sd, const Receipt& ack) {
	auto& s = sd.checkpoint;
	auto& p = *s.payout;
	if (p.loading || !material_unchanged(sd,p) || s.version[pack] != p.intent.pack_version || has_read(s)) return false;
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
static bool material_apply(map_session_data& sd, uint8 i, const Loaded& response, const s_storage& snapshot) {
	auto& s = sd.checkpoint;
	const auto& p = *s.payout;
	if (i != pack || !p.loading || !p.sent || !changes_pack(p.intent) || s.pending || !material_unchanged(sd,p) ||
		s.session.revision != p.key.expected+1 || s.version[pack] != p.intent.pack_version || snapshot.lock ||
		response.version != p.intent.pack_version+1) return false;
	auto aligned = std::make_unique<s_storage>(snapshot);
	auto expected = std::make_unique<s_storage>();
	auto check = p.intent;
	uint32 weight = 0;
	if (!material_plan(sd,check,p.intent.pack_version,expected.get()) || std::memcmp(&check,&p.intent,sizeof(check)) ||
		!match_inventory(*expected,*aligned,weight)) return false;
	const int64 delta = int64(check.unit_weight)*check.balance;
	if (int64(check.weight) + (sends_goods(check) ? -delta : delta) != weight) return false;
	s.applying = true;
	s.reads[pack] = {};
	s.version[pack] = response.version;
	sd.inventory = *aligned;
	pc_setinventorydata(sd);
	sd.weight = weight;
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
