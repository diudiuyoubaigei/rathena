// Copyright (c) rAthena Dev Teams - Licensed under GNU GPL
// Included inside cz_map. All counter operations share one frozen pre-save,
// one immutable business frame, and recovery by receipt (never a second debit).
static bool payout_attached(map_session_data& sd, const Payout& p) {
	const auto* d = sd.checkpoint.desk.get();
	return d && d->ticket == p.ticket && desk_bound(sd,*d) && sd.st->pos == p.pos && sd.st->state == RERUNLINE;
}
static bool payout_scene(map_session_data& sd, const script_state& st) {
	return npc_asset_online(sd) && desk_present(sd,st) && !sd.checkpoint.farm && npc_asset_scene(sd) &&
		!sd.state.prevend && !(sd.checkpoint.web && sd.checkpoint.web->opening.operation);
}
static int32 counter_ready(map_session_data* sd, const script_state& st) {
	auto& s = sd->checkpoint;
	if (st.state != RUN || !s.desk || s.busy() || s.queued || !payout_scene(*sd,st) ||
		s.next >= UINT64_MAX-3 || s.session.revision >= UINT64_MAX-2 || sd->status.zeny < 0 || sd->bank_vault < 0) return -8;
	const auto& d = *s.desk;
	if (d.waiting || d.ready || d.shown_wallet != sd->status.zeny || !desk_bound(*sd,d) || d.sent.key.operation != d.ticket ||
		d.sent.key.expected != s.session.revision || DIFF_TICK(gettick(),d.started) >= 30000) return -3;
	return 1;
}
static int32 trade_plan(map_session_data& sd, MarketPayout& offer, uint64 version) {
	if (market_cost(offer) > uint64(sd.status.zeny)) return -9;
	if (sends_goods(offer) && market_gross(offer) <= market_fee(offer)) return -12;
	if (!material_plan(sd,offer,version)) return -10;
	return 1;
}
int32 market_quote(script_state& st, int64 kind, int64 row, int64 id, int64 quantity, int64 price, int64 step, int64 hours) {
	auto* sd = map_id2sd(st.rid);
	if (!sd) return -1;
	auto& s = sd->checkpoint;
	if (s.desk && sd->st == &st) { s.desk->quote = {}; s.desk->quote_row = 0; }
	const int32 ready = counter_ready(sd,st);
	if (ready != 1) return ready;
	auto& d = *s.desk;
	MarketPayout offer{};
	if (!cz_desk::trade_row(d.page,d.sent,kind,row,id,quantity,price,step,hours,offer)) return -3;
	if (changes_pack(offer) && s.version[pack] >= UINT64_MAX-2) return -10;
	const int32 status = trade_plan(*sd,offer,s.version[pack]+1);
	if (status != 1) return status;
	d.quote = offer;
	d.quote_row = static_cast<uint8>(row);
	setd_sub_num(&st,nullptr,".@mk_cost",0,market_cost(offer),nullptr);
	setd_sub_num(&st,nullptr,".@mk_units",0,sends_goods(offer) ? offer.balance : 0,nullptr);
	setd_sub_num(&st,nullptr,".@mk_owned",0,offer.before,nullptr);
	setd_sub_num(&st,nullptr,".@mk_fee",0,market_fee(offer),nullptr);
	setd_sub_num(&st,nullptr,".@mk_net",0,market_gross(offer)-market_fee(offer),nullptr);
	setd_sub_num(&st,nullptr,".@mk_wallet",0,d.shown_wallet,nullptr);
	return 1;
}
// Rebuild the terms from the authenticated page, never from new script input.
static int32 trade_recheck(map_session_data& sd, const MarketPayout& offer, uint8 row, uint64 version, MarketPayout& check) {
	const auto& d = *sd.checkpoint.desk;
	const auto& t = offer.trade;
	if (!valid_counter(offer) || !t.kind || !cz_desk::trade_row(d.page,d.sent,t.kind,row,offer.item_id,
		offer.balance,t.price,row ? 0 : t.step,t.hours,check)) return -3;
	const int32 status = trade_plan(sd,check,version);
	if (status != 1) return status;
	return std::memcmp(&offer,&check,sizeof(offer)) ? -3 : 1;
}
static int32 counter_start(script_state& st, bool trade, int64 row, int64 shown, int64 reason, int64 item_id) {
	auto* sd = map_id2sd(st.rid);
	if (!sd) return -1;
	auto& s = sd->checkpoint;
	if (st.state == RERUNLINE) {
		if (!s.payout || s.payout->housing() || bool(s.payout->intent.trade.kind) != trade || !payout_attached(*sd,*s.payout)) return -3;
		if (!s.payout->result) return desk_wait;
		auto done = std::move(s.payout);
		st.desk_ticket = 0;
		if (!trade && (row != done->row || shown != done->intent.balance || reason != done->intent.reason || item_id != done->intent.item_id)) return -1;
		return done->result;
	}
	const int32 ready = counter_ready(sd,st);
	if (ready != 1) return ready;
	auto& d = *s.desk;
	auto payout = std::make_unique<Payout>();
	auto& p = *payout;
	if (trade) {
		const auto offer = d.quote;
		row = d.quote_row;
		d.quote = {};
		d.quote_row = 0;
		if (changes_pack(offer) && s.version[pack] >= UINT64_MAX-2) return -10;
		const auto status = trade_recheck(*sd,offer,static_cast<uint8>(row),s.version[pack]+1,p.intent);
		if (status != 1) return status;
	} else if (item_id) {
		if (!cz_desk::material_row(d.page,d.sent,row,shown,reason,item_id,p.intent)) return -3;
		if (s.version[pack] >= UINT64_MAX-2 || !material_plan(*sd,p.intent,s.version[pack]+1)) return -10;
	} else {
		if (!cz_desk::payout_row(d.page,d.sent,row,shown,reason,p.intent)) return -3;
		if (int64(sd->status.zeny) + p.intent.balance > MAX_ZENY) return -9;
	}
	if (changes_pack(p.intent)) p.before = std::make_unique<s_storage>(sd->inventory);
	pc_makesavestatus(sd);
	if (sd->status.last_point_instanceid || std::strcmp(sd->status.last_point.map,"prontera") ||
		sd->status.last_point.x != sd->x || sd->status.last_point.y != sd->y) return -8;
	p.ticket = d.ticket;
	p.pos = st.pos;
	p.map = sd->m;
	p.x = sd->x;
	p.y = sd->y;
	p.row = static_cast<uint8>(row);
	p.wallet = sd->status.zeny;
	p.bank = sd->bank_vault;
	s.payout = std::move(payout);
	if (!save(*sd,CSAVE_INVENTORY|CSAVE_CART) || !s.pending) {
		s.payout.reset();
		return -8;
	}
	p.key = s.pending->manifest.key;
	return desk_wait;
}
int32 payout_call(script_state& st, int64 row, int64 shown, int64 reason, int64 item_id) {
	return counter_start(st,false,row,shown,reason,item_id);
}
int32 market_confirm(script_state& st) {
	return counter_start(st,true,0,0,0,0);
}

