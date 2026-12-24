// Copyright (c) rAthena Dev Teams - Licensed under GNU GPL
// Included in cz_map. No network callbacks retain a script or character pointer.
// The dialogue is our script: at the counter itself, or opened from anywhere by @czmarket (only looks).
static bool desk_open(map_session_data& sd, const script_state& st) {
	const auto& s = sd.checkpoint;
	if (!web_online(sd) || !sd.prev || !sd.state.pc_loaded || !sd.vars_ok || !s.session.epoch || !s.initial_applied ||
		!s.initialised() || sd.m < 0 || sd.state.using_fake_npc || sd.state.warping || sd.state.autotrade ||
		sd.state.vending || sd.state.buyingstore || sd.state.trading || sd.state.storage_flag || sd.trade_partner.id ||
		sd.bg_id || pc_isdead(&sd) || sd.sc.getSCE(SC_JAILED) || (sd.state.block_action & PCBLOCK_NPCCLICK) ||
		sd.st != &st || !st.oid || sd.npc_id != st.oid || st.rid != sd.id || st.bk_st || !st.script ||
		!st_db || idb_get(st_db,st.id) != &st) return false;
	const auto* nd = map_id2nd(st.oid);
	return nd && (nd == npc_name2id("cz_market_desk") || nd == npc_name2id("cz_market_far")) &&
		nd->subtype == NPCTYPE_SCRIPT && nd->u.scr.script == st.script;
}
static bool desk_present(map_session_data& sd, const script_state& st) {
	if (!desk_open(sd,st) || std::strcmp(map_mapid2mapname(sd.m),"prontera")) return false;
	auto* nd = npc_name2id("cz_market_desk");
	return nd && nd == map_id2nd(st.oid) && nd->m == sd.m && nd->x == 176 && nd->y == 189 &&
		std::abs(sd.x - nd->x) <= 4 && std::abs(sd.y - nd->y) <= 4 && !nd->instance_id && !nd->src_id &&
		nd->class_ >= 0 && !(nd->sc.option & OPTION_HIDE) && !nd->dynamicnpc.owner_char_id &&
		!npc_is_hidden_dynamicnpc(*nd,sd) && npc_checknear(&sd,nd) == nd;
}
static bool desk_here(map_session_data& sd, const script_state& st, cz_desk::Mode mode) {
	return !sd.checkpoint.busy() && (cz_desk::release_mode(mode) ? desk_present(sd,st) : desk_open(sd,st));
}
static bool desk_bound(const map_session_data& sd, const Desk& d) {
	const auto* st = sd.st;
	return d.ticket && st && st->desk_ticket == d.ticket && st->id == d.script_id && st->oid == d.oid &&
		st->rid == sd.id && sd.npc_id == d.oid && st_db && idb_get(st_db,d.script_id) == st &&
		d.sent.key.aid == sd.status.account_id && d.sent.key.cid == sd.status.char_id &&
		d.sent.key.epoch == sd.checkpoint.session.epoch;
}
// A page may be read at leisure: every deal is checked again against the locked order.
constexpr t_tick page_life = 20 * 60 * 1000;

static int32 desk_show(const map_session_data& sd, script_state& st, const Desk& d) {
	const auto& p = d.page;
	if (p.status != cz_desk::Status::ok) return static_cast<int32>(p.status);
	const auto num = [&](const char* name, int32 i, int64 value) { setd_sub_num(&st,nullptr,name,i,value,nullptr); };
	num(".@mk_more",0,p.more);
	num(".@mk_prev",0,!d.trail.empty());
	num(".@mk_sales",0,p.sales);
	num(".@mk_low",0,static_cast<int64>(p.lowest));
	num(".@mk_high",0,p.wanted);
	for (int32 i = 0; i < p.count; ++i) {
		const auto& r = p.rows[i];
		if (r.goods.nameid) show_item(st,".@mk",i,r.goods);
		else num(".@mk_item",i,0);
		setd_sub_str(&st,nullptr,".@mk_order$",i,std::to_string(r.order).c_str(),nullptr);
		num(".@mk_kind",i,r.type);
		num(".@mk_qty",i,r.quantity);
		num(".@mk_price",i,r.price);
		num(".@mk_bid",i,r.high);
		num(".@mk_step",i,r.step);
		num(".@mk_end",i,static_cast<int64>(r.expires));
		num(".@mk_own",i,r.mine);
		num(".@mk_lead",i,r.leading);
		num(".@mk_open",i,r.open);
		if (p.query.mode == cz_desk::Mode::claims) {
			uint8 why = 0;
			num(".@mk_fit",i,claim_room(sd,r,why));
			num(".@mk_why",i,why);
		} else if (r.type == 2) {
			const int16 slot = bare_slot(sd,r.goods.nameid);
			num(".@mk_held",i,slot < 0 ? 0 : sd.inventory.u.items_inventory[slot].amount);
		}
	}
	return p.count;
}

