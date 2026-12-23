// Copyright (c) rAthena Dev Teams - Licensed under GNU GPL
// Included in cz_map. A page is not an entry pass. Each visit goes to char again.
static bool home_present(map_session_data& sd, const script_state& st) {
	if (!npc_asset_online(sd) || sd.st != &st || !st.oid || sd.npc_id != st.oid || st.rid != sd.id ||
		st.bk_st || !st.script || !st_db || idb_get(st_db,st.id) != &st || !sd.checkpoint.initial_applied ||
		!sd.checkpoint.initialised() || sd.state.using_fake_npc || sd.state.warping || sd.state.autotrade ||
		sd.state.vending || sd.state.buyingstore || sd.state.trading || sd.state.storage_flag || sd.trade_partner.id ||
		sd.bg_id || pc_isdead(&sd) || sd.sc.getSCE(SC_JAILED) || (sd.state.block_action & PCBLOCK_NPCCLICK) ||
		sd.m < 0 || std::strcmp(map_mapid2mapname(sd.m),"prontera")) return false;
	auto* nd = npc_name2id("cz_home_desk");
	return nd && nd == map_id2nd(st.oid) && nd->id == st.oid && nd->m == sd.m && nd->x == 178 && nd->y == 189 &&
		std::abs(sd.x-nd->x) <= 4 && std::abs(sd.y-nd->y) <= 4 && !nd->instance_id && !nd->src_id &&
		nd->class_ >= 0 && !(nd->sc.option & OPTION_HIDE) && nd->subtype == NPCTYPE_SCRIPT &&
		nd->u.scr.script == st.script && !nd->dynamicnpc.owner_char_id && !npc_is_hidden_dynamicnpc(*nd,sd) &&
		npc_checknear(&sd,nd) == nd;
}
static bool home_bound(const map_session_data& sd, const HomePage& d) {
	const auto* st = sd.st;
	const auto& k = d.sent.key;
	return st && d.ticket && st->desk_ticket == d.ticket && k.operation == d.ticket && st->id == d.script_id &&
		st->oid == d.oid && st->rid == sd.id && sd.npc_id == d.oid && st_db && idb_get(st_db,d.script_id) == st &&
		k.aid == sd.status.account_id && k.cid == sd.status.char_id && k.epoch == sd.checkpoint.session.epoch;
}
// Names go only to a plain dialogue line. Reject markup, menu delimiters,
// control bytes, malformed GBK and unterminated fixed-size fields.
static bool home_name(const s_friend& f) {
	if (!f.name[0] || !std::memchr(f.name,0,sizeof(f.name))) return false;
	for (size_t i=0; f.name[i]; ++i) {
		const auto c = static_cast<uint8>(f.name[i]);
		if (c >= 0x81 && c <= 0xfe) {
			const auto trail = static_cast<uint8>(f.name[++i]);
			if (trail < 0x40 || trail == 0x7f || trail > 0xfe) return false;
		} else if (c < 0x20 || c > 0x7e || std::strchr(":^<>&[]",c)) return false;
	}
	return true;
}
static bool home_friend(const map_session_data& sd, const HomePage& d, int64 index) {
	if (index < 1 || index > int64(d.friends.size())) return false;
	const auto& before = d.friends[index-1];
	for (const auto& f : sd.status.friends) {
		if (f.char_id == before.char_id) return f.account_id == before.account_id && home_name(f) &&
			!std::strcmp(f.name,before.name) && cz_house::friend_pair(d.sent.key,f.account_id,f.char_id);
	}
	return false;
}
static bool home_selected(const map_session_data& sd, const HomePage& d) {
	if (d.sent.mode < cz_house::outgoing) return true;
	if (!home_friend(sd,d,d.option)) return false;
	const auto& f = d.friends[d.option-1];
	return f.account_id == d.sent.peer && f.char_id == d.sent.character;
}
static bool home_ready(map_session_data& sd, const script_state& st) {
	const auto& s = sd.checkpoint;
	return st.state == RUN && !s.busy() && !s.queued && !s.pending && !s.departing && chrif_isconnected() &&
		s.next < UINT64_MAX-3 && s.session.revision < UINT64_MAX-2 && home_present(sd,st);
}
int32 home_friends(script_state& st) {
	auto* sd = map_id2sd(st.rid);
	if (!sd || !home_ready(*sd,st)) return cz_house::busy;
	auto& s = sd->checkpoint;
	if (s.home && s.home->waiting) return cz_house::busy;
	s.home = std::make_unique<HomePage>();
	auto& d = *s.home;
	d.sent.key = key(*sd);
	d.ticket = st.desk_ticket = d.sent.key.operation;
	d.script_id = st.id;
	d.oid = st.oid;
	d.started = d.read_started = gettick();
	for (const auto& f : sd->status.friends) {
		if (!cz_house::friend_pair(d.sent.key,f.account_id,f.char_id) || !home_name(f)) continue;
		setd_sub_str(&st,nullptr,".@hm_friend$",int32(d.friends.size()),f.name,nullptr);
		d.friends.push_back(f);
	}
	return int32(d.friends.size());
}
static int32 home_show(script_state& st, const HomePage& d) {
	const auto& p = d.page;
	if (p.code != cz_house::ok) return p.code ? p.code : cz_house::unknown;
	if (!cz_house::matches(p,d.sent)) return cz_house::stale;
	if (p.query.mode == cz_house::shop) {
		setd_sub_num(&st,nullptr,".@hm_price",0,p.price,nullptr);
		setd_sub_num(&st,nullptr,".@hm_wallet",0,d.shown_wallet,nullptr);
	} else if (p.query.mode == cz_house::own || p.query.mode == cz_house::visit) {
		char grid[cz_house::cells+1]{};
		int32 count = 0;
		for (int32 i=0; i<cz_house::cells; ++i) {
			const int32 code = p.grid[i];
			grid[i] = code ? char('A'+code-1) : '0';
			count += code != 0;
			setd_sub_num(&st,nullptr,".@hm_kind",i,code ? 1+(code-1)/4 : 0,nullptr);
			setd_sub_num(&st,nullptr,".@hm_turn",i,code ? (code-1)%4 : 0,nullptr);
		}
		setd_sub_str(&st,nullptr,".@hm_grid$",0,grid,nullptr);
		setd_sub_num(&st,nullptr,".@hm_count",0,count,nullptr);
		// Also clear any values left by an earlier own page in this dialogue.
		for (int32 i=0; i<cz_house::designs; ++i) setd_sub_num(&st,nullptr,".@hm_bag",i+1,p.bag[i],nullptr);
	} else {
		setd_sub_num(&st,nullptr,".@hm_state",0,p.state,nullptr);
		setd_sub_num(&st,nullptr,".@hm_left",0,p.left,nullptr);
	}
	return cz_house::ok;
}
int32 home_page(script_state& st, int64 mode, int64 option) {
	auto* sd = map_id2sd(st.rid);
	if (!sd || mode < 0 || mode > cz_house::visit || option < 0 || (mode == cz_house::own && option) ||
		(mode == cz_house::shop && option > cz_house::designs) ||
		(mode >= cz_house::outgoing && (!option || option > MAX_FRIENDS))) return cz_house::stale;
	auto& s = sd->checkpoint;
	if (st.state == RERUNLINE) {
		if (!s.home || !home_bound(*sd,*s.home)) return cz_house::stale;
		auto& d = *s.home;
		if (st.pos != d.pos || mode != d.sent.mode || option != d.option) return cz_house::stale;
		if (d.waiting) return desk_wait;
		if (!d.ready) return cz_house::stale;
		d.ready = false;
		return home_show(st,d);
	}
	if (!home_ready(*sd,st)) return cz_house::busy;
	if (!s.home) s.home = std::make_unique<HomePage>();
	auto& d = *s.home;
	const auto now = gettick();
	const auto page_age = DIFF_TICK(now,d.started);
	const auto read_age = DIFF_TICK(now,d.read_started);
	if (d.waiting || (d.sent.protocol && read_age < 250 && mode != cz_house::visit)) return cz_house::busy;
	cz_house::Request q{};
	q.protocol = home_protocol;
	q.mode = static_cast<uint8>(mode);
	if (mode >= cz_house::outgoing) {
		if (!home_bound(*sd,d) || page_age < 0 || page_age >= 30000 || !home_friend(*sd,d,option)) return cz_house::stale;
		const auto& f = d.friends[option-1];
		q.peer = f.account_id;
		q.character = f.char_id;
		if (mode == cz_house::visit) {
			if (d.ready || (d.sent.mode != cz_house::incoming && d.sent.mode != cz_house::visit) ||
				d.option != option || !home_selected(*sd,d) || d.sent.key.expected != s.session.revision ||
				d.page.code != cz_house::ok || !cz_house::matches(d.page,d.sent) || d.page.state != 2 ||
				read_age < 0 || read_age >= int64(d.page.left)*1000) return cz_house::expired;
			q.generation = d.page.generation;
		}
	} else {
		d.friends.clear();
		q.product = static_cast<uint8>(option);
	}
	q.key = key(*sd);
	if (!cz_house::valid(q)) return cz_house::stale;
	// Visits retain the original deadline and the consumed page for reply comparison.
	if (mode != cz_house::visit) {
		d.page = {};
		d.started = now;
	}
	d.read_started = now;
	d.sent = q;
	d.option = static_cast<int32>(option);
	d.script_id = st.id;
	d.oid = st.oid;
	d.pos = st.pos;
	d.ticket = st.desk_ticket = q.key.operation;
	d.waiting = true;
	d.ready = false;
	constexpr uint16 len = 4+sizeof(q);
	WFIFOHEAD(inter_fd,len);
	WFIFOW(inter_fd,0) = cz_house::request;
	WFIFOW(inter_fd,2) = len;
	std::memcpy(WFIFOP(inter_fd,4),&q,sizeof(q));
	WFIFOSET(inter_fd,len);
	return desk_wait;
}
static void home_finish_page(map_session_data& sd, const cz_house::Reply* response) {
	auto& s = sd.checkpoint;
	auto& d = *s.home;
	const auto before = d.page;
	d.page = {};
	d.waiting = false;
	if (!home_bound(sd,d) || sd.st->pos != d.pos || sd.st->state != RERUNLINE) return;
	if (!home_present(sd,*sd.st) || s.busy()) { pc_close_npc(&sd,1); return; }
	d.page.code = cz_house::unknown;
	const bool visiting = d.sent.mode == cz_house::visit;
	const auto now = gettick();
	const auto page_age = DIFF_TICK(now,d.started);
	const auto read_age = DIFF_TICK(now,d.read_started);
	if (response && read_age >= 0 && read_age < 8000 && cz_house::matches(*response,d.sent)) {
		if (s.session.revision != d.sent.key.expected || !home_selected(sd,d)) d.page.code = cz_house::stale;
		else if (response->left && read_age >= int64(response->left)*1000) d.page.code = cz_house::expired;
		else if (visiting && response->code == cz_house::ok &&
			(page_age >= 30000 || s.pending || s.queued || s.departing || !chrif_isconnected() ||
			before.version != response->version || response->left > before.left ||
			(before.query.mode == cz_house::visit && std::memcmp(before.grid,response->grid,sizeof(before.grid)))))
			d.page.code = cz_house::stale;
		else d.page = *response;
	}
	if (!visiting) d.shown_wallet = sd.status.zeny;
	d.ready = true;
	run_script_main(sd.st); // May remove the script, the session or both.
}
static bool home_received(int32 fd) {
	if (fd != inter_fd || RFIFOW(fd,2) != 4+sizeof(cz_house::Reply)) return false;
	cz_house::Reply p{};
	std::memcpy(&p,RFIFOP(fd,4),sizeof(p));
	auto* sd = map_id2sd(p.query.key.aid);
	if (!sd || !sd->checkpoint.home) return true;
	const auto& d = *sd->checkpoint.home;
	if (d.waiting && !std::memcmp(&p.query,&d.sent,sizeof(d.sent))) home_finish_page(*sd,&p);
	return true;
}
static void home_expire(map_session_data& sd, bool reset) {
	auto& d = sd.checkpoint.home;
	if (!d) return;
	const auto now = gettick();
	const bool invalidate = reset || DIFF_TICK(now,d->started) >= 30000;
	// Clear before resuming the script, but retain the ticket for a pending mutation.
	if (invalidate) { d->page = {}; d->friends.clear(); }
	if (d->waiting && (invalidate || DIFF_TICK(now,d->read_started) >= 8000)) home_finish_page(sd,nullptr);
}
