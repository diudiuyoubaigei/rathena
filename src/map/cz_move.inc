// Copyright (c) rAthena Dev Teams - Licensed under GNU GPL
// Included in cz_map. A move has three distinct stages: save the predecessor,
// commit exactly one intent, then read and reconcile its committed containers.
static Reason prepare_lines(map_session_data& sd, Moving& move) {
	const auto& w = *sd.checkpoint.web;
	const auto& h = w.current;
	auto& a = move.action;
	a.action = h.action;
	a.weight = sd.weight;
	a.capacity = sd.max_weight;
	if (h.action == Action::take) {
		if (!h.page || h.page != w.found.page || !h.slot || h.slot > w.found.rows.size()) return Reason::stale;
		const auto& row = w.found.rows[h.slot-1];
		MoveLine line{};
		uint16 limit;
		uint32 unit;
		const auto reason = take_limit(sd,row.data,line,limit,unit);
		if (reason != Reason::ok) return reason;
		if (!h.amount || h.amount > limit) return Reason::amount;
		line.amount = h.amount;
		move.lines.push_back(line);
		a.unit_weight = unit;
		a.storage = row.storage;
		a.storage_version = row.version;
		a.digest = row.digest;
	} else if (h.action == Action::deposit) {
		if (w.request.size() != sizeof(h)+h.count*sizeof(WebMaterial)) return Reason::invalid;
		std::array<bool,MAX_INVENTORY> used{};
		for (uint8 i=0; i<h.count; ++i) {
			WebMaterial selected{};
			std::memcpy(&selected,w.request.data()+sizeof(h)+i*sizeof(selected),sizeof(selected));
			MoveLine line{};
			const auto reason = material_line(sd,selected,line);
			if (reason != Reason::ok) return reason;
			if (used[line.index]) return Reason::invalid;
			used[line.index] = true;
			move.lines.push_back(line);
		}
	} else return Reason::invalid;
	a.count = static_cast<uint8>(move.lines.size());
	return Reason::ok;
}
static bool unchanged_bag(const map_session_data& sd, const Moving& move) {
	return move.before && move.before->id == sd.inventory.id && sd.inventory.type == TABLE_INVENTORY &&
		!std::memcmp(move.before->u.items_inventory,sd.inventory.u.items_inventory,sizeof(sd.inventory.u.items_inventory));
}
static void end_move(map_session_data& sd, Reason reason, uint32 units = 0) {
	sd.checkpoint.moving.reset();
	sd.checkpoint.reconciling = false;
	finish_web(sd,reason,units);
	advance(sd); // May complete a queued departure.
}
static void submit_move(map_session_data& sd, const Receipt& prior) {
	auto& state = sd.checkpoint;
	auto& move = *state.moving;
	// A disconnect while saving ordinary changes cancels only the unissued move.
	if (state.departing || move.cancelled || !web_online(sd) || !state.web || !state.web->pending ||
		state.web->map != sd.m || DIFF_TICK(gettick(),state.web->sent) >= 15000) {
		end_move(sd,Reason::not_committed); return;
	}
	const auto reason = environment(sd);
	if (reason != Reason::ok) { end_move(sd,reason); return; }
	if (state.pending || has_read(state) || state.held || dirty_stores(sd) || sd.inventory.dirty || !unchanged_bag(sd,move) ||
		sd.status.zeny != prior.wallet || sd.bank_vault != prior.bank || state.version[pack] == UINT64_MAX) {
		end_move(sd,Reason::stale); return;
	}
	Moving check{};
	const auto validated = prepare_lines(sd,check);
	if (validated != Reason::ok) { end_move(sd,validated); return; }
	if (std::memcmp(&check.action,&move.action,sizeof(Movement)) || check.lines.size() != move.lines.size() ||
		std::memcmp(check.lines.data(),move.lines.data(),move.lines.size()*sizeof(MoveLine))) {
		end_move(sd,Reason::stale); return;
	}
	move.action.pack_version = state.version[pack];
	auto next = std::make_unique<Pending>();
	auto& m = next->manifest;
	m.key = key(sd);
	m.bank_before = sd.bank_vault;
	m.flags = movement;
	if (!put(next->bytes,m) || !put(next->bytes,sd.status) || !put(next->bytes,move.action) ||
		!append(next->bytes,move.lines.data(),sizeof(MoveLine)*move.lines.size())) {
		end_move(sd,Reason::invalid); return;
	}
	next->crc = checksum(next->bytes);
	move.sent = true;
	state.pending = std::move(next);
	if (!transmit(*state.pending,false)) state.reconciling = true;
}
static void move_rejected(map_session_data& sd, Result result) {
	auto& state = sd.checkpoint;
	if (!state.moving || !state.moving->sent) { hold(sd); return; }
	Reason reason;
	switch (result) {
		case Result::absent:
			if (!state.pending->checking) { hold(sd); return; }
			reason = Reason::not_committed;
			break;
		case Result::unavailable: state.session.transfer_enabled = 0; reason = Reason::disabled; break;
		case Result::full: reason = Reason::space; break;
		case Result::changed: reason = Reason::stale; break;
		case Result::denied: reason = Reason::protected_item; break;
		// A fence mismatch or malformed receipt is not a business-level rejection.
		default: hold(sd); return;
	}
	state.pending.reset();
	end_move(sd,reason);
}
static void committed_move(map_session_data& sd, const Receipt& ack) {
	auto& state = sd.checkpoint;
	if (!state.moving || !state.moving->sent || !ack.touched || has_read(state) || dirty_stores(sd) ||
		sd.inventory.dirty || sd.inventory.status || !unchanged_bag(sd,*state.moving) ||
		state.moving->action.pack_version != state.version[pack] ||
		(state.moving->action.action == Action::take && ack.touched != uint16(1u<<state.moving->action.storage))) {
		hold(sd); return;
	}
	auto& move = *state.moving;
	move.refresh = 1u<<pack;
	for (uint8 i=shared; i<caches; ++i) {
		if (!(state.loaded & (1u<<i))) continue;
		const auto& s = cache(sd,i);
		if (slot(s.type,s.stor_id) != i) { hold(sd); return; }
		if (ack.touched & (1u<<s.stor_id)) move.refresh |= 1u<<i;
	}
	for (uint8 i=0; i<caches; ++i)
		if ((move.refresh & (1u<<i)) && state.version[i] >= UINT64_MAX-1) { hold(sd); return; }
	state.session.revision = ack.revision;
	state.pending.reset();
	state.reconciling = true;
	// Request exactly the successor, never "latest". A refresh is not an open-window intent.
	for (uint8 i=0; i<caches; ++i) {
		if (!(move.refresh & (1u<<i))) continue;
		const auto& s = cache(sd,i);
		const uint8 mode = (s.state.get ? STOR_MODE_GET : 0) | (s.state.put ? STOR_MODE_PUT : 0);
		auto& q = state.reads[i];
		q = {{key(sd),{static_cast<uint8>(s.type),s.stor_id,state.version[i]+1},mode},0,0};
		send_read(q);
	}
}