// Modes 0..3 list all orders, the visitor's own, the auctions he leads and his claims.
// action: 0 first page, 1 next, 2 refresh, 3 previous. side, group, item_id and name narrow
// down a first page of all orders; later pages keep them. Group 5 = what is in the bag.
// Mode 4 cancels: action is the 1-based row of the displayed own page. Mode 5 only looks
// up our last uncertain cancellation.
int32 desk_call(script_state& st, int64 mode, int64 action, int64 side, int64 group, int64 item_id, const char* name) {
	using M = cz_desk::Mode;
	using S = cz_desk::Status;
	constexpr int32 stale = static_cast<int32>(S::stale), busy = static_cast<int32>(S::busy);
	constexpr int32 unknown_name = -16, vague_name = -17;
	auto* sd = map_id2sd(st.rid);
	if (!sd || mode < 0 || mode > 5 || action < 0 || (mode < 4 && action > 3) || (mode == 5 && action) ||
		(mode == 4 && (!action || action > cz_desk::page_size)) || side < 0 || side > 2 || group < 0 || group > 5 ||
		item_id < 0 || item_id > INT32_MAX) return stale;
	auto& s = sd->checkpoint;
	if (!s.desk) s.desk = std::make_unique<Desk>();
	auto& d = *s.desk;
	if (st.state == RERUNLINE) {
		if (!desk_bound(*sd,d) || st.pos != d.pos) return stale;
		if (d.waiting) return desk_wait; // Repeated client Next is not a new order.
		if (!d.ready) return stale;
		d.ready = false;
		return desk_show(*sd,st,d);
	}
	if (st.state != RUN || !desk_here(*sd,st,static_cast<M>(mode)) || !chrif_isconnected() || s.pending || s.queued ||
		s.next >= UINT64_MAX-1 || s.session.revision == UINT64_MAX || !global_core || !global_core->is_running()) return busy;
	const auto now = gettick();
	if (d.waiting && DIFF_TICK(now,d.started) < 8000) return busy;
	cz_desk::Request q{};
	q.mode = static_cast<M>(mode);
	q.format = cz_desk::protocol;
	const auto& old = d.page;
	if (q.mode == M::receipt) {
		if (!d.unclear_order) return 0;
		q.order = d.unclear_order;
		q.version = d.unclear_version;
	} else if (q.mode == M::cancel) {
		if (d.unclear_order) return static_cast<int32>(S::uncertain);
		if (!desk_bound(*sd,d) || old.status != S::ok || old.query.mode != M::mine ||
			action > old.count || DIFF_TICK(now,d.started) >= page_life ||
			map_getmapflag(sd->m,MF_NOTRADE) || sd->state.banking || sd->chatID || pc_cant_act2(sd) ||
			!(pc_has_permission(sd,PC_PERM_TRADE) || pc_has_permission(sd,PC_PERM_TRADE_UNCONDITIONAL))) return stale;
		const auto& row = old.rows[action-1];
		if (!row.mine || row.high || row.leading) return stale;
		q.order = row.order;
		q.version = row.version;
	} else if (action) {
		if (!desk_bound(*sd,d) || old.status != S::ok || old.query.mode != q.mode) return stale;
		q.side = old.query.side;
		q.group = old.query.group;
		q.names = old.query.names;
		q.after = old.query.after;
		if (action == 1) {
			if (!old.more || !old.count) return stale;
			d.trail.push_back(q.after);
			q.after = q.mode == M::claims ? old.rows[old.count-1].id : q.after + old.count;
		} else if (action == 3) {
			if (d.trail.empty()) return stale;
			q.after = d.trail.back();
			d.trail.pop_back();
		}
	} else {
		d.trail.clear();
		d.names.clear();
		if (q.mode == M::all) {
			q.side = static_cast<cz_desk::Side>(side);
			if (group < 5) q.group = static_cast<uint8>(group);
			else d.names = carried(*sd);
			if (item_id) d.names = {static_cast<t_itemid>(item_id)};
			else if (name && *name) d.names = find_items(name,false);
			if (d.names.empty() && (group == 5 || (name && *name))) return unknown_name;
			if (d.names.size() > cz_desk::name_limit) return vague_name;
			q.names = static_cast<uint16>(d.names.size());
		}
	}
	q.key = key(*sd);
	if (!cz_desk::valid(q)) return stale;
	if (q.mode == M::cancel) {
		d.unclear_order = q.order;
		d.unclear_version = q.version;
	}
	d.quote = {};
	d.quote_row = 0;
	d.page = {};
	d.sent = q;
	d.script_id = st.id;
	d.oid = st.oid;
	d.pos = st.pos;
	d.started = now;
	d.ticket = st.desk_ticket = q.key.operation;
	d.waiting = true;
	d.ready = false;
	const size_t list = q.names*sizeof(t_itemid);
	const uint16 len = static_cast<uint16>(4 + sizeof(q) + list);
	WFIFOHEAD(inter_fd,len);
	WFIFOW(inter_fd,0) = cz_desk::request;
	WFIFOW(inter_fd,2) = len;
	std::memcpy(WFIFOP(inter_fd,4),&q,sizeof(q));
	if (list) std::memcpy(WFIFOP(inter_fd,4+sizeof(q)),d.names.data(),list);
	WFIFOSET(inter_fd,len);
	return desk_wait;
}

