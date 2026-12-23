// Copyright (c) rAthena Dev Teams - Licensed under GNU GPL
// Included in cz_map after the shared checkpoint and inventory helpers.
// Ordinary save -> one immutable intent -> receipt -> (credit only) exact pack.
// Network operations never own a script pointer, nor does an NPC own the commit.
bool farm_pending(const map_session_data& sd) {
	return sd.checkpoint.farm != nullptr;
}
uint64 farm_operation(const map_session_data& sd) {
	const auto* p = sd.checkpoint.farm.get();
	return p ? (p->operation ? p->operation : p->checkpoint_operation) : 0;
}

// Exhaustion stops outbound retries, not inbound reconciliation. A valid late
// ACK may still complete this phase. Integrity failures instead use hold() and
// retain every recovery key until the char link has fenced the roster again.
static void farm_timeout(map_session_data& sd) {
	auto& s = sd.checkpoint;
	auto& p = *s.farm;
	if (!p.timed_out) notify_hold(sd);
	p.timed_out = true;
	s.reconciling = true;
	if (p.phase == FarmPhase::checkpoint) p.cancelled = true;
}
static bool npc_asset_online(const map_session_data& sd) {
	return global_core && global_core->is_running() && web_online(sd) && !sd.checkpoint.awaiting_hello &&
		map_id2sd(sd.status.account_id) == &sd && sd.state.pc_loaded && sd.prev && sd.vars_ok && sd.regs.vars;
}
static bool farm_npc(map_session_data& sd, const script_state& st) {
	if (!npc_asset_online(sd) || sd.st != &st || st.rid != sd.id || st.oid != sd.npc_id || !st.oid ||
		st.bk_st || !st.script || sd.state.using_fake_npc || sd.state.warping || sd.m < 0 ||
		!farm_near(sd.x,sd.y) || std::strcmp(map_mapid2mapname(sd.m),farm_map)) return false;
	auto* nd = npc_name2id("cz_farm");
	return nd && nd == map_id2nd(st.oid) && nd->id == st.oid && nd->m == sd.m && nd->x == farm_x &&
		nd->y == farm_y && !nd->instance_id && !nd->src_id && nd->class_ >= 0 && !(nd->sc.option & OPTION_HIDE) &&
		nd->subtype == NPCTYPE_SCRIPT && nd->u.scr.script == st.script && !nd->dynamicnpc.owner_char_id &&
		!npc_is_hidden_dynamicnpc(*nd,sd) && npc_checknear(&sd,nd) == nd;
}
// Shared by on-site farm and market actions; the caller checks its own NPC and freeze.
static bool npc_asset_scene(map_session_data& sd) {
	const auto& s = sd.checkpoint;
	const auto* map = sd.m >= 0 ? map_getmapdata(sd.m) : nullptr;
	return map && !map->instance_id && !map->getMapFlag(MF_NOSAVE) && !map->getMapFlag(MF_NOTRADE) &&
		!mapdata_flag_vs2(map) && !sd.bg_id && !pc_isdead(&sd) && !sd.sc.getSCE(SC_JAILED) &&
		!(sd.state.block_action & PCBLOCK_NPCCLICK) && !sd.state.autotrade && !pc_cant_act2(&sd) &&
		!sd.chatID && !sd.state.menu_or_input && !sd.trade_partner.id && !sd.state.callshop && !sd.state.banking &&
		!sd.state.cashshop_open && !sd.state.workinprogress && !sd.state.mail_writing && !sd.mail.pending_slots &&
		!sd.mail.pending_weight && !sd.mail.pending_zeny && sd.ud.skilltimer == INVALID_TIMER && sd.ud.attacktimer == INVALID_TIMER &&
		(pc_has_permission(&sd,PC_PERM_TRADE) || pc_has_permission(&sd,PC_PERM_TRADE_UNCONDITIONAL)) &&
		s.session.epoch && s.initialised() && s.initial_applied && !s.blocked() && !s.deposit && !s.moving &&
		!s.changing && !s.selecting && !s.departing && !s.final_operation && !s.applying && !s.cart_reload &&
		!s.wanted && !s.pending && !has_read(s) && !(s.web && s.web->pending) && chrif_isconnected();
}
// Only server-side item_db and the frozen character determine inventory policy.
// The normal use script of a healing item is not a grant or equipment script.
static bool farm_limits(map_session_data& sd, FarmIntent& f) {
	if (!sd.max_weight || sd.status.inventory_slots != MAX_INVENTORY || sd.inventory.lock || sd.inventory.status ||
		sd.inventory.type != TABLE_INVENTORY || sd.inventory.stor_id || sd.inventory.id != sd.status.char_id) return false;
	uint64 weight = 0;
	for (unsigned i=0; i<MAX_INVENTORY; ++i) {
		const auto& it = sd.inventory.u.items_inventory[i];
		if (!it.nameid) continue;
		const auto data = item_db.find(it.nameid);
		if (!data || data.get() != sd.inventory_data[i] || it.amount <= 0 || it.amount > MAX_AMOUNT) return false;
		weight += uint64(data->weight)*it.amount;
	}
	if (sd.weight != weight) return false;
	f.weight = sd.weight;
	f.capacity = sd.max_weight;
	f.wallet = sd.status.zeny;
	for (unsigned i=0; i<std::size(f.limits); ++i) {
		const auto id = cz_life::rules::crops[i].id;
		const auto data = item_db.find(id);
		item plain{};
		plain.nameid = id;
		plain.amount = plain.identify = 1;
		if (!data || data->type != IT_HEALING || !data->flag.available || data->flag.guid || data->flag.group ||
			data->flag.autoequip || data->flag.bindOnEquip || data->flag.broadcast || data->equip_script || data->unequip_script ||
			data->flag.dropEffect != DROPEFFECT_NONE || data->weight != farm_unit_weight(id) || !farm_plain(plain) ||
			!itemdb_isstackable2(data.get()) || !itemdb_canstore(&plain,pc_get_group_level(&sd))) return false;
		const uint32 max_stack = data->stack.inventory ? std::min<uint16>(MAX_AMOUNT,data->stack.amount) : MAX_AMOUNT;
		if (!max_stack) return false;
		f.limits[i] = {id,max_stack,data->weight};
	}
	return true;
}
static bool farm_same_assets(const map_session_data& sd, const FarmPending& p) {
	const auto& f = p.intent;
	const auto& bag = sd.inventory;
	const auto& s = sd.checkpoint;
	return p.before && p.epoch == s.session.epoch && sd.status.account_id == f.key.aid && sd.status.char_id == f.key.cid &&
		sd.status.zeny == f.wallet && (!s.departing || s.departing->zeny == f.wallet) && sd.status.inventory_slots == p.inventory_slots &&
		bag.type == TABLE_INVENTORY && !bag.stor_id && bag.id == f.key.cid && !bag.dirty && !bag.status && !bag.lock &&
		!std::memcmp(p.before->u.items_inventory,bag.u.items_inventory,sizeof(bag.u.items_inventory));
}
static bool farm_select(FarmPending& p) {
	auto& f = p.intent;
	if (f.action == FarmAction::status) return !f.slot && !f.choice;
	if (f.action == FarmAction::harvest) {
		bool any = false;
		for (unsigned i=0; i<p.source.size(); ++i) {
			const auto& plot = p.source[i];
			if (!plot.crop || plot.left) continue;
			f.rounds[i] = plot.round;
			any = true;
		}
		return any && !f.slot && !f.choice;
	}
	if (!f.slot || f.slot > p.source.size()) return false;
	const auto& plot = p.source[f.slot-1];
	if (f.action == FarmAction::start) {
		if (plot.crop || plot.round >= UINT64_MAX-2 || !f.choice || f.choice > std::size(f.limits)) return false;
		f.rounds[f.slot-1] = plot.round+1;
		return true;
	}
	if (!plot.crop || !plot.round || f.choice) return false;
	f.rounds[f.slot-1] = plot.round;
	return (f.action == FarmAction::claim && !plot.left) || (plot.left &&
		(f.action == FarmAction::uproot || (f.action == FarmAction::water && !plot.watered)));
}
// Protected or duplicate target stacks are not a capacity failure. Don't try to
// merge them and don't use a second stack to sidestep instance protection.
static bool farm_targets(const FarmPending& p) {
	if (!farm_credit(p.intent,1)) return true;
	for (unsigned i=0; i<p.source.size(); ++i) {
		if (!p.intent.rounds[i]) continue;
		item plain{};
		plain.nameid = p.source[i].crop;
		plain.identify = 1;
		bool found = false;
		for (const auto& it : p.before->u.items_inventory) {
			if (!same_stack(plain,it)) continue;
			if (found || !farm_plain(it)) return false;
			found = true;
		}
	}
	return true;
}

