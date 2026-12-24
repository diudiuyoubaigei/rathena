// Copyright (c) rAthena Dev Teams - Licensed under GNU GPL
// Included once by intif.cpp, after the original inventory initialisation routines.
#include <common/cz_life_farm.hpp>

namespace cz_map {
using namespace cz_save;
static_assert(quit == CSAVE_QUIT && handoff == CSAVE_CHANGE_MAPSERV && auto_trade == CSAVE_AUTOTRADE);

static s_storage& cache(map_session_data& sd, uint8 i) {
	return i == pack ? sd.inventory : i == cart ? sd.cart : i == shared ? sd.storage : sd.premiumStorage;
}
static void notify_hold(map_session_data& sd) {
	if (sd.fd > 0 && session_isActive(sd.fd) && session[sd.fd]->session_data == &sd)
		clif_displaymessage(sd.fd, "\xd5\xfd\xd4\xda\xba\xcb\xb6\xd4\xb4\xe6\xb5\xb5\xa3\xac\xce\xef\xc6\xb7\xba\xcd\xbd\xf0\xb1\xd2\xb1\xe4\xb8\xfc\xd2\xd1\xd4\xdd\xcd\xa3\xa1\xa3");
}
static void hold(map_session_data& sd) {
	if (!sd.checkpoint.held) notify_hold(sd);
	sd.checkpoint.held = true;
}
static Key key(map_session_data& sd) {
	auto& state = sd.checkpoint;
	return {sd.status.account_id,sd.status.char_id,state.session.epoch,++state.next,state.session.revision};
}
static map_session_data* locate(const Key& k) {
	auto* sd = map_id2sd(k.aid);
	if (!sd || sd->status.char_id != k.cid || sd->checkpoint.session.epoch != k.epoch) {
		auto* node = chrif_search(k.aid);
		if (!node || node->char_id != k.cid || node->state == ST_LOGIN) return nullptr;
		sd = node->sd;
	}
	return sd && sd->status.account_id == k.aid && sd->status.char_id == k.cid && sd->checkpoint.session.epoch == k.epoch ? sd : nullptr;
}
static bool send_read(Read& q) {
	if (!chrif_isconnected()) return false;
	constexpr uint16 n = 4 + sizeof(Load);
	if (!q.request.key.operation) return false;
	WFIFOHEAD(inter_fd,n);
	WFIFOW(inter_fd,0) = load_request;
	WFIFOW(inter_fd,2) = n;
	std::memcpy(WFIFOP(inter_fd,4),&q.request,sizeof(Load));
	WFIFOSET(inter_fd,n);
	q.sent = gettick();
	++q.attempts;
	return true;
}
static bool request(map_session_data& sd, storage_type type, uint8 number, uint8 mode) {
	auto& state = sd.checkpoint;
	const auto i = slot(type,number);
	if (i >= caches || mode > STOR_MODE_ALL || !state.session.epoch || state.held || !sd.state.active) return false;
	auto& s = cache(sd,i);
	if (state.farm || state.moving || state.deposit || state.payout || state.departing || (state.web && state.web->opening.operation)) return false;
	if (i == extended) {
		if (sd.state.storage_flag || state.busy() || !state.initialised()) return false;
		state.wanted = number;
		state.mode = mode;
		// Replacing this read invalidates the earlier operation even for A -> B -> A.
		state.reads[i] = {};
		if (state.pending || s.dirty) {
			if (state.pending) return true;
			pc_makesavestatus(&sd);
			return save(sd,CSAVE_INVENTORY | CSAVE_CART);
		}
	} else if (s.dirty || s.status || state.pending) return false;
	const uint64 expected = (state.loaded & (1 << i)) && s.stor_id == number ? state.version[i] : UINT64_MAX;
	auto& q = state.reads[i];
	q = {{key(sd),{static_cast<uint8>(type),number,expected},mode},0,0};
	send_read(q);
	return true;
}
static bool data_changed(map_session_data& sd, uint8 i, const Pending& pending) {
	const auto& store = cache(sd,i);
	if (!pending.offset[i] || pending.offset[i] + sizeof(s_storage) > pending.bytes.size()) return true;
	const uint8* snapshot = pending.bytes.data() + pending.offset[i];
	const size_t size = sizeof(item) * (i == cart ? MAX_CART : MAX_STORAGE);
	return store.stor_id != snapshot[offsetof(s_storage,stor_id)] || std::memcmp(&store.u,snapshot + offsetof(s_storage,u),size) != 0;
}
static bool has_read(const State& state) {
	for (const auto& q : state.reads) if (q.request.key.operation) return true;
	return false;
}
static void advance(map_session_data& sd);
static bool transmit(Pending& p, bool check);
static script_state* fetch_waiter(map_session_data& sd);
static void fetch_reply(map_session_data& sd, Reason reason);
constexpr uint32 fetch_nonce = UINT32_MAX; // a dialogue's own request; browsers count up from 1
#include "cz_warehouse.inc"
#include "cz_move.inc"
#include "cz_web_request.inc"
#include "cz_fetch.inc"
#include "cz_life_farm.inc"
#include "cz_market_goods.inc"
#include "cz_market_desk.inc"
#include "cz_market_payout.inc"
#include "cz_home_desk.inc"
#include "cz_home_change.inc"
#include "cz_pet.inc"

static bool store_received(int32 fd) {
	const uint16 len = RFIFOW(fd,2);
	if (len < 4 + sizeof(Loaded)) return false;
	Loaded response{};
	std::memcpy(&response,RFIFOP(fd,4),sizeof(response));
	const auto& req = response.request;
	const auto i = slot(req.target.kind,req.target.number);
	auto* sd = locate(req.key);
	if (!sd || i >= caches || !req.key.operation) return true;
	auto& state = sd->checkpoint;
	auto& q = state.reads[i];
	if (std::memcmp(&req,&q.request,sizeof(req)) != 0 || state.session.revision != req.key.expected) return true;
	if ((state.farm || state.payout) && state.held) return true; // Preserve the exact successor read until reconnect.
	if (response.result == Result::retry) return true;
	if (response.result != Result::committed || len != 4 + sizeof(Loaded) + sizeof(s_storage) ||
		(req.target.version != UINT64_MAX && req.target.version != response.version)) { hold(*sd); return true; }
	s_storage snapshot{};
	std::memcpy(&snapshot,RFIFOP(fd,4+sizeof(Loaded)),sizeof(snapshot));
	auto& dest = cache(*sd,i);
	if (!valid_store(req.key,req.target,snapshot,true) || snapshot.dirty || snapshot.status || dest.dirty || dest.status ||
		snapshot.state.get != bool(req.mode & STOR_MODE_GET) || snapshot.state.put != bool(req.mode & STOR_MODE_PUT)) { hold(*sd); return true; }
	if (state.payout) {
		if (state.payout->housing() || !goods_apply(*sd,i,response,snapshot)) hold(*sd);
		else payout_finish(*sd,1);
		return true;
	}
	if (state.farm && farm_load_received(*sd,i,response,snapshot)) return true;
	if (state.moving && state.moving->refresh) {
		receive_move_part(*sd,i,snapshot);
		return true;
	}
	if (state.web && state.web->pending && same(state.web->opening,req.key)) {
		open_received(*sd,i,response,snapshot);
		return true;
	}
	q = {};
	if (i == extended) {
		const bool current = state.wanted == snapshot.stor_id;
		state.wanted = 0;
		if (!current || !sd->state.active || sd->state.storage_flag || state.deposit || state.departing || sd->state.vending ||
			sd->state.buyingstore || sd->state.banking || sd->state.prevend || sd->state.autotrade || sd->state.callshop ||
			pc_isdead(sd) || !pc_can_give_items(sd)) { advance(*sd); return true; }
	}
	dest = snapshot;
	state.version[i] = response.version;
	state.loaded |= 1u << i;
	// The three login reads may arrive out of order after a retry. Never initialise half a character.
	if (!has_read(state) && !state.pending) state.reconciling = false;
	state.applying = true;
	if (state.initialised() && !state.initial_applied) {
		state.initial_applied = true;
		if (sd->state.active) {
			intif_apply_container(sd,&sd->storage);
			intif_apply_container(sd,&sd->inventory);
			intif_apply_container(sd,&sd->cart);
		}
	} else if (sd->state.active && state.initial_applied && (i == extended || i == cart)) {
		if (i == cart) state.cart_reload = false;
		intif_apply_container(sd,&dest);
	}
	state.applying = false;
	advance(*sd);
	return true;
}

// Keep every local update flag until the exact frozen registry generation commits.
static bool capture_variables(map_session_data& sd, Pending& pending) {
	pending.registry_offset = pending.bytes.size();
	pending.registry_stamp = sd.checkpoint.registry_stamp;
	if (!sd.vars_dirty) return true;
	if (!sd.regs.vars || !sd.vars_ok) return false;
	DBIterator* iter = db_iterator(sd.regs.vars);
	DBKey id;
	bool ok = true;
	for (auto* data = iter->first(iter,&id); iter->exists(iter); data = iter->next(iter,&id)) {
		if (data->type != DB_DATA_PTR) continue;
		const auto* name = get_str(script_getvarid(id.i64));
		if (name[0] == '@' || (name[0] == '#' && name[1] == '#')) continue;
		auto* reg = static_cast<script_reg_state*>(db_data2ptr(data));
		if (!reg || !reg->update) continue;
		const size_t n = std::strlen(name);
		if (!n || n > 32 || !strcmpi(name,BANK_VAULT_VAR) || pending.manifest.changes >= 65535) { ok = false; break; }
		Registry h{script_getvaridx(id.i64),0,static_cast<uint8>(n),0};
		const void* value = nullptr;
		if (reg->type) {
			const auto* text = reinterpret_cast<script_reg_str*>(reg)->value;
			const auto len = text ? std::strlen(text) : 0;
			if (len > 254) { ok = false; break; }
			h.kind = len ? 2 : 3;
			h.data_len = static_cast<uint8>(len);
			value = text;
		} else {
			const auto& number = reinterpret_cast<script_reg_num*>(reg)->value;
			h.kind = number ? 0 : 1;
			h.data_len = number ? sizeof(int64) : 0;
			value = &number;
		}
		if (!put(pending.bytes,h) || !append(pending.bytes,name,n) || !append(pending.bytes,value,h.data_len)) { ok = false; break; }
		++pending.manifest.changes;
	}
	dbi_destroy(iter);
	return ok;
}
static void release_variables(map_session_data& sd, const Pending& pending) {
	if (!sd.vars_dirty || !sd.regs.vars || pending.registry_stamp != sd.checkpoint.registry_stamp) return;
	DBIterator* iter = db_iterator(sd.regs.vars);
	DBKey id;
	std::vector<int64> deleted;
	bool globals = false;
	for (auto* data = iter->first(iter,&id); iter->exists(iter); data = iter->next(iter,&id)) {
		if (data->type != DB_DATA_PTR) continue;
		const auto* name = get_str(script_getvarid(id.i64));
		if (name[0] == '@') continue;
		auto* reg = static_cast<script_reg_state*>(db_data2ptr(data));
		if (!reg || !reg->update) continue;
		if (name[0] == '#' && name[1] == '#') { globals = true; continue; }
		reg->update = false;
		if (reg->type ? !reinterpret_cast<script_reg_str*>(reg)->value : !reinterpret_cast<script_reg_num*>(reg)->value) deleted.push_back(id.i64);
	}
	dbi_destroy(iter);
	for (const auto id : deleted) script_reg_destroy_single(&sd,id,static_cast<script_reg_state*>(i64db_get(sd.regs.vars,id)));
	sd.vars_dirty = globals;
}
static bool transmit(Pending& p, bool check) {
	if (!chrif_isconnected() || p.bytes.empty()) return false;
	const uint32 size = static_cast<uint32>(p.bytes.size());
	Fragment h{p.manifest.key,size,p.crc,0,fragments(size)};
	for (; h.index < h.count; ++h.index) {
		const uint32 at = h.index * fragment_bytes, part = std::min(fragment_bytes,size-at);
		const uint16 len = static_cast<uint16>(4 + sizeof(h) + part);
		WFIFOHEAD(inter_fd,len);
		WFIFOW(inter_fd,0) = check ? check_request : save_request;
		WFIFOW(inter_fd,2) = len;
		std::memcpy(WFIFOP(inter_fd,4),&h,sizeof(h));
		std::memcpy(WFIFOP(inter_fd,4+sizeof(h)),p.bytes.data()+at,part);
		WFIFOSET(inter_fd,len);
	}
	p.checking = check;
	p.sent = gettick();
	++p.attempts;
	return true;
}
static bool build(map_session_data& sd, uint8 flags, int32 deposit) {
	auto& state = sd.checkpoint;
	auto next = std::make_unique<Pending>();
	auto& m = next->manifest;
	m.key = key(sd);
	m.flags = flags & CSAVE_QUITTING;
	if ((m.flags & quit) && state.selecting) m.flags |= selection;
	m.deposit = deposit;
	m.bank_before = sd.bank_vault;
	const auto& status = state.departing && !deposit ? *state.departing : sd.status;
	if (!put(next->bytes,m) || !put(next->bytes,status)) return false;
	if (!deposit) {
		// Always take both sides of a storage or pack/cart move. Never save a half-loaded bag.
		if (state.initialised()) {
			m.mask = 3;
			if (sd.storage.dirty) m.mask |= 4;
			if (sd.premiumStorage.dirty) m.mask |= 8;
		} else return false;
		if ((m.mask & state.loaded) != m.mask) return false;
		for (uint8 i = 0; i < caches; ++i) {
			if (!(m.mask & (1u << i))) continue;
			const auto& s = cache(sd,i);
			const Container c{static_cast<uint8>(s.type),s.stor_id,state.version[i]};
			if (slot(c.kind,c.number) != i || !valid_store(m.key,c,s,false) || !put(next->bytes,c)) return false;
			next->offset[i] = next->bytes.size();
			if (!put(next->bytes,s)) return false;
		}
		if (!capture_variables(sd,*next)) return false;
	}
	std::memcpy(next->bytes.data(),&m,sizeof(m));
	next->crc = checksum(next->bytes);
	state.pending = std::move(next);
	transmit(*state.pending,false);
	return true;
}

bool save(map_session_data& sd, int32 flags) {
	auto& state = sd.checkpoint;
	if (!state.session.epoch) return false;
	if ((flags & (CSAVE_QUIT|CSAVE_CHANGE_MAPSERV)) && !state.departing) {
		state.departing = std::make_unique<mmo_charstatus>(sd.status);
		cancel_view(sd);
		state.wanted = 0;
		if (!state.moving || !state.moving->refresh) state.reads[extended] = {};
		state.ready_select = false;
	}
	if (state.pending && (state.pending->manifest.flags & (quit|handoff))) return true;
	state.queued = true;
	state.queued_flags |= flags;
	if (state.held || state.reconciling || state.pending || state.applying || has_read(state) || !state.initialised() ||
		(state.payout && state.payout->sent) || (state.farm && state.farm->phase != FarmPhase::checkpoint) || (state.moving && state.moving->sent) || !chrif_isconnected()) return true;
	if (sd.vars_dirty && intif_save_login_registry(&sd) < 0) return true;
	if (!build(sd,state.queued_flags,0)) { hold(sd); return false; }
	state.queued = false;
	state.queued_flags = 0;
	return true;
}

bool bank(map_session_data& sd, int32 amount) {
	auto& state = sd.checkpoint;
	if (!amount || !sd.state.active || !sd.vars_ok || state.busy() || state.pending || state.queued || has_read(state) ||
		!state.session.bank_enabled || !state.initialised() || !sd.state.pc_loaded || !chrif_isconnected() || pc_isdead(&sd) || sd.state.autotrade ||
		!battle_config.feature_banking || map_getmapflag(sd.m,MF_NOBANK) || pc_cant_act2(&sd) || sd.npc_id || sd.st ||
		sd.state.storage_flag || sd.state.trading || sd.state.prevend || sd.state.vending || sd.state.buyingstore || sd.trade_partner.id ||
		sd.npc_shopid || sd.state.callshop || sd.state.mail_writing || sd.mail.pending_zeny || sd.mail.pending_slots || sd.mail.pending_weight ||
		sd.ud.skilltimer != INVALID_TIMER || sd.state.warping || sd.bank_vault < 0 || sd.status.zeny < 0 ||
		int64(sd.status.zeny)-amount < 0 || int64(sd.status.zeny)-amount > MAX_ZENY || int64(sd.bank_vault)+amount < 0 ||
		int64(sd.bank_vault)+amount > MAX_BANK_ZENY || pc_readreg2(&sd,BANK_VAULT_VAR) != sd.bank_vault) return false;
	pc_makesavestatus(&sd);
	state.deposit = amount;
	// The ordinary checkpoint must land first; only then will a distinct bank intent be issued.
	if (save(sd,CSAVE_INVENTORY|CSAVE_CART)) return true;
	state.deposit = 0;
	return false;
}

static void bank_reply(map_session_data& sd, bool success) {
	const int32 delta = sd.checkpoint.deposit;
	sd.checkpoint.deposit = 0;
	if (!sd.state.active || !session_isActive(sd.fd) || session[sd.fd]->session_data != &sd) return;
	if (success) clif_updatestatus(sd,SP_ZENY);
	if (delta > 0) clif_bank_deposit(sd,success ? BDA_SUCCESS : BDA_ERROR);
	else clif_bank_withdraw(sd,success ? BWA_SUCCESS : BWA_UNKNOWN_ERROR);
}

// The socket can go away during the final save. Never send a redirect to a reused fd.
void redirect(map_session_data& sd) {
	auto& state = sd.checkpoint;
	if (!state.final_operation || state.pending || !chrif_isconnected()) return;
	const auto kind = state.changing ? ST_MAPCHANGE : ST_LOGOUT;
	auto* node = chrif_auth_check(sd.status.account_id,sd.status.char_id,kind);
	if (!node || node->sd != &sd) return;
	if (!sd.fd || !session_isActive(sd.fd) || session[sd.fd]->session_data != &sd) {
		if (state.changing || state.selecting) chrif_char_offline(&sd);
		chrif_auth_delete(node->account_id,node->char_id,kind);
		return;
	}
	if (state.redirected) return;
	state.redirect_tick = gettick();
	if (state.changing) {
		state.sent_handoff = chrif_changemapserver(&sd,state.ip,state.port) == 0;
	} else if (state.selecting) {
		state.ready_select = chrif_charselectreq(&sd,state.select_ip) == 0;
	}
}

// At most one operation in flight. Further autosaves coalesce; final flags cannot be lost.
static void advance(map_session_data& sd) {
	auto& state = sd.checkpoint;
	if (state.held || state.pending || state.farm || state.payout || state.applying || has_read(state) || !chrif_isconnected()) return;
	state.reconciling = false;
	if (state.final_operation) { redirect(sd); return; }
	if (state.queued) {
		save(sd,state.queued_flags);
		return;
	}
	if (!sd.state.active || state.busy()) return;
	if (sd.state.prevend && sd.state.pending_vending_ui && !state.cart_reload) {
		state.cart_reload = request(sd,TABLE_CART,0,STOR_MODE_ALL);
		if (!state.cart_reload) hold(sd);
		return;
	}
	if (state.wanted) {
		const uint8 target = state.wanted;
		if (!request(sd,TABLE_STORAGE,target,state.mode)) state.wanted = 0;
	}
}

static constexpr uint8 checkpoint_attempt_limit = 6;

static bool saved(int32 fd) {
	if (RFIFOW(fd,2) != 4 + sizeof(Receipt)) return false;
	Receipt ack{};
	std::memcpy(&ack,RFIFOP(fd,4),sizeof(ack));
	auto* sd = locate(ack.key);
	if (!sd) return true;
	auto& state = sd->checkpoint;
	if (!state.pending || !same(ack.key,state.pending->manifest.key)) return true;
	auto& pending = *state.pending;
	const auto& m = pending.manifest;
	// Validate the farm precursor before publishing ANY version or dropping its
	// pending identity. A hard hold must retain that identity for roster recovery.
	if (state.farm) {
		if (state.held) return true;
		const auto& p = *state.farm;
		if (p.phase != FarmPhase::checkpoint || p.operation || p.epoch != state.session.epoch ||
			p.checkpoint_operation != ack.key.operation || !same(p.intent.key,ack.key) || m.flags || m.deposit ||
			!(m.mask & (1u << pack)) || p.intent.pack_version != state.version[pack]) { hold(*sd); return true; }
	}
	if (ack.checksum != pending.crc || ack.key.expected != state.session.revision ||
		pending.bytes.size() < sizeof(Manifest) + sizeof(mmo_charstatus)) { hold(*sd); return true; }
	if ((state.payout && (state.payout->housing() ? !home_matches(*sd,pending) : !payout_matches(*sd,pending))) ||
		((m.flags == market_flag || m.flags == home_flag) && !state.payout)) {
		hold(*sd); return true;
	}
	if (ack.result == Result::retry) {
		// A failed COMMIT may still have landed. A retry is always a receipt lookup first.
		state.reconciling = true;
		return true;
	}
	if (m.flags == home_flag) {
		home_received_change(*sd,ack);
		return true;
	}
	if (m.flags == market_flag) {
		payout_received(*sd,ack);
		return true;
	}
	if (m.flags == movement && ack.result != Result::committed) {
		move_rejected(*sd,ack.result);
		return true;
	}
	if (state.farm && ack.result == Result::absent) {
		auto& farm = *state.farm;
		// A char lookup that found no row carries no effects. An unsolicited
		// absence cannot authorize a save; a duplicate after a replay is inert.
		if (ack.revision || ack.wallet || ack.bank || ack.touched || (!pending.checking && !farm.checkpoint_replayed)) {
			hold(*sd);
			return true;
		}
		if (!pending.checking) return true;
		// Reserve a lookup after the resend. Only definitive absence renews the
		// save budget; never renew the dialogue or issue a farm mutation here.
		if (pending.attempts + 1 >= checkpoint_attempt_limit) {
			farm.cancelled = true;
			farm.timed_out = false;
			pending.attempts = 0;
		}
		state.reconciling = true;
		if (transmit(pending,false)) farm.checkpoint_replayed = true;
		return true;
	}
	if (ack.result == Result::absent && pending.checking) {
		// A proven-absent movement is not permission to charge again. Ordinary snapshots
		// are idempotent and must still be committed before the final node is freed.
		if (m.deposit) {
			state.pending.reset();
			bank_reply(*sd,false);
			advance(*sd);
			return true;
		}
		if (state.payout) {
			// Absence permits only the identical ordinary save. Never revive the customer's confirmation.
			if (ack.revision || ack.wallet || ack.bank || ack.touched) { hold(*sd); return true; }
			state.payout->cancelled = true;
			state.payout->timed_out = false; // A late absent starts a fresh ordinary-save query budget.
			if (pending.attempts + 1 >= checkpoint_attempt_limit) pending.attempts = 0;
		}
		if (pending.attempts >= checkpoint_attempt_limit) hold(*sd);
		else transmit(pending,false);
		return true;
	}
	if (ack.result == Result::unavailable && m.deposit && m.deposit == state.deposit) {
		state.session.bank_enabled = 0;
		state.pending.reset();
		bank_reply(*sd,false);
		advance(*sd);
		return true;
	}
	if (ack.result != Result::committed || ack.key.expected == UINT64_MAX || ack.revision != ack.key.expected + 1) {
		hold(*sd); return true;
	}
	mmo_charstatus frozen{};
	std::memcpy(&frozen,pending.bytes.data()+sizeof(Manifest),sizeof(frozen));
	if (frozen.account_id != ack.key.aid || frozen.char_id != ack.key.cid || ack.wallet < 0 || ack.bank < 0 ||
		int64(frozen.zeny) - m.deposit != ack.wallet || int64(m.bank_before) + m.deposit != ack.bank ||
		(m.deposit && (m.deposit != state.deposit || sd->status.zeny != frozen.zeny || sd->bank_vault != m.bank_before))) {
		hold(*sd); return true;
	}
	if (state.payout && (state.payout->wallet != frozen.zeny || state.payout->bank != ack.bank)) {
		hold(*sd); return true;
	}
	if (m.flags == movement) {
		committed_move(*sd,ack);
		return true;
	}
	if (ack.touched) { hold(*sd); return true; }
	// Match saved container numbers AND predecessor versions before publishing any of them.
	std::array<bool,caches> dirty{};
	for (uint8 i=0; i<caches; ++i) {
		if (!(m.mask & (1u << i))) continue;
		const size_t offset = pending.offset[i];
		if (offset < sizeof(Container) || offset + sizeof(s_storage) > pending.bytes.size()) { hold(*sd); return true; }
		Container c{};
		std::memcpy(&c,pending.bytes.data()+offset-sizeof(c),sizeof(c));
		const auto& s = cache(*sd,i);
		if (slot(c.kind,c.number) != i || c.kind != s.type || c.number != s.stor_id || c.version == UINT64_MAX ||
			state.version[i] != c.version || s.id != owner(ack.key,c.kind)) { hold(*sd); return true; }
		dirty[i] = data_changed(*sd,i,pending);
	}
	const uint8 flags = m.flags;
	const int32 delta = m.deposit;
	if (delta) {
		// Keep the predecessor revision and original request until the local mirror is valid.
		// A failed reflection can then be retried from the durable receipt after reconnect.
		if (!sd->regs.vars || !sd->vars_ok) { hold(*sd); return true; }
		// This is a reflection of the committed row, not another writable registry update.
		pc_set_reg_load(true);
		const bool ok = pc_setreg2(sd,BANK_VAULT_VAR,ack.bank);
		pc_set_reg_load(false);
		if (!ok || pc_readreg2(sd,BANK_VAULT_VAR) != ack.bank) { hold(*sd); return true; }
	}
	state.session.revision = ack.revision;
	state.reconciling = false;
	for (uint8 i=0; i<caches; ++i) {
		if (!(m.mask & (1u << i))) continue;
		++state.version[i];
		auto& store = cache(*sd,i);
		if (!dirty[i]) store.dirty = false;
		else if (i >= shared || (i == cart && sd->state.pending_vending_ui)) {
			store.dirty = true;
			state.queued = true;
		}
	}
	if (!delta) {
		release_variables(*sd,pending);
		if (sd->vars_dirty && pending.registry_stamp != state.registry_stamp) state.queued = true;
	} else {
		sd->status.zeny = ack.wallet;
		sd->bank_vault = ack.bank;
		if (state.departing) state.departing->zeny = ack.wallet;
		log_zeny(*sd,LOG_TYPE_BANK,sd->status.char_id,-delta);
	}
	state.pending.reset();
	if (flags & (quit|handoff)) {
		state.final_operation = ack.key.operation;
		redirect(*sd); // May release the entire session.
		return true;
	}
	if (state.payout) {
		if (state.payout->housing()) home_after_save(*sd);
		else payout_after_save(*sd);
		return true;
	}
	if (state.farm) {
		if (!farm_checkpoint_committed(*sd)) hold(*sd);
		return true;
	}
	if (state.moving) {
		if (delta || state.moving->sent) hold(*sd);
		else submit_move(*sd,ack);
		return true;
	}
	if (delta) bank_reply(*sd,true);
	else if (state.deposit) {
		if (sd->status.zeny != ack.wallet || sd->bank_vault != ack.bank || !build(*sd,0,state.deposit)) hold(*sd);
		return true;
	}
	advance(*sd);
	return true;
}

void recover(map_session_data& sd, bool reconnect) {
	auto& state = sd.checkpoint;
	if (!state.session.epoch || !chrif_isconnected()) return;
	const auto now = gettick();
	expire_web(sd,reconnect);
	if (!reconnect && (state.held || (state.farm && state.farm->timed_out) || (state.payout && state.payout->timed_out))) return;
	if (state.held && !state.pending && !state.farm && !has_read(state)) return;
	if (reconnect) {
		state.held = false;
		state.reconciling = true;
		if (state.payout) {
			state.payout->timed_out = false;
			if (!state.payout->sent) state.payout->cancelled = true;
		}
		if (state.farm) {
			state.farm->timed_out = false;
			if (state.farm->phase == FarmPhase::checkpoint) state.farm->cancelled = true;
		}
	}
	if (state.pending) {
		auto& p = *state.pending;
		if (!reconnect && DIFF_TICK(now,p.sent) < 4000) return;
		state.reconciling = true;
		if (reconnect) p.attempts = 0;
		if (p.attempts >= checkpoint_attempt_limit) {
			if (state.farm) farm_timeout(sd);
			else if (state.payout) {
				state.payout->timed_out = true;
				if (!state.payout->sent) state.payout->cancelled = true;
				notify_hold(sd); // A late matching receipt may still resolve this soft timeout.
			} else hold(sd);
		} else transmit(p,true);
		return;
	}
	if (state.farm) {
		farm_recover(sd,reconnect);
		return;
	}
	for (auto& q : state.reads) {
		if (!q.request.key.operation || (!reconnect && DIFF_TICK(now,q.sent) < 4000)) continue;
		if (reconnect) q.attempts = 0;
		if (q.attempts >= 4) {
			if (state.payout && state.payout->loading) {
				state.payout->timed_out = true;
				notify_hold(sd);
			} else hold(sd);
			return;
		}
		send_read(q);
	}
	if (state.final_operation && !reconnect && DIFF_TICK(now,state.redirect_tick) < 5000) return;
	advance(sd);
}

void recover_online(bool reconnect) {
	auto* iter = mapit_getallusers();
	for (auto* sd = (TBL_PC*)mapit_first(iter); mapit_exists(iter); sd = (TBL_PC*)mapit_next(iter)) {
		if (sd->state.active) {
			const auto aid = sd->status.account_id;
			recover(*sd,reconnect);
			if (auto* current = map_id2sd(aid); current && current == sd) desk_expire(*current,reconnect);
			if (auto* current = map_id2sd(aid); current && current == sd) home_expire(*current,reconnect);
		}
	}
	mapit_free(iter);
}
void disconnect_online() {
	auto* iter = mapit_getallusers();
	for (auto* sd = (TBL_PC*)mapit_first(iter); mapit_exists(iter); sd = (TBL_PC*)mapit_next(iter)) {
		if (sd->state.active) {
			sd->checkpoint.reconciling = true;
			// Never issue a new mutation from a dialogue predating a lost char link.
			if (sd->checkpoint.farm && sd->checkpoint.farm->phase == FarmPhase::checkpoint)
				sd->checkpoint.farm->cancelled = true;
			if (sd->checkpoint.payout && !sd->checkpoint.payout->sent) sd->checkpoint.payout->cancelled = true;
			const auto aid = sd->status.account_id;
			expire_web(*sd,true);
			desk_expire(*sd,true);
			if (auto* current = map_id2sd(aid); current && current == sd) home_expire(*current,true);
		}
	}
	mapit_free(iter);
}
} // namespace cz_map

