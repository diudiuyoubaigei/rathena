// Copyright (c) rAthena Dev Teams - Licensed under GNU GPL
// Included inside cz_map. The browser only holds a connection-local page + row.
// Never accept an account, item instance, binding, price or container version from it.
static bool web_online(const map_session_data& sd) {
	return sd.checkpoint.web_ready && sd.state.active && sd.fd > 0 && session_isActive(sd.fd) &&
		session[sd.fd]->session_data == &sd && !sd.checkpoint.departing;
}
static void send_web(const map_session_data& sd, const Bytes& body) {
	if (!web_online(sd) || body.empty() || body.size() > sizeof(WebReply) + page_rows*sizeof(WebRow)) return;
	const auto fd = sd.fd;
	const uint16 len = static_cast<uint16>(body.size()+4);
	WFIFOHEAD(fd,len);
	WFIFOW(fd,0) = warehouse_result;
	WFIFOW(fd,2) = len;
	std::memcpy(WFIFOP(fd,4),body.data(),body.size());
	WFIFOSET(fd,len);
}
static void refuse_web(const map_session_data& sd, const WebRequest& h, Reason reason) {
	Bytes body;
	put(body,WebReply{h.nonce,0,0,h.action,reason,0,0});
	send_web(sd,body);
}
static void finish_web(map_session_data& sd, Reason reason, uint32 total = 0, const std::vector<WebRow>* rows = nullptr) {
	auto* w = sd.checkpoint.web.get();
	if (!w || !w->pending) return;
	w->pending = false;
	w->searching = {};
	w->opening = {};
	if (!rows || reason != Reason::ok) w->found = {};
	if (w->current.nonce == fetch_nonce) { fetch_reply(sd,reason); return; }
	const WebReply reply{w->current.nonce,w->found.page,total,w->current.action,reason,
		static_cast<uint8>(w->found.cursor.row != 0),static_cast<uint8>(rows ? rows->size() : 0)};
	w->response.clear();
	put(w->response,reply);
	if (rows) append(w->response,rows->data(),rows->size()*sizeof(WebRow));
	if (sd.m == w->map) send_web(sd,w->response);
}
void cancel_view(map_session_data& sd) {
	auto& state = sd.checkpoint;
	auto* w = state.web.get();
	if (!w) return;
	w->found = {};
	if (state.moving) {
		if (!state.moving->sent) state.moving->cancelled = true;
		return; // A disconnect is not a negative receipt. Keep the intent and its reads.
	}
	if (w->opening.operation) {
		const uint8 i = w->current.slot ? extended : shared;
		if (same(state.reads[i].request.key,w->opening)) {
			state.reads[i] = {};
			if (i == extended) state.wanted = 0;
		}
	}
	w->pending = false;
	w->searching = w->opening = {};
	w->map = -1;
	w->response.clear(); // Keep nonce high water across even a same-map warp.
	fetch_reply(sd,Reason::scene);
}
static Reason environment(map_session_data& sd, bool inside = false) {
	const auto& state = sd.checkpoint;
	if (!state.session.transfer_enabled || !state.session.directory_enabled) return Reason::disabled;
	if (!web_online(sd) || !state.initialised() || !sd.state.pc_loaded || !sd.vars_ok || !sd.prev ||
		sd.state.warping || state.blocked() || !chrif_isconnected()) return Reason::syncing;
	const auto* map = sd.m >= 0 ? map_getmapdata(sd.m) : nullptr;
	if (!map || map->instance_id || mapdata_flag_vs2(map) || sd.bg_id || map->getMapFlag(MF_NOTRADE) ||
		map->getMapFlag(MF_NOBANK) || map->getMapFlag(MF_NOCOMMAND) ||
		pc_isdead(&sd) || sd.sc.getSCE(SC_JAILED) || sd.state.autotrade ||
		!(pc_has_permission(&sd,PC_PERM_TRADE) || pc_has_permission(&sd,PC_PERM_TRADE_UNCONDITIONAL))) return Reason::scene;
	if (sd.ud.attacktimer != INVALID_TIMER || (!map->getMapFlag(MF_TOWN) && state.combat_tick &&
		DIFF_TICK(gettick(),state.combat_tick) < 10000)) return Reason::fighting;
	if (pc_cant_act_without_storage(&sd) || (!inside && sd.state.storage_flag) || (!fetch_waiter(sd) && (sd.st || sd.npc_id)) || sd.chatID ||
		sd.state.menu_or_input || sd.trade_partner.id || sd.state.callshop || sd.state.banking || sd.state.mail_writing ||
		sd.mail.pending_slots || sd.mail.pending_weight || sd.mail.pending_zeny || sd.state.cashshop_open ||
		sd.state.workinprogress || sd.menuskill_id || sd.skillitem || sd.ud.skilltimer != INVALID_TIMER ||
		state.deposit || state.departing || state.changing || state.selecting || state.cart_reload) return Reason::occupied;
	return Reason::ok;
}
bool storage_access(map_session_data& sd) {
	if (!pc_can_give_items(&sd) || sd.checkpoint.cart_reload) return false;
	if (!sd.checkpoint.quick_storage) return true;
	if (environment(sd,true) == Reason::ok) return true;
	// Opening a warehouse in the field is not a permanent exemption from combat rules.
	if (sd.state.storage_flag == 1) storage_storageclose(&sd);
	else if (sd.state.storage_flag == 3) storage_premiumStorage_close(&sd);
	return false;
}
static bool dirty_stores(const map_session_data& sd) {
	return sd.storage.dirty || sd.storage.status || sd.premiumStorage.dirty || sd.premiumStorage.status;
}
static Reason take_limit(map_session_data& sd, const item& it, MoveLine& line, uint16& limit, uint32& unit) {
	limit = 0;
	const auto data = item_db.find(it.nameid);
	if (!data || !data->flag.available || it.id <= 0 || it.amount < 1 || it.amount > MAX_AMOUNT ||
		it.equip || it.equipSwitch || it.favorite || it.bound < BOUND_NONE || it.bound > BOUND_ACCOUNT ||
		it.expire_time || it.identify < 0 || it.identify > 1 || data->type == IT_PETEGG || itemdb_ishatched_egg(&it) ||
		!itemdb_canstore(&it,pc_get_group_level(&sd))) return Reason::protected_item;
	const bool single = !itemdb_isstackable2(data.get()) || data->flag.guid || it.unique_id;
	if (single && (!it.unique_id || it.amount != 1)) return Reason::protected_item;
	const uint16 maximum = single ? 1 : data->stack.inventory ? std::min<uint16>(MAX_AMOUNT,data->stack.amount) : MAX_AMOUNT;
	int16 index;
	const auto* bag = sd.inventory.u.items_inventory;
	if (!maximum || pc_inventory_destination(bag,sd.status.inventory_slots,it,1,data.get(),index) != ADDITEM_SUCCESS || index < 0)
		return Reason::space;
	const auto& dest = bag[index];
	if (dest.nameid && (dest.equip || dest.equipSwitch || dest.favorite || dest.unique_id || dest.amount < 1 ||
		dest.amount >= maximum || !same_stack(dest,it))) return Reason::protected_item;
	for (int i=0; i<MAX_INVENTORY; ++i)
		if (i != index && same_stack(bag[i],it)) return Reason::protected_item;
	unit = data->weight;
	if (!sd.max_weight || sd.weight > sd.max_weight || uint64(sd.weight) + unit > sd.max_weight) return Reason::weight;
	const uint32 by_weight = unit ? (sd.max_weight - sd.weight) / unit : MAX_AMOUNT;
	const uint16 before = dest.nameid ? dest.amount : 0;
	limit = static_cast<uint16>(std::min<uint32>(by_weight,std::min<int32>(it.amount,maximum-before)));
	line = {it,static_cast<uint16>(index),0,before,maximum};
	return limit ? Reason::ok : Reason::space;
}
static Reason material_line(map_session_data& sd, const WebMaterial& h, MoveLine& line) {
	if (h.index < 2 || h.index >= 2+MAX_INVENTORY || !h.expected || h.expected > MAX_AMOUNT || h.keep >= h.expected || !h.nameid)
		return Reason::invalid;
	const uint16 index = h.index - 2;
	const auto& it = sd.inventory.u.items_inventory[index];
	if (it.nameid != h.nameid || it.amount != h.expected) return Reason::stale;
	const auto data = item_db.find(it.nameid);
	if (!plain_material(it) || !data || !data->flag.available || data.get() != sd.inventory_data[index] ||
		data->type != IT_ETC || data->flag.guid || data->flag.group || data->flag.broadcast || data->flag.autoequip ||
		data->flag.dropEffect != DROPEFFECT_NONE || !itemdb_isstackable2(data.get()) || !itemdb_canstore(&it,pc_get_group_level(&sd)))
		return Reason::protected_item;
	const uint16 maximum = data->stack.storage ? std::min<uint16>(MAX_AMOUNT,data->stack.amount) : MAX_AMOUNT;
	if (!maximum) return Reason::space;
	line = {it,index,static_cast<uint16>(h.expected-h.keep),h.expected,maximum};
	return Reason::ok;
}