static script_state* farm_attached(map_session_data& sd, const FarmPending& p) {
	if (!st_db || !p.ticket || p.epoch != sd.checkpoint.session.epoch || p.intent.key.aid != sd.status.account_id ||
		p.intent.key.cid != sd.status.char_id || !npc_asset_online(sd)) return nullptr;
	auto* st = static_cast<script_state*>(idb_get(st_db,p.script_id)); // id 0 is valid
	if (!st || st != sd.st || st->id != p.script_id || st->farm_ticket != p.ticket ||
		st->rid != p.script_rid || st->oid != p.script_oid || sd.npc_id != p.npc_id) return nullptr;
	return st;
}
static script_state* farm_waiter(map_session_data& sd, const FarmPending& p) {
	auto* st = farm_attached(sd,p);
	return st && st->state == RERUNLINE && st->pos == p.script_pos ? st : nullptr;
}
static bool farm_dialogue(map_session_data& sd, const FarmPending& p, const script_state& st) {
	return sd.m == p.map && sd.x == p.x && sd.y == p.y && farm_npc(sd,st) && chrif_isconnected();
}
// RERUNLINE re-enters the same builtin synchronously. Consume the ticket and
// remove the freeze before the VM is allowed to execute the next instruction.
static int32 farm_consume(map_session_data& sd, script_state& st, FarmAction action, uint8 slot, uint8 choice) {
	auto& s = sd.checkpoint;
	if (!s.farm || farm_waiter(sd,*s.farm) != &st) return -1;
	if (s.farm->phase != FarmPhase::ready) return farm_wait;
	auto finished = std::move(s.farm);
	st.farm_ticket = 0;
	st.farm_view_valid = 0;
	const auto& f = finished->intent;
	if (f.action != action || f.slot != slot || f.choice != choice || !farm_dialogue(sd,*finished,st)) return -1;
	if (finished->result > 0) {
		std::memcpy(st.farm_plots,finished->reply.plots,sizeof(st.farm_plots));
		for (int32 i=1; i<=3; ++i) {
			const auto& plot = st.farm_plots[i-1];
			setd_sub_num(&st,&sd,"@cz_plot_crop",i,plot.crop,nullptr);
			setd_sub_num(&st,&sd,"@cz_plot_left",i,plot.left,nullptr);
			setd_sub_num(&st,&sd,"@cz_plot_water",i,plot.watered,nullptr);
			setd_sub_num(&st,&sd,"@cz_plot_due",i,plot.due,nullptr);
			setd_sub_num(&st,&sd,"@cz_plot_gain",i,plot.gain,nullptr);
		}
		st.farm_view_valid = 1;
	}
	return finished->result;
}
// The VM can destroy the old script, skip its builtin, or immediately start a
// new operation. Never retire the latter, even if its script id was recycled.
static void farm_retire(map_session_data& sd, uint64 ticket) {
	auto& current = sd.checkpoint.farm;
	if (current && current->phase == FarmPhase::ready && current->ticket == ticket) {
		if (auto* old = farm_attached(sd,*current)) {
			old->farm_ticket = 0;
			old->farm_view_valid = 0;
			if (old->state != RUN) pc_close_npc(&sd,1);
		}
		current.reset();
	}
	advance(sd); // May release the session.
}
static void farm_finish(map_session_data& sd, int8 code) {
	auto& s = sd.checkpoint;
	auto& p = *s.farm;
	p.phase = FarmPhase::ready;
	p.result = code;
	const uint64 ticket = p.ticket;
	s.reconciling = false;
	auto* st = farm_waiter(sd,p);
	if (st && !s.held && farm_dialogue(sd,p,*st)) {
		// Reacquire by identity after the call: the VM may end the dialogue,
		// enqueue a save or destroy the session. Never touch st, p or sd again.
		const Key who = p.intent.key;
		run_script_main(st);
		if (auto* current = locate(who)) farm_retire(*current,ticket);
		return;
	}
	farm_retire(sd,ticket);
}

