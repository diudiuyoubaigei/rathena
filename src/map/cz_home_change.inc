// Copyright (c) rAthena Dev Teams - Licensed under GNU GPL
// Included in cz_map. Share only the pre-save, freeze and receipt transport with
// market actions. A home ticket never runs a market or inventory continuation.
static bool home_attached(const map_session_data& sd, const Payout& p) {
	const auto* d = sd.checkpoint.home.get();
	return p.housing() && d && d->ticket == p.ticket && home_bound(sd,*d) &&
		sd.st->pos == p.pos && sd.st->state == RERUNLINE;
}
static bool home_scene(map_session_data& sd, const script_state& st) {
	return home_present(sd,st) && !sd.checkpoint.farm && npc_asset_scene(sd) && !sd.state.prevend &&
		!(sd.checkpoint.web && sd.checkpoint.web->opening.operation);
}
static int32 home_plan(map_session_data& sd, int64 action, int64 a, int64 b, int64 c, HomeEdit& e) {
	const auto& d = *sd.checkpoint.home;
	const auto elapsed = DIFF_TICK(gettick(),d.started);
	if (d.waiting || d.ready || elapsed >= 30000 || !home_bound(sd,d) ||
		d.shown_wallet != sd.status.zeny || !home_selected(sd,d)) return cz_house::stale;
	if (d.page.left && elapsed >= int64(d.page.left)*1000) return cz_house::expired;
	const auto code = cz_house::prepare(d.page,d.sent,action,a,b,c,e);
	if (code != cz_house::ok) return code;
	return sd.status.zeny < int64(e.price) ? cz_house::insufficient : cz_house::ok;
}
int32 home_do(script_state& st, int64 action, int64 a, int64 b, int64 c) {
	auto* sd = map_id2sd(st.rid);
	if (!sd) return cz_house::unknown;
	auto& s = sd->checkpoint;
	if (st.state == RERUNLINE) {
		if (!s.payout || !home_attached(*sd,*s.payout)) return cz_house::stale;
		if (!s.payout->result) return desk_wait;
		auto done = std::move(s.payout);
		st.desk_ticket = 0;
		const auto& e = done->home;
		if (action != e.action || a != (e.action == cz_house::buy ? 0 : e.a) || b != e.b || c != e.c) return cz_house::unknown;
		return done->result;
	}
	if (!home_ready(*sd,st) || !home_scene(*sd,st) || sd->status.zeny < 0 || sd->bank_vault < 0) return cz_house::busy;
	if (!s.home || s.home->sent.key.expected != s.session.revision) return cz_house::stale;
	auto next = std::make_unique<Payout>();
	auto& p = *next;
	const int32 result = home_plan(*sd,action,a,b,c,p.home);
	if (result != cz_house::ok) return result;
	pc_makesavestatus(sd);
	if (sd->status.last_point_instanceid || std::strcmp(sd->status.last_point.map,"prontera") ||
		sd->status.last_point.x != sd->x || sd->status.last_point.y != sd->y) return cz_house::busy;
	p.ticket = s.home->ticket;
	p.pos = st.pos;
	p.map = sd->m;
	p.x = sd->x;
	p.y = sd->y;
	p.wallet = sd->status.zeny;
	p.bank = sd->bank_vault;
	s.payout = std::move(next);
	if (!save(*sd,CSAVE_INVENTORY|CSAVE_CART) || !s.pending) {
		s.payout.reset();
		return cz_house::busy;
	}
	p.key = s.pending->manifest.key;
	return desk_wait;
}
static void home_finish(map_session_data& sd, int32 code) {
	auto& s = sd.checkpoint;
	auto& p = *s.payout;
	const auto who = p.key;
	const auto ticket = p.ticket;
	p.result = code;
	s.pending.reset();
	s.reconciling = false;
	if (s.home && s.home->ticket == ticket) { s.home->page = {}; s.home->friends.clear(); }
	if (code == cz_house::ok && p.home.price && web_online(sd)) clif_updatestatus(sd,SP_ZENY);
	if (home_attached(sd,p) && web_online(sd)) {
		if (home_present(sd,*sd.st)) run_script_main(sd.st);
		else pc_close_npc(&sd,1);
	}
	if (auto* current = locate(who)) {
		auto& q = current->checkpoint.payout;
		if (q && q->housing() && q->ticket == ticket && q->result) q.reset();
		advance(*current);
	}
}
static void home_after_save(map_session_data& sd) {
	auto& s = sd.checkpoint;
	auto& p = *s.payout;
	const auto& e = p.home;
	HomeEdit check{};
	if (p.sent || p.cancelled || !home_attached(sd,p) || !home_scene(sd,*sd.st) || sd.m != p.map || sd.x != p.x ||
		sd.y != p.y || s.session.revision != p.key.expected+1 || s.next != p.key.operation ||
		s.home->sent.key.expected != p.key.expected || sd.bank_vault != p.bank || sd.status.zeny != p.wallet ||
		home_plan(sd,e.action,e.action == cz_house::buy ? 0 : e.a,e.b,e.c,check) != cz_house::ok ||
		std::memcmp(&e,&check,sizeof(e))) { home_finish(sd,cz_house::stale); return; }
	auto next = std::make_unique<Pending>();
	auto& m = next->manifest;
	m.key = key(sd);
	m.flags = home_flag;
	m.bank_before = p.bank;
	if (!cz_house::valid_edit(m.key,e) || !put(next->bytes,m) || !put(next->bytes,sd.status) || !put(next->bytes,e)) {
		home_finish(sd,cz_house::unknown); return;
	}
	next->crc = checksum(next->bytes);
	p.key = m.key;
	p.sent = true;
	s.pending = std::move(next);
	// From this point, only query the receipt, even across logout or link loss.
	if (!transmit(*s.pending,false)) s.reconciling = true;
}
static bool home_matches(const map_session_data& sd, const Pending& pending) {
	const auto& s = sd.checkpoint;
	const auto& p = *s.payout;
	const auto& m = pending.manifest;
	if (s.held || s.deposit || s.farm || s.moving || p.before || p.loading || p.result || !same(p.key,m.key) ||
		sd.status.zeny != p.wallet || sd.bank_vault != p.bank || m.bank_before != p.bank || m.deposit ||
		(s.departing && s.departing->zeny != p.wallet) || !cz_house::valid_edit(m.key,p.home)) return false;
	if (!p.sent) return !m.flags && (m.mask & 3) == 3;
	constexpr size_t offset = sizeof(Manifest)+sizeof(mmo_charstatus);
	return m.flags == home_flag && !m.mask && !m.changes && pending.bytes.size() == offset+sizeof(p.home) &&
		!std::memcmp(&m,pending.bytes.data(),sizeof(m)) && !std::memcmp(&p.home,pending.bytes.data()+offset,sizeof(p.home));
}
static void home_received_change(map_session_data& sd, const Receipt& ack) {
	auto& s = sd.checkpoint;
	const auto& p = *s.payout;
	const auto& pending = *s.pending;
	if (ack.result != Result::committed) {
		if (ack.revision || ack.wallet || ack.bank || ack.touched) { hold(sd); return; }
		int32 code;
		switch (ack.result) {
			case Result::absent: if (!pending.checking) { hold(sd); return; } code = cz_house::unknown; break;
			case Result::changed: code = cz_house::stale; break;
			case Result::unavailable: code = cz_house::closed; break;
			case Result::denied: code = cz_house::denied; break;
			case Result::full: code = cz_house::insufficient; break;
			case Result::home_owned: code = cz_house::owned; break;
			case Result::home_missing: code = cz_house::missing; break;
			case Result::home_blocked: code = cz_house::blocked; break;
			case Result::home_expired: code = cz_house::expired; break;
			default: hold(sd); return;
		}
		home_finish(sd,code);
		return;
	}
	if (!cz_house::receipt(pending.manifest,p.home,p.wallet,ack)) { hold(sd); return; }
	s.session.revision = ack.revision;
	sd.status.zeny = ack.wallet;
	if (s.departing) s.departing->zeny = ack.wallet;
	home_finish(sd,cz_house::ok);
}