// The DB returns ORDER BY id, not by live equipment index. Construct the exact expected
// slots and join both full multisets by every instance field other than table-local id.
// Transfer authoritative row ids only after all rows match, including unaffected gear.
static bool match_inventory(s_storage& expected, s_storage& actual, uint32& weight);
static bool align_inventory(const Moving& move, s_storage& actual, uint32& weight, uint32& units) {
	auto expected = std::make_unique<s_storage>(*move.before);
	auto* slots_before = expected->u.items_inventory;
	for (const auto& line : move.lines) {
		auto& it = slots_before[line.index];
		if (move.action.action == Action::deposit) {
			if (!equivalent(it,line.source) || it.amount < line.amount) return false;
			it.amount -= line.amount;
			if (!it.amount) it = {};
		} else {
			if (line.pack_before) {
				if (!same_stack(it,line.source) || it.amount != line.pack_before) return false;
			} else {
				if (it.nameid) return false;
				it = line.source;
				it.amount = 0;
			}
			it.amount += line.amount;
		}
		units += line.amount;
	}
	return match_inventory(*expected,actual,weight);
}
// Shared by warehouse transfers and farm harvests; never replace live equipment
// indices with the SQL sort order. Only row ids come from the returned snapshot.
static bool match_inventory(s_storage& expected, s_storage& actual, uint32& weight) {
	auto* slots_before = expected.u.items_inventory;
	std::vector<item*> live, stored;
	live.reserve(MAX_INVENTORY);
	stored.reserve(MAX_INVENTORY);
	uint64 sum = 0;
	for (int i=0; i<MAX_INVENTORY; ++i) {
		auto& it = slots_before[i];
		if (it.nameid) {
			const auto data = item_db.find(it.nameid);
			if (!data || it.amount < 1 || it.amount > MAX_AMOUNT) return false;
			sum += uint64(data->weight)*it.amount;
			live.push_back(&it);
		}
		auto& row = actual.u.items_inventory[i];
		if (row.nameid) stored.push_back(&row);
	}
	if (sum > UINT32_MAX || live.size() != stored.size() || live.size() != actual.amount) return false;
	const auto compare = [](const item* a, const item* b) {
		constexpr size_t start = offsetof(item,nameid);
		return std::memcmp(reinterpret_cast<const uint8*>(a)+start,reinterpret_cast<const uint8*>(b)+start,sizeof(item)-start) < 0;
	};
	std::sort(live.begin(),live.end(),compare);
	std::sort(stored.begin(),stored.end(),compare);
	for (size_t i=0; i<live.size(); ++i) {
		if (!equivalent(*live[i],*stored[i]) || stored[i]->id <= 0) return false;
		live[i]->id = stored[i]->id;
	}
	std::memcpy(actual.u.items_inventory,slots_before,sizeof(actual.u.items_inventory));
	weight = static_cast<uint32>(sum);
	return true;
}
static void receive_move_part(map_session_data& sd, uint8 i, const s_storage& snapshot) {
	auto& state = sd.checkpoint;
	auto& move = *state.moving;
	if (!(move.refresh & (1u<<i)) || !unchanged_bag(sd,move) || dirty_stores(sd) || sd.state.storage_flag ||
		sd.inventory.dirty || state.reads[i].request.target.version != state.version[i]+1) { hold(sd); return; }
	move.received[i] = std::make_unique<s_storage>(snapshot);
	for (uint8 j=0; j<caches; ++j) {
		if ((move.refresh & (1u<<j)) && !move.received[j]) { state.reads[i] = {}; return; }
	}
	uint32 weight = 0, units = 0;
	if (!align_inventory(move,*move.received[pack],weight,units)) { hold(sd); return; }
	state.reads[i] = {};
	state.applying = true;
	for (uint8 j=0; j<caches; ++j) {
		if (!(move.refresh & (1u<<j))) continue;
		cache(sd,j) = *move.received[j];
		++state.version[j];
	}
	pc_setinventorydata(sd);
	sd.weight = weight;
	if (web_online(sd)) {
		clif_inventorylist(&sd);
		clif_equipswitch_list(&sd);
		clif_updatestatus(sd,SP_WEIGHT);
		pc_updateweightstatus(sd);
		pc_show_questinfo(&sd);
	}
	state.applying = false;
	end_move(sd,Reason::ok,units);
}