int32 farm_call(script_state& st, FarmAction action, uint8 slot, uint8 choice) {
	auto* sd = map_id2sd(st.rid);
	if (!sd) return -1;
	auto& s = sd->checkpoint;
	if (st.farm_ticket) return farm_consume(*sd,st,action,slot,choice);
	static uint64 next_ticket = 0; // independent of recycled st_db keys and script reloads
	if (st.state != RUN || !st_db || idb_get(st_db,st.id) != &st || !farm_npc(*sd,st) || !npc_asset_scene(*sd) ||
		s.busy() || s.queued || !pc_can_give_items(sd) || next_ticket == UINT64_MAX || s.next >= UINT64_MAX-4 ||
		s.session.revision >= UINT64_MAX-2 || s.version[pack] >= UINT64_MAX-2 || sd->status.zeny < 0) return -1;
	if (action != FarmAction::status && !st.farm_view_valid) return -4;
	auto pending = std::make_unique<FarmPending>();
	auto& p = *pending;
	auto& f = p.intent;
	f.protocol = farm_protocol;
	f.action = action;
	f.slot = slot;
	f.choice = choice;
	if (action != FarmAction::status) std::copy_n(st.farm_plots,p.source.size(),p.source.begin());
	if (!farm_select(p)) return -4;
	if (!farm_limits(*sd,f)) return -1;
	p.before = std::make_unique<s_storage>(sd->inventory);
	if (!farm_targets(p)) return -1;
	pc_makesavestatus(sd);
	if (sd->status.last_point_instanceid || std::strcmp(sd->status.last_point.map,farm_map) ||
		sd->status.last_point.x != sd->x || sd->status.last_point.y != sd->y) return -1;
	p.epoch = s.session.epoch;
	p.script_id = st.id;
	p.script_rid = st.rid;
	p.script_oid = st.oid;
	p.script_pos = st.pos;
	p.npc_id = sd->npc_id;
	p.map = sd->m;
	p.x = sd->x;
	p.y = sd->y;
	p.inventory_slots = sd->status.inventory_slots;
	p.started = gettick();
	p.ticket = ++next_ticket;
	s.farm = std::move(pending);
	// save() can accept a queued autosave without constructing an operation.
	// Do not suspend the script unless there is a real precursor to wait for.
	if (!save(*sd,CSAVE_INVENTORY|CSAVE_CART) || !s.pending) {
		s.farm.reset();
		return -1;
	}
	f.key = s.pending->manifest.key; // identity only; allocate business key after ACK
	f.pack_version = s.version[pack];
	p.checkpoint_operation = f.key.operation;
	st.farm_ticket = p.ticket;
	st.farm_view_valid = 0;
	return farm_wait;
}