static void desk_finish(map_session_data& sd, const cz_desk::Reply* received) {
	using S = cz_desk::Status;
	auto& d = *sd.checkpoint.desk;
	d.waiting = false;
	if (!desk_bound(sd,d) || sd.st->pos != d.pos || sd.st->state != RERUNLINE) return;
	if (!desk_here(sd,*sd.st,d.sent.mode)) { pc_close_npc(&sd,1); return; }
	const bool release = cz_desk::release_mode(d.sent.mode);
	if (!received || !cz_desk::matches(*received,d.sent) || sd.checkpoint.session.revision != d.sent.key.expected ||
		DIFF_TICK(gettick(),d.started) >= 8000) {
		d.page = {};
		d.page.status = release ? S::uncertain : S::unavailable;
	} else {
		d.page = *received;
		const auto status = d.page.status;
		if (release && (status == S::released || status == S::not_released ||
			(d.sent.mode == cz_desk::Mode::cancel && (status == S::stale || status == S::bid)))) {
			d.unclear_order = d.unclear_version = 0;
		} else if (release) d.page.status = S::uncertain;
	}
	d.ready = true;
	run_script_main(sd.st); // May end the dialogue or remove the character.
}
static bool desk_received(int32 fd) {
	if (fd != inter_fd || RFIFOW(fd,2) != 4+sizeof(cz_desk::Reply)) return false;
	cz_desk::Reply response{};
	std::memcpy(&response,RFIFOP(fd,4),sizeof(response));
	auto* sd = map_id2sd(response.query.key.aid);
	if (!sd || !sd->checkpoint.desk) return true;
	auto& d = *sd->checkpoint.desk;
	if (d.waiting && std::memcmp(&response.query,&d.sent,sizeof(d.sent)) == 0) desk_finish(*sd,&response);
	return true;
}
static void desk_expire(map_session_data& sd, bool reset) {
	const auto* d = sd.checkpoint.desk.get();
	if (d && d->waiting && (reset || DIFF_TICK(gettick(),d->started) >= 8000)) desk_finish(sd,nullptr);
}
