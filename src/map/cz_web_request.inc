// Copyright (c) rAthena Dev Teams - Licensed under GNU GPL
// Included in cz_map after the transfer and directory policies.
static bool valid_request(const WebRequest& h, size_t bytes) {
	if (!h.nonce || bytes < sizeof(h)) return false;
	const size_t tail = bytes-sizeof(h);
	if (h.action == Action::lookup)
		return h.bound >= -1 && h.bound < BOUND_MAX && h.count <= candidate_limit && !h.amount && !h.slot && tail == h.count*sizeof(t_itemid);
	if (h.bound != -1) return false;
	if (h.action == Action::take)
		return h.page && h.slot && h.slot <= page_rows && !h.count && h.amount && h.amount <= MAX_AMOUNT && !tail;
	if (h.page || h.amount) return false;
	if (h.action == Action::open) return h.slot < slots && !h.count && !tail;
	return h.action == Action::deposit && !h.slot && h.count && h.count <= batch_limit && tail == h.count*sizeof(WebMaterial);
}
static Reason do_web(map_session_data& sd) {
	auto& state = sd.checkpoint;
	auto& w = *state.web;
	const auto& h = w.current;
	if (!state.session.directory_enabled) return Reason::disabled;
	if (!state.session.epoch || state.busy() || state.departing || !state.initialised() || !sd.state.pc_loaded ||
		state.applying || !chrif_isconnected() || has_read(state) || state.wanted || state.cart_reload) return Reason::syncing;
	if (dirty_stores(sd)) {
		if (!state.pending && !sd.state.storage_flag) {
			pc_makesavestatus(&sd);
			save(sd,CSAVE_INVENTORY|CSAVE_CART);
		}
		return Reason::syncing; // Never enqueue an implicit move when the current warehouse is dirty.
	}
	if (state.pending || state.queued) return Reason::syncing;
	if (h.action == Action::lookup) return lookup(sd,w.request.data()+sizeof(h));
	const auto scene = environment(sd);
	if (scene != Reason::ok) return scene;
	if (h.action == Action::open) {
		w.found = {};
		if (!request(sd,TABLE_STORAGE,h.slot,STOR_MODE_ALL)) return Reason::syncing;
		const auto& q = state.reads[h.slot ? extended : shared];
		if (!q.request.key.operation || q.request.target.number != h.slot) return Reason::syncing;
		w.opening = q.request.key;
		return Reason::ok;
	}
	auto move = std::make_unique<Moving>();
	const auto reason = prepare_lines(sd,*move);
	if (reason != Reason::ok) return reason;
	move->before = std::make_unique<s_storage>(sd.inventory);
	pc_makesavestatus(&sd);
	state.moving = std::move(move);
	// Acquire the freeze before the ordinary save; client packets and async asset
	// paths must not change the material selections while we await its receipt.
	if (!save(sd,CSAVE_INVENTORY|CSAVE_CART) || !state.pending) {
		state.moving.reset();
		return Reason::syncing;
	}
	return Reason::ok;
}
void warehouse(int32 fd, map_session_data* sd) {
	if (!sd || sd->fd != fd || !web_online(*sd)) return;
	const uint16 len = RFIFOW(fd,2);
	WebRequest h{};
	if (len < 4+sizeof(h) || len > 4+sizeof(h)+std::max<size_t>(batch_limit*sizeof(WebMaterial),candidate_limit*sizeof(t_itemid))) {
		set_eof(fd); return;
	}
	const auto* body = static_cast<const uint8*>(RFIFOP(fd,4));
	std::memcpy(&h,body,sizeof(h));
	if (!valid_request(h,len-4)) { set_eof(fd); return; }
	auto& state = sd->checkpoint;
	if (!state.web) state.web = std::make_unique<Web>();
	auto& w = *state.web;
	if (h.nonce == w.current.nonce) {
		if (w.map != sd->m || w.request.size() != size_t(len-4) || std::memcmp(body,w.request.data(),len-4)) {
			// A conflicting payload must never resolve the original pending callback.
			if (w.pending) set_eof(fd);
			else refuse_web(*sd,h,Reason::stale);
		} else if (!w.pending) send_web(*sd,w.response);
		return; // Identical in-flight intent: wait for its one original result.
	}
	if (h.nonce <= w.nonce) { refuse_web(*sd,h,Reason::stale); return; }
	w.nonce = h.nonce;
	if (w.pending || state.moving) { refuse_web(*sd,h,Reason::occupied); return; }
	if (w.map != sd->m) w.found = {};
	w.map = sd->m;
	w.current = h;
	w.request.assign(body,body+len-4);
	w.response.clear();
	w.sent = gettick();
	w.pending = true;
	const auto reason = do_web(*sd);
	if (reason != Reason::ok) finish_web(*sd,reason);
}
static void open_received(map_session_data& sd, uint8 i, const Loaded& response, const s_storage& snapshot) {
	auto& state = sd.checkpoint;
	auto& w = *state.web;
	state.reads[i] = {};
	if (i == extended) state.wanted = 0;
	if (!state.pending && !has_read(state)) state.reconciling = false;
	auto reason = environment(sd);
	if (w.map != sd.m || w.current.action != Action::open || w.current.slot != snapshot.stor_id ||
		(i != shared && i != extended) || DIFF_TICK(gettick(),w.sent) >= 15000) reason = Reason::stale;
	if (reason == Reason::ok) {
		cache(sd,i) = snapshot;
		state.version[i] = response.version;
		state.loaded |= 1u<<i;
		if (i == shared) {
			if (storage_storageopen(&sd)) reason = Reason::occupied;
		} else storage_premiumStorage_open(&sd);
		if (reason == Reason::ok) state.quick_storage = true;
	}
	finish_web(sd,reason);
	advance(sd);
}
static void expire_web(map_session_data& sd, bool disconnect) {
	auto& state = sd.checkpoint;
	auto* w = state.web.get();
	if (!w || !w->pending) return;
	if (state.moving) {
		if (!state.moving->sent && (disconnect || DIFF_TICK(gettick(),w->sent) >= 15000)) state.moving->cancelled = true;
		return;
	}
	if (!disconnect && DIFF_TICK(gettick(),w->sent) < 12000) return;
	if (w->opening.operation) {
		const auto i = w->current.slot ? extended : shared;
		if (same(state.reads[i].request.key,w->opening)) {
			state.reads[i] = {};
			if (i == extended) state.wanted = 0;
		}
	}
	finish_web(sd,Reason::syncing);
}