static bool farm_send(FarmPending& p, bool query) {
	if (!chrif_isconnected() || p.phase != FarmPhase::intent || !p.operation || (!query && p.attempts)) return false;
	const FarmFrame frame{p.intent,p.checksum,static_cast<uint8>(query)};
	constexpr uint16 len = 4+sizeof(frame);
	WFIFOHEAD(inter_fd,len);
	WFIFOW(inter_fd,0) = farm_request;
	WFIFOW(inter_fd,2) = len;
	std::memcpy(WFIFOP(inter_fd,4),&frame,sizeof(frame));
	WFIFOSET(inter_fd,len);
	p.sent = gettick();
	++p.attempts;
	p.query_sent = query;
	return true;
}
bool farm_checkpoint_committed(map_session_data& sd) {
	auto& s = sd.checkpoint;
	auto& p = *s.farm;
	auto& f = p.intent;
	if (p.phase != FarmPhase::checkpoint || s.pending || p.operation || p.epoch != s.session.epoch ||
		s.session.revision != f.key.expected+1 || s.version[pack] != f.pack_version+1) return false;
	// The precursor can finish after logout, a socket break or a closed dialogue.
	// There is no farm transaction to recover yet. Just release the queued save.
	auto* st = farm_waiter(sd,p);
	FarmIntent check = f;
	if (p.cancelled || !st || !farm_dialogue(sd,p,*st) || DIFF_TICK(gettick(),p.started) >= 15000 ||
		!npc_asset_scene(sd) || s.next != p.checkpoint_operation || !farm_same_assets(sd,p) || !farm_limits(sd,check) ||
		std::memcmp(&f,&check,sizeof(f)) || !farm_targets(p)) {
		farm_finish(sd,-1);
		return true;
	}
	f.key = key(sd);
	f.pack_version = s.version[pack];
	Bytes bytes;
	if (!valid_farm(f) || !put(bytes,f)) {
		farm_finish(sd,-1);
		return true;
	}
	p.checksum = checksum(bytes);
	p.operation = f.key.operation;
	p.phase = FarmPhase::intent;
	return farm_send(p,false);
}