static Reason lookup(map_session_data& sd, const uint8* payload) {
	auto& w = *sd.checkpoint.web;
	const auto& h = w.current;
	std::vector<t_itemid> ids(h.count);
	if (h.count) std::memcpy(ids.data(),payload,ids.size()*sizeof(t_itemid));
	std::sort(ids.begin(),ids.end());
	if ((!ids.empty() && !ids.front()) || std::adjacent_find(ids.begin(),ids.end()) != ids.end()) return Reason::invalid;
	if (h.page && (h.page != w.found.page || !w.found.cursor.row || w.found.ids != ids || w.found.bound != h.bound)) return Reason::stale;
	const IndexRequest query{key(sd),h.page ? w.found.cursor : IndexCursor{},h.bound,h.count};
	w.found = {};
	w.found.ids = std::move(ids);
	w.found.bound = h.bound;
	w.searching = query.key;
	const uint16 len = static_cast<uint16>(4+sizeof(query)+h.count*sizeof(t_itemid));
	WFIFOHEAD(inter_fd,len);
	WFIFOW(inter_fd,0) = index_request;
	WFIFOW(inter_fd,2) = len;
	std::memcpy(WFIFOP(inter_fd,4),&query,sizeof(query));
	if (h.count) std::memcpy(WFIFOP(inter_fd,4+sizeof(query)),w.found.ids.data(),h.count*sizeof(t_itemid));
	WFIFOSET(inter_fd,len);
	return Reason::ok;
}
static bool index_received(int32 fd) {
	const uint16 len = RFIFOW(fd,2);
	IndexReply h{};
	if (len < 4+sizeof(h)) return false;
	std::memcpy(&h,RFIFOP(fd,4),sizeof(h));
	if (h.count > page_rows || len != 4 + sizeof(h) + h.count*sizeof(IndexRow) || h.more > 1 ||
		(h.more && (h.count != page_rows || !h.next.row || h.next.storage >= slots)) || (!h.more && h.next.row)) return false;
	auto* sd = locate(h.key);
	if (!sd || !sd->checkpoint.web || !h.key.operation) return true;
	auto& state = sd->checkpoint;
	auto& w = *state.web;
	if (!w.pending || !same(w.searching,h.key) || w.current.action != Action::lookup) return true;
	if (w.map != sd->m || !web_online(*sd)) { cancel_view(*sd); return true; }
	if (state.session.revision != h.key.expected || dirty_stores(*sd) || state.blocked() || h.result != Result::committed) {
		finish_web(*sd,h.result == Result::unavailable ? Reason::disabled : h.result == Result::stale ? Reason::stale : Reason::syncing);
		return true;
	}
	auto& found = w.found;
	found.rows.resize(h.count);
	if (h.count) std::memcpy(found.rows.data(),RFIFOP(fd,4+sizeof(h)),h.count*sizeof(IndexRow));
	std::vector<WebRow> rows;
	rows.reserve(h.count);
	const auto scene = environment(*sd);
	uint32 sum = 0;
	for (const auto& row : found.rows) {
		const auto& it = row.data;
		if (row.storage >= slots || row.version == UINT64_MAX || row.digest == Digest{} || it.id <= 0 || !it.nameid ||
			it.amount < 1 || it.amount > MAX_AMOUNT || it.bound < 0 || it.bound >= BOUND_MAX || it.identify < 0 || it.identify > 1 ||
			(found.bound >= 0 && found.bound != it.bound) || (!found.ids.empty() && !std::binary_search(found.ids.begin(),found.ids.end(),it.nameid)) ||
			(h.more && h.next.versions[row.storage] != row.version)) { finish_web(*sd,Reason::stale); return true; }
		const uint8 i = row.storage ? extended : shared;
		if ((state.loaded & (1u<<i)) && cache(*sd,i).stor_id == row.storage && state.version[i] != row.version) {
			finish_web(*sd,Reason::syncing); return true;
		}
		WebRow value{};
		value.storage = row.storage;
		value.nameid = it.nameid;
		value.amount = it.amount;
		value.bound = it.bound;
		value.refine = it.refine;
		value.grade = it.enchantgrade;
		value.identified = it.identify;
		std::memcpy(value.cards,it.card,sizeof(value.cards));
		std::memcpy(value.options,it.option,sizeof(value.options));
		uint16 limit = 0;
		uint32 unit;
		MoveLine line{};
		value.reason = scene == Reason::ok ? take_limit(*sd,it,line,limit,unit) : scene;
		value.limit = limit;
		sum += value.amount;
		rows.push_back(value);
	}
	if (sum > h.total || h.total > uint32(MAX_AMOUNT)*MAX_STORAGE*slots || (!w.current.page && !h.more && h.total != sum) ||
		(h.more && (h.next.storage != found.rows.back().storage || h.next.row != uint32(found.rows.back().data.id)))) {
		finish_web(*sd,Reason::invalid); return true;
	}
	found.cursor = h.next;
	found.page = w.current.nonce;
	finish_web(*sd,Reason::ok,h.total,&rows);
	return true;
}