// Retire the displayed page even on refusal. A closed NPC never owns a pending
// transfer. The VM can free the session or start a new operation synchronously.
static void payout_finish(map_session_data& sd, int32 code) {
	auto& s = sd.checkpoint;
	auto& p = *s.payout;
	const auto who = p.key;
	const auto ticket = p.ticket;
	p.result = code;
	s.pending.reset();
	s.reconciling = false;
	if (s.desk && s.desk->ticket == ticket) s.desk->page = {};
	if (code == 1 && !changes_pack(p.intent) && web_online(sd)) clif_updatestatus(sd,SP_ZENY);
	if (payout_attached(sd,p) && web_online(sd)) {
		if (desk_present(sd,*sd.st)) run_script_main(sd.st);
		else pc_close_npc(&sd,1);
	}
	if (auto* current = locate(who)) {
		auto& q = current->checkpoint.payout;
		if (q && q->ticket == ticket && q->result) q.reset();
		advance(*current);
	}
}
static bool payout_recheck(map_session_data& sd, const Payout& p, MarketPayout& check) {
	const auto& s = sd.checkpoint;
	const auto& d = *s.desk;
	if (p.intent.trade.kind) {
		if (changes_pack(p.intent) && (s.version[pack] != p.intent.pack_version || !material_unchanged(sd,p))) return false;
		return trade_recheck(sd,p.intent,p.row,s.version[pack],check) == 1;
	}
	if (!p.intent.item_id) return cz_desk::payout_row(d.page,d.sent,p.row,p.intent.balance,p.intent.reason,check);
	return material_unchanged(sd,p) && s.version[pack] == p.intent.pack_version &&
		cz_desk::material_row(d.page,d.sent,p.row,p.intent.balance,p.intent.reason,p.intent.item_id,check) &&
		material_plan(sd,check,s.version[pack]);
}
static void payout_after_save(map_session_data& sd) {
	auto& s = sd.checkpoint;
	auto& p = *s.payout;
	MarketPayout check{};
	if (p.sent || p.cancelled || !payout_attached(sd,p) || !payout_scene(sd,*sd.st) ||
		sd.m != p.map || sd.x != p.x || sd.y != p.y || s.session.revision != p.key.expected+1 ||
		s.next != p.key.operation || DIFF_TICK(gettick(),s.desk->started) >= 30000 ||
		s.desk->sent.key.expected != p.key.expected ||
		!payout_recheck(sd,p,check) ||
		std::memcmp(&check,&p.intent,sizeof(check))) {
		payout_finish(sd,-3);
		return;
	}
	auto next = std::make_unique<Pending>();
	auto& m = next->manifest;
	m.key = key(sd);
	m.flags = market_flag;
	m.bank_before = p.bank;
	if (!put(next->bytes,m) || !put(next->bytes,sd.status) || !put(next->bytes,p.intent)) {
		payout_finish(sd,-1);
		return;
	}
	next->crc = checksum(next->bytes);
	p.key = m.key;
	p.sent = true;
	s.pending = std::move(next);
	// Even if the link goes away now, recovery only looks up this exact key.
	if (!transmit(*s.pending,false)) s.reconciling = true;
}
static bool payout_matches(map_session_data& sd, const Pending& pending) {
	const auto& s = sd.checkpoint;
	const auto& p = *s.payout;
	const auto& m = pending.manifest;
	if (s.held || s.deposit || s.farm || s.moving || p.result || !same(p.key,m.key) ||
		sd.status.zeny != p.wallet || sd.bank_vault != p.bank || m.bank_before != p.bank ||
		(s.departing && s.departing->zeny != p.wallet) || m.deposit) return false;
	if (!p.sent) return !m.flags && (m.mask & 3) == 3;
	if (changes_pack(p.intent) && (s.version[pack] != p.intent.pack_version || !material_unchanged(sd,p))) return false;
	constexpr size_t at = sizeof(Manifest) + sizeof(mmo_charstatus);
	return m.flags == market_flag && !m.mask && !m.changes && pending.bytes.size() == at + sizeof(p.intent) &&
		!std::memcmp(&p.intent,pending.bytes.data()+at,sizeof(p.intent));
}
static void payout_received(map_session_data& sd, const Receipt& ack) {
	auto& s = sd.checkpoint;
	const auto& p = *s.payout;
	const auto& pending = *s.pending;
	if (ack.result != Result::committed) {
		// Only a fenced query can establish absence after a lost acknowledgement.
		if (ack.revision || ack.wallet || ack.bank || ack.touched ||
			!((ack.result == Result::absent && pending.checking) || ack.result == Result::changed ||
			ack.result == Result::unavailable || ack.result == Result::full ||
			(ack.result == Result::denied && p.intent.trade.kind) ||
			(ack.result == Result::market_limit && p.intent.trade.hours))) { hold(sd); return; }
		int32 code = -1;
		if (ack.result == Result::full) code = changes_pack(p.intent) ? -10 : -9;
		else if (ack.result == Result::changed) code = -3;
		else if (ack.result == Result::denied) code = -2;
		else if (ack.result == Result::market_limit) code = -11;
		payout_finish(sd,code);
		return;
	}
	if (!payout_receipt(pending.manifest,p.intent,p.wallet,ack)) { hold(sd); return; }
	if (changes_pack(p.intent)) {
		if (!material_read(sd,ack)) hold(sd);
		return;
	}
	s.session.revision = ack.revision;
	sd.status.zeny = ack.wallet;
	if (s.departing) s.departing->zeny = ack.wallet;
	payout_finish(sd,1);
}