bool farm_received(int32 fd) {
	if (fd != inter_fd || RFIFOW(fd,2) != 4+sizeof(FarmReply)) return false;
	FarmReply ack{};
	std::memcpy(&ack,RFIFOP(fd,4),sizeof(ack));
	auto* sd = locate(ack.key);
	if (!sd) return true;
	auto& s = sd->checkpoint;
	if (s.held || !s.farm || s.farm->phase != FarmPhase::intent || !same(s.farm->intent.key,ack.key)) return true;
	auto& p = *s.farm;
	const auto& f = p.intent;
	if (p.checksum != ack.checksum || ack.protocol != farm_protocol || s.session.revision != f.key.expected ||
		s.version[pack] != f.pack_version || s.pending || has_read(s) || !farm_same_assets(*sd,p)) {
		hold(*sd);
		return true;
	}
	if (ack.result == Result::retry || (p.query_sent && (ack.result == Result::unavailable || ack.result == Result::denied))) {
		s.reconciling = true; // Only receipt queries from here on, even on a timeout.
		return true;
	}
	if (ack.result != Result::committed) {
		if (!farm_not_committed(f,ack,p.checksum,p.query_sent)) hold(*sd);
		else farm_finish(*sd,ack.code);
		return true;
	}
	if (!valid_farm_reply(f,ack,p.checksum) || !farm_transition(f,ack,p.source)) {
		hold(*sd);
		return true;
	}
	p.reply = ack;
	s.session.revision = ack.revision;
	if (farm_credit(f,ack.code)) {
		// This is a successor read, not an open request. It must also work after
		// the character has been detached into a logout/handoff auth node.
		p.phase = FarmPhase::loading;
		p.timed_out = false; // The successor read has its own retry budget.
		s.reconciling = true;
		const auto& bag = sd->inventory;
		const uint8 mode = (bag.state.get ? STOR_MODE_GET : 0) | (bag.state.put ? STOR_MODE_PUT : 0);
		auto& q = s.reads[pack];
		q = {{key(*sd),{TABLE_INVENTORY,0,ack.pack_version},mode},0,0};
		send_read(q);
		return true;
	}
	if (ack.wallet != f.wallet) {
		sd->status.zeny = ack.wallet;
		if (s.departing) s.departing->zeny = ack.wallet;
		if (npc_asset_online(*sd)) clif_updatestatus(*sd,SP_ZENY);
	}
	farm_finish(*sd,ack.code);
	return true;
}

