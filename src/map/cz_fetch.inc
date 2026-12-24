// Copyright (c) rAthena Dev Teams - Licensed under GNU GPL
// Included in cz_map after the browser's warehouse requests. The wardrobe (cz_sets.txt) finds the
// pieces of a saved set, and brings them back, with that same directory and those same versioned
// moves. The script waits on its line; every step runs from a timer, never inside a receipt.
bool read_set(const char* p, std::vector<SetPiece>& set) {
	while (*p) {
		char* end;
		SetPiece v;
		v.uid = std::strtoull(p,&end,10);
		if (*end == ':') v.mask = static_cast<int32>(std::strtoul(end+1,&end,10));
		if (*end == ':') v.id = static_cast<t_itemid>(std::strtoul(end+1,&end,10));
		if (!v.mask || !v.id || set.size() >= EQI_MAX) return false;
		set.push_back(v);
		p = *end == ',' ? end+1 : end;
	}
	return true;
}
static script_state* fetch_waiter(map_session_data& sd) {
	const auto* f = sd.checkpoint.fetch.get();
	auto* st = sd.st;
	return f && st && st->id == f->script_id && st->pos == f->pos && st->rid == sd.id && st->state == RERUNLINE ? st : nullptr;
}
static int32 fetch_index(const Fetch::Piece& p, const item* rows, int32 count) {
	for (int32 i=0; i<count; ++i)
		if (rows[i].nameid == p.id && rows[i].unique_id == p.uid && rows[i].amount > 0) return i;
	return -1;
}
static void fetch_locate(map_session_data& sd, Fetch::Piece& p) {
	int32 i = fetch_index(p,sd.inventory.u.items_inventory,MAX_INVENTORY);
	if (i >= 0) {
		p.at = sd.inventory.u.items_inventory[i].equip ? at_worn : at_bag;
		p.refine = sd.inventory.u.items_inventory[i].refine;
	} else if (i = fetch_index(p,sd.cart.u.items_cart,MAX_CART); i >= 0) {
		p.at = at_cart;
		p.refine = sd.cart.u.items_cart[i].refine;
	}
}
static bool fetch_open(const Fetch& f, const Fetch::Piece& p) {
	return p.at < at_cart && !p.tried && (f.take || p.at == at_nowhere);
}
// Ammunition is taken last: it only gets the weight the other pieces leave.
static bool fetch_waits(const Fetch& f, const Fetch::Piece& p) {
	return f.take && p.ammo && fetch_open(f,p) &&
		std::any_of(f.pieces.begin(),f.pieces.end(),[&](const auto& o) { return !o.ammo && fetch_open(f,o); });
}
// How much of a stack comes along. Arrows must not leave their owner too heavy to recover: from there on
// only a handful does. .@cz_why[] of a piece that came says when some of it had to stay.
static uint16 fetch_amount(const map_session_data& sd, Fetch::Piece& p, uint32 unit, uint32 limit, int32 stack) {
	if (p.ammo && unit) {
		const uint32 calm = static_cast<uint32>(uint64(sd.max_weight)*battle_config.natural_heal_weight_rate/100);
		limit = std::min(limit,std::max<uint32>(calm > sd.weight+unit ? (calm-1-sd.weight)/unit : 0,100));
	}
	p.why = limit < static_cast<uint32>(stack) ? Reason::weight : Reason::ok;
	return static_cast<uint16>(limit);
}
static int32 fetch_show(script_state& st, const Fetch& f) {
	for (size_t i=0; i<f.pieces.size(); ++i) {
		const auto& p = f.pieces[i];
		setd_sub_num(&st,nullptr,".@cz_at",i,p.at,nullptr);
		setd_sub_num(&st,nullptr,".@cz_why",i,static_cast<int64>(p.why),nullptr);
		setd_sub_num(&st,nullptr,".@cz_refine",i,p.refine,nullptr);
	}
	return f.result;
}
static void fetch_ask(map_session_data& sd, Action action, bool next = false, uint8 slot = 0, uint16 amount = 0) {
	auto& s = sd.checkpoint;
	auto& f = *s.fetch;
	f.asked = action;
	f.asking = true;
	if (!s.web) s.web = std::make_unique<Web>();
	auto& w = *s.web;
	if (w.pending || s.moving) { fetch_reply(sd,Reason::occupied); return; }
	std::vector<t_itemid> ids;
	if (next) ids = w.found.ids;
	else if (action == Action::lookup) {
		for (const auto& p : f.pieces)
			if (fetch_open(f,p) && std::find(ids.begin(),ids.end(),p.id) == ids.end()) ids.push_back(p.id);
	}
	w.map = sd.m;
	w.current = {fetch_nonce,next || action == Action::take ? fetch_nonce : 0,action,-1,static_cast<uint8>(ids.size()),slot,amount};
	w.request.clear();
	put(w.request,w.current);
	append(w.request,ids.data(),ids.size()*sizeof(t_itemid));
	w.response.clear();
	w.sent = gettick();
	w.pending = true;
	const auto reason = do_web(sd);
	if (reason != Reason::ok) finish_web(sd,reason);
}
// The cart is on this character already: an ordinary move, with the ordinary limits.
static void fetch_cart(map_session_data& sd, Fetch::Piece& p) {
	const int32 i = fetch_index(p,sd.cart.u.items_cart,MAX_CART);
	const auto data = item_db.find(p.id);
	p.tried = true;
	if (i < 0 || !data) { p.at = at_nowhere; return; }
	const uint32 room = sd.weight > sd.max_weight ? 0 : sd.max_weight - sd.weight;
	const int32 stack = sd.cart.u.items_cart[i].amount;
	const uint32 limit = std::min<uint32>(stack,data->weight ? room/data->weight : MAX_AMOUNT);
	if (!limit) { p.why = Reason::weight; return; }
	if (!pc_inventoryblank(&sd)) { p.why = Reason::space; return; }
	pc_getitemfromcart(&sd,i,fetch_amount(sd,p,data->weight,limit,stack));
	fetch_locate(sd,p);
	if (p.at != at_bag) p.why = Reason::protected_item;
}
// Reads the page that just arrived. True when it asked for a piece on it, or for the next page.
static bool fetch_page(map_session_data& sd) {
	auto& f = *sd.checkpoint.fetch;
	const auto& found = sd.checkpoint.web->found;
	for (size_t r=0; r<found.rows.size(); ++r) {
		const auto& row = found.rows[r];
		for (size_t i=0; i<f.pieces.size(); ++i) {
			auto& p = f.pieces[i];
			if (p.id != row.data.nameid || p.uid != row.data.unique_id || !fetch_open(f,p)) continue;
			p.at = row.storage;
			p.refine = row.data.refine;
			if (!f.take || fetch_waits(f,p)) break;
			MoveLine line{};
			uint16 limit = 0;
			uint32 unit = 0;
			p.why = take_limit(sd,row.data,line,limit,unit);
			if (p.why != Reason::ok) { p.tried = true; break; }
			f.taking = i;
			fetch_ask(sd,Action::take,false,static_cast<uint8>(r+1),fetch_amount(sd,p,unit,limit,row.data.amount));
			return true;
		}
	}
	if (!found.cursor.row) return false;
	fetch_ask(sd,Action::lookup,true);
	return true;
}
static void fetch_step(map_session_data& sd) {
	auto& s = sd.checkpoint;
	auto& f = *s.fetch;
	auto* st = fetch_waiter(sd);
	if (!st) { s.fetch.reset(); return; } // The dialogue is gone. A move already sent still lands by itself.
	// A browser's own search may have replaced the page in between.
	if (f.asked == Action::lookup && f.reply == Reason::ok && s.web->found.page != fetch_nonce) f.reply = Reason::occupied;
	const bool again = (f.reply == Reason::syncing || f.reply == Reason::stale || f.reply == Reason::occupied ||
		f.reply == Reason::not_committed) && DIFF_TICK(gettick(),f.started) < 15000;
	if (f.asked == Action::take) {
		auto& p = f.pieces[f.taking];
		if (f.reply == Reason::ok) {
			p.at = at_bag;
			f.started = gettick();
		} else if (!again) {
			p.tried = true;
			p.why = f.reply;
		}
	} else if (f.asked == Action::lookup) {
		if (f.reply == Reason::ok) {
			if (fetch_page(sd)) return;
			// Every page is read. What is still open is nowhere, except ammunition that had to wait.
			const bool rest = std::any_of(f.pieces.begin(),f.pieces.end(),[&](const auto& p) { return fetch_waits(f,p); });
			for (auto& p : f.pieces) if (!p.ammo || !rest) p.tried = true;
		} else if (!again) {
			f.done = true;
			f.result = 0;
		}
	} else if (f.take) {
		for (auto& p : f.pieces) if (p.at == at_cart && !p.ammo) fetch_cart(sd,p);
	}
	if (!f.done && std::any_of(f.pieces.begin(),f.pieces.end(),[&](const auto& p) { return fetch_open(f,p); })) {
		fetch_ask(sd,Action::lookup);
		return;
	}
	if (f.take) for (auto& p : f.pieces) if (p.at == at_cart && p.ammo) fetch_cart(sd,p);
	f.done = true;
	run_script_main(st); // Consumes the Fetch. May end the dialogue or release the session.
}
static TIMER_FUNC(fetch_timer) {
	auto* sd = map_id2sd(id);
	if (sd && sd->checkpoint.fetch && sd->checkpoint.fetch->script_id == static_cast<uint32>(data) &&
		!sd->checkpoint.fetch->asking && !sd->checkpoint.fetch->done) fetch_step(*sd);
	return 0;
}
static void fetch_reply(map_session_data& sd, Reason reason) {
	auto* f = sd.checkpoint.fetch.get();
	if (!f || !f->asking) return;
	f->asking = false;
	f->reply = reason;
	add_timer(gettick()+(reason == Reason::ok ? 1 : 200),fetch_timer,sd.id,f->script_id);
}
// Where every piece of a saved set is: .@cz_at[] (at_* above or a warehouse number), .@cz_refine[].
// With take, first brings what it can to the bag; .@cz_why[] is the Reason a piece, or part of it, stayed behind.
// Returns 1, or 0 when the warehouses cannot be read right now.
int32 fetch_set(script_state& st, const char* text, bool take) {
	auto* sd = map_id2sd(st.rid);
	if (!sd) return 0;
	auto& s = sd->checkpoint;
	if (st.state == RERUNLINE) {
		if (!s.fetch || s.fetch->script_id != st.id || s.fetch->pos != st.pos) return 0;
		if (!s.fetch->done) return desk_wait;
		const auto f = std::move(s.fetch);
		return fetch_show(st,*f);
	}
	std::vector<SetPiece> set;
	if (!read_set(text,set) || s.frozen() || !s.initialised()) return 0;
	auto f = std::make_unique<Fetch>();
	f->take = take;
	for (const auto& v : set) {
		Fetch::Piece p;
		p.uid = v.uid;
		p.id = v.id;
		p.ammo = v.mask == EQP_AMMO;
		fetch_locate(*sd,p);
		f->pieces.push_back(p);
	}
	if (std::none_of(f->pieces.begin(),f->pieces.end(),[&](const auto& p) { return fetch_open(*f,p) || (take && p.at == at_cart); }))
		return fetch_show(st,*f);
	f->script_id = st.id;
	f->pos = st.pos;
	f->started = gettick();
	s.fetch = std::move(f);
	add_timer(gettick()+1,fetch_timer,sd->id,st.id);
	return desk_wait;
}