static bool farm_align(const FarmPending& p, s_storage& actual, uint32& weight) {
	auto expected = std::make_unique<s_storage>(*p.before);
	auto* slots = expected->u.items_inventory;
	uint64 total = p.intent.weight;
	for (unsigned i=0; i<p.source.size(); ++i) {
		const auto quantity = p.reply.plots[i].gain;
		if (!quantity) continue;
		item incoming{};
		incoming.nameid = p.source[i].crop;
		incoming.identify = 1;
		const auto data = item_db.find(incoming.nameid);
		int16 dest = -1;
		if (!data || data->weight != farm_unit_weight(incoming.nameid) ||
			pc_inventory_destination(slots,p.inventory_slots,incoming,quantity,data.get(),dest) != ADDITEM_SUCCESS || dest < 0) return false;
		auto& target = slots[dest];
		if (!target.nameid) target = incoming;
		target.amount += quantity;
		if (!farm_plain(target)) return false;
		total += uint64(data->weight)*quantity;
	}
	return total <= p.intent.capacity && match_inventory(*expected,actual,weight) && total == weight;
}
bool farm_load_received(map_session_data& sd, uint8 i, const Loaded& response, const s_storage& snapshot) {
	auto& s = sd.checkpoint;
	if (!s.farm) return false;
	auto& p = *s.farm;
	if (p.phase != FarmPhase::loading || i != pack || !farm_same_assets(sd,p) || s.pending ||
		s.session.revision != p.reply.revision || s.version[pack] != p.intent.pack_version ||
		response.version != p.reply.pack_version || response.version != s.version[pack]+1 || snapshot.lock ||
		!farm_credit(p.intent,p.reply.code) || !farm_transition(p.intent,p.reply,p.source)) {
		hold(sd);
		return true;
	}
	auto aligned = std::make_unique<s_storage>(snapshot);
	uint32 weight = 0;
	if (!farm_align(p,*aligned,weight)) { hold(sd); return true; }
	// Publish only after the whole multiset matches. No pc_additem, no script
	// effects and no synthetic client grant for an already committed SQL item.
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
	farm_finish(sd,p.reply.code);
	return true;
}
void farm_recover(map_session_data& sd, bool reconnect) {
	auto& s = sd.checkpoint;
	auto& p = *s.farm;
	const auto now = gettick();
	if (p.phase == FarmPhase::loading) {
		auto& q = s.reads[pack];
		if (!q.request.key.operation || q.request.key.expected != p.reply.revision ||
			q.request.target.version != p.reply.pack_version) { hold(sd); return; }
		if (!reconnect && DIFF_TICK(now,q.sent) < 4000) return;
		if (reconnect) q.attempts = 0;
		if (q.attempts >= 4) farm_timeout(sd);
		else send_read(q);
		return;
	}
	// checkpoint is owned by the ordinary pending path. ready exists only on
	// the VM call stack. Neither can be reissued here as a business intent.
	if (p.phase != FarmPhase::intent || !p.operation) { hold(sd); return; }
	if (!reconnect && DIFF_TICK(now,p.sent) < 4000) return;
	s.reconciling = true;
	if (reconnect) p.attempts = 0;
	if (p.attempts >= 6) farm_timeout(sd);
	else if (!farm_send(p,true)) hold(sd);
}
