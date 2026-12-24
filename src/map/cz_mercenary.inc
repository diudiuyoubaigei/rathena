// Copyright (c) rAthena Dev Teams - Licensed under GNU GPL
// For more information, see LICENCE in the main folder

// Included at the end of mercenary.cpp: contracts sold by the city guide and their orders.
namespace cz_merc {

constexpr int32 think_ms = 250;
constexpr int32 fallen_ms = 60 * 1000;
constexpr int32 spell_range = 9;
constexpr int32 leash = 12;              // the farthest a fight may be from the owner
constexpr int32 max_minutes = 120;       // on one contract, renewals included
constexpr const char* tactic_var = "cz_merc_tactic";
constexpr uint16 look[] = { 0, 1637, 2221, 1638 }; // monster looks: high priest, paladin, sniper

// Messages are the script's business, see npc/custom/cz/cz_companions.txt.
static void tell(map_session_data& sd, const char* label) {
	npc_event(&sd, (std::string("cz_merc::") + label).c_str(), 0);
}

static Role role(const s_mercenary_data& md) { return role_of(md.mercenary.class_); }
static int32 grade(const s_mercenary_data& md) { return grade_of(md.mercenary.class_); }
static int32 percent(const status_data& s) { return static_cast<int32>(static_cast<int64>(s.hp) * 100 / std::max<uint32>(s.max_hp, 1)); }

bool managed(const s_mercenary_data& md) { return role(md) != NoRole; }

// Other players are the opponent there, so only the player counts.
static bool banned(const map_session_data& sd) { return map_flag_vs(sd.m) || sd.duel_group > 0; }

static Away reason(const s_mercenary_data& md) {
	if (pc_isdead(md.master)) return OwnerDead;
	if (md.cz.back > gettick()) return Fallen;
	return banned(*md.master) ? Banned : Here;
}

// Must it stay off the map its owner just entered?
bool absent(const s_mercenary_data& md) { return managed(md) && reason(md) != Here; }

// ---- contracts

// A private copy of the database row, scaled to the owner's level.
static std::shared_ptr<s_mercenary_db> scaled(const s_mercenary_db& model, int32 level) {
	const Role job = role_of(model.class_);
	const int32 n = grade_of(model.class_);
	auto db = std::make_shared<s_mercenary_db>(model);
	auto& s = db->status;
	const int32 over = std::max(level - 100, 0); // monsters hit much harder from here on
	const int32 body = 40 * level + 6 * level * level / 5 + 6 * over * over;

	db->lv = static_cast<uint16>(level);
	s.max_hp = body * (job == Tank ? 3 : 1) * (60 + 20 * n) / 100 + 100;
	s.max_sp = 400 + 200 * n;
	s.rhw.atk = s.rhw.atk2 = static_cast<uint16>(std::min(level * (job == Damage ? 40 : 25) + 20, 30000));
	s.def = static_cast<defType>(level * (job == Tank ? 3 : 1));
	s.mdef = static_cast<defType>(level / (job == Tank ? 1 : 2));
	s.str = s.vit = static_cast<uint16>(level / 2 + 1);
	s.agi = static_cast<uint16>(level / 3 + 1);
	s.int_ = 20;
	s.dex = static_cast<uint16>(level + 40);
	s.luk = static_cast<uint16>(level / 5 + 1);
	return db;
}

// The char server answered. Take the price only now that there is something to pay for.
bool deliver(map_session_data& sd, s_mercenary& merc, std::shared_ptr<s_mercenary_db>& db) {
	const bool fresh = sd.status.mer_id != merc.mercenary_id;
	const Order order = fresh && role_of(merc.class_) != NoRole ? std::exchange(sd.cz_merc_order, {}) : Order{};
	if (fresh && (sd.md || (role_of(merc.class_) != NoRole &&
		(order.class_ != merc.class_ || pc_payzeny(&sd, order.fee, LOG_TYPE_NPC))))) {
		intif_mercenary_delete(merc.mercenary_id);
		return false;
	}
	if (role_of(merc.class_) == NoRole) return true;
	db = scaled(*db, sd.status.base_level);
	const int32 max_hp = static_cast<int32>(db->status.max_hp), max_sp = static_cast<int32>(db->status.max_sp);
	merc.hp = fresh ? max_hp : cap_value(merc.hp, max_hp / 10, max_hp);
	merc.sp = fresh ? max_sp : cap_value(merc.sp, 0, max_sp);
	if (fresh && pc_readreg2(&sd, tactic_var) == Stay) pc_setreg2(&sd, tactic_var, Assist);
	return true;
}

// The owner gained or lost levels: the mercenary keeps up.
static void rescale(s_mercenary_data& md) {
	const auto model = mercenary_db.find(md.mercenary.class_);
	if (!model) return;
	md.db = scaled(*model, md.master->status.base_level);
	const int64 max_hp = md.db->status.max_hp;
	md.mercenary.hp = static_cast<int32>(std::max<int64>(1, max_hp * percent(md.battle_status) / 100));
	md.mercenary.sp = md.battle_status.sp;
	status_calc_mercenary(&md, SCO_FIRST);
	if (md.prev) clif_mercenary_info(md.master);
}

// First moment of a loaded or a new mercenary: its look and the last tactic its owner chose.
void equip(s_mercenary_data& md) {
	if (!managed(md)) return;
	status_set_viewdata(&md, look[role(md)]);
	md.cz.tactic = static_cast<int32>(cap_value(pc_readreg2(md.master, tactic_var), Assist, Stay));
	md.cz.moved = gettick();
}

// 1 on its way, 0 not now, -1 not enough zeny, -2 not on this map.
int32 hire(map_session_data& sd, int32 role, int32 grade, int32 minutes, int32 fee) {
	const int32 class_ = class_of(role, grade);
	const auto now = gettick();
	if (!class_ || minutes < 1 || minutes > max_minutes || fee < 1 || sd.md || sd.status.mer_id ||
		pc_isdead(&sd) || (sd.cz_merc_order.fee && DIFF_TICK(now, sd.cz_merc_order.sent) < 10000))
		return 0;
	if (sd.status.zeny < fee) return -1;
	if (banned(sd)) return -2;
	if (!mercenary_create(&sd, static_cast<uint16>(class_), minutes * 60000)) return 0;
	sd.cz_merc_order = { class_, fee, now };
	return 1;
}

// 1 renewed, 0 no such contract or it would run for too long, -1 not enough zeny.
int32 extend(map_session_data& sd, int32 minutes, int32 fee) {
	s_mercenary_data* md = sd.md;
	if (!md || !managed(*md) || minutes < 1 || fee < 1) return 0;
	const t_tick left = mercenary_get_lifetime(md);
	if (left <= 0 || left + minutes * 60000 > max_minutes * 60000) return 0;
	if (sd.status.zeny < fee) return -1;
	if (pc_payzeny(&sd, fee, LOG_TYPE_NPC)) return 0; // the purse is being saved right now
	mercenary_contract_stop(md);
	md->mercenary.life_time = left + minutes * 60000;
	md->contract_timer = add_timer(gettick() + md->mercenary.life_time, merc_contract_end, sd.id, 0);
	md->cz.warned = false;
	if (md->prev) clif_mercenary_info(&sd);
	return 1;
}

// ---- coming and going

static int32 forget(block_list* bl, va_list ap) {
	auto* mob = static_cast<mob_data*>(bl);
	if (mob->target_id == va_arg(ap, int32)) mob_unlocktarget(mob, gettick());
	return 0;
}

static void leave(s_mercenary_data& md, Away why) {
	map_foreachinmap(forget, md.m, BL_MOB, md.id);
	if (why == Fallen) status_change_clear(&md, 0);
	unit_remove_map(&md, why == Fallen ? CLR_DEAD : CLR_TELEPORT);
	md.ud.state.blockedmove = false; // set by CLR_DEAD; it will be back
}

static bool enter(s_mercenary_data& md) {
	map_session_data& sd = *md.master;
	md.m = sd.m;
	md.x = sd.x;
	md.y = sd.y;
	unit_calc_pos(&md, sd.x, sd.y, sd.ud.dir);
	md.x = md.ud.to_x;
	md.y = md.ud.to_y;
	if (map_addblock(&md)) return false;
	clif_spawn(&md);
	clif_mercenary_info(&sd);
	clif_mercenary_skillblock(&sd);
	status_calc_bl(&md, { SCB_SPEED });
	return true;
}

// Beaten: back in a minute, the contract goes on. The next think takes it off the map, because
// the blow that got it is still being worked out here.
bool fall(s_mercenary_data& md) {
	if (!managed(md)) return false;
	md.battle_status.hp = 1;
	if (md.cz.back <= gettick()) md.cz.back = gettick() + fallen_ms;
	return true;
}

// ---- orders

bool set_tactic(map_session_data& sd, int32 tactic) {
	s_mercenary_data* md = sd.md;
	if (!md || !managed(*md) || tactic < Assist || tactic > Stay) return false;
	pc_setreg2(&sd, tactic_var, tactic);
	md->cz.tactic = tactic;
	md->cz.focus = 0;
	md->cz.hold = 0;
	if (md->prev) {
		unit_stop_attack(md);
		unit_stop_walking(md, USW_FIXPOS | USW_RELEASE_TARGET);
	}
	return true;
}

// The client's own mercenary commands. The tactic stays in charge: a monster becomes the one to
// fight, a cell is walked to and held for a moment, "come back" is what we do anyway.
bool command(s_mercenary_data& md, int32 target, int16 x, int16 y) {
	if (!managed(md)) return false;
	if (target) {
		if (map_id2md(target)) focus(*md.master, target, true);
	} else if (x > 0 && y > 0 && check_distance_blxy(md.master, x, y, leash)) {
		unit_stop_attack(&md);
		if (unit_walktoxy(&md, x, y, 4)) md.cz.hold = gettick() + 4000;
	}
	return true;
}

// What the owner fights. An area skill hits a crowd: stay with the same one while it is among them.
void focus(map_session_data& sd, int32 mob_id, bool chosen) {
	if (!sd.md) return;
	State& st = sd.md->cz;
	const auto now = gettick();
	if (!chosen && st.focus != mob_id && DIFF_TICK(now, st.hit) < 1500)
		if (const mob_data* mob = map_id2md(st.focus); mob && mob->prev && mob->status.hp) return;
	st.focus = mob_id;
	st.hit = now;
}

int32 info(const map_session_data& sd, int32 type) {
	const s_mercenary_data* md = sd.md;
	if (!md || !managed(*md)) return 0;
	switch (type) {
		case 0: return role(*md);
		case 1: return grade(*md);
		case 2: return md->cz.tactic;
		case 3: return reason(*md);
		case 4: return static_cast<int32>(std::max<t_tick>(0, md->cz.back - gettick() + 999) / 1000);
		case 5: return percent(md->battle_status);
		case 6: return md->battle_status.sp * 100 / std::max<uint32>(md->battle_status.max_sp, 1);
		default: return 0;
	}
}

// ---- in battle

// Called last in the damage calculation, so hit, dodge and immunity still decide whether.
int64 strike(const block_list& src, const block_list& target, int64 damage, uint16 skill_id) {
	const auto& md = static_cast<const s_mercenary_data&>(src);
	if (damage <= 0 || target.type != BL_MOB || !managed(md)) return damage;
	int64 blow = power(md.db->lv) * (30 + 35 * grade(md)) / 100;
	if (role(md) != Damage) blow = blow / 4;
	else if (skill_id == MA_DOUBLE) blow = blow * 3 / 2;
	else if (skill_id == MA_SHARPSHOOTING) blow *= 3;
	else blow /= 2;
	blow = blow * static_cast<const mob_data&>(target).damagetaken / 100;
	return std::max<int64>(1, blow * rnd_value(90, 110) / 100);
}

int64 share(map_session_data& sd, block_list& src, int64 damage) {
	s_mercenary_data* md = sd.md;
	if (!md || role(*md) != Tank || !md->prev || md->m != sd.m || md->cz.tactic == Stay ||
		md->cz.back > gettick() || !check_distance_bl(&sd, md, spell_range))
		return damage;
	const int64 part = shared(grade(*md), damage);
	if (part <= 0) return damage;
	clif_damage(*md, *md, gettick(), 0, 0, part, 1, DMG_NORMAL, 0, false);
	battle_fix_damage(&src, md, part, 0, 0);
	return damage - part;
}

static bool spend(s_mercenary_data& md, uint32 sp) {
	if (md.battle_status.sp < sp) return false;
	status_zap(&md, 0, sp);
	return true;
}

// The owner first, then the party members in reach. Guarding means the owner only.
static std::vector<map_session_data*> wards(const s_mercenary_data& md) {
	map_session_data& sd = *md.master;
	std::vector<map_session_data*> list{ &sd };
	if (md.cz.tactic == Assist && sd.status.party_id)
		if (const party_data* p = party_search(sd.status.party_id))
			for (const auto& member : p->data)
				if (member.sd && member.sd != &sd && member.sd->m == md.m && member.sd->prev && !pc_isdead(member.sd))
					list.push_back(member.sd);
	return list;
}

// ---- the healer

struct Cure { uint16 skill; sc_type ends[3]; };
constexpr Cure cures[] = {
	{ MER_REGAIN, { SC_STUN, SC_SLEEP, SC_NONE } },
	{ MER_TENDER, { SC_FREEZE, SC_STONE, SC_STONEWAIT } },
	{ MER_RECUPERATE, { SC_SILENCE, SC_POISON, SC_DPOISON } },
	{ MER_BENEDICTION, { SC_CURSE, SC_BLIND, SC_NONE } },
	{ MER_COMPRESS, { SC_BLEEDING, SC_NONE, SC_NONE } },
	{ MER_MENTALCURE, { SC_CONFUSION, SC_NONE, SC_NONE } },
};

static bool cure(s_mercenary_data& md, block_list& target) {
	const status_change* sc = status_get_sc(&target);
	if (!sc || sc->empty()) return false;
	for (const auto& remedy : cures) {
		if (std::none_of(std::begin(remedy.ends), std::end(remedy.ends), [&](sc_type type) { return type != SC_NONE && sc->getSCE(type); }))
			continue;
		if (!spend(md, 10)) return false;
		for (const auto type : remedy.ends)
			if (type != SC_NONE) status_change_end(&target, type);
		clif_skill_nodamage(&md, target, remedy.skill, 1);
		return true;
	}
	return false;
}

static bool heals(block_list& target) {
	const status_change* sc = status_get_sc(&target);
	return !sc || sc->empty() || !(sc->getSCE(SC_BERSERK) || sc->getSCE(SC_SATURDAYNIGHTFEVER) || sc->getSCE(SC_NORECOVER_STATE));
}

static bool heal(s_mercenary_data& md, block_list& target, bool strong) {
	if (!spend(md, strong ? 50 : 20)) return false;
	int64 hp = healing(md.db->lv, grade(md), status_get_max_hp(&target));
	if (strong) hp = hp * 5 / 2;
	const status_change* sc = status_get_sc(&target);
	if (sc && sc->getSCE(SC_CRITICALWOUND)) hp -= hp * sc->getSCE(SC_CRITICALWOUND)->val2 / 100;
	clif_skill_nodamage(&md, target, AL_HEAL, static_cast<int32>(cap_value(hp, 1, INT_MAX)));
	status_skill_heal(&md, &target, hp);
	return true;
}

// Something on the target may keep a blessing off. That costs nothing, so the others get their turn.
static bool bless(s_mercenary_data& md, block_list& target, uint16 skill, uint16 lv, sc_type type, uint32 sp) {
	if (md.battle_status.sp < sp || !sc_start(&md, &target, type, 100, lv, skill_get_time(skill, lv))) return false;
	spend(md, sp);
	clif_skill_nodamage(&md, target, skill, lv, true);
	return true;
}

static void tend(s_mercenary_data& md, t_tick now) {
	map_session_data& sd = *md.master;
	State& st = md.cz;
	const int32 n = grade(md);
	if (now < st.act || !status_check_skilluse(&md, &md, AL_HEAL, 0)) return;

	std::vector<map_session_data*> people = wards(md);
	people.erase(std::remove_if(people.begin(), people.end(), [&](map_session_data* who) {
		return !check_distance_bl(&md, who, spell_range); }), people.end());

	// Whoever is hurt most, but the owner before anyone else when it gets serious.
	block_list* hurt = nullptr;
	int32 low = 100;
	for (auto* who : people) {
		const int32 hp = percent(who->battle_status);
		if (hp >= (who == &sd ? 80 : 70) || hp >= low || !heals(*who)) continue;
		hurt = who;
		low = hp;
		if (who == &sd && hp < 50) break;
	}
	if (const int32 hp = percent(md.battle_status); hp < 50 && hp < low && (!hurt || low >= 50)) {
		hurt = &md;
		low = hp;
	}

	const bool strong = hurt && low < 35 && now >= st.burst;
	if (strong && heal(md, *hurt, true)) {
		st.burst = now + 15000;
		st.act = now + 1000;
		return;
	}
	if (now >= st.cure)
		for (auto* who : people)
			if (cure(md, *who)) {
				st.cure = now + 7500 - 1500 * n;
				st.act = now + 500;
				return;
			}
	const bool sd_near = !people.empty() && people.front() == &sd;
	if (n >= 2 && sd_near && percent(sd.battle_status) < 50 && now >= st.shield &&
		!sd.sc.getSCE(SC_KYRIE) && !sd.sc.getSCE(SC_ASSUMPTIO) && bless(md, sd, MER_KYRIE, 10, SC_KYRIE, 35)) {
		st.shield = now + 40000;
		st.act = now + 1000;
		return;
	}
	if (hurt && now >= st.mend && heal(md, *hurt, false)) {
		st.mend = now + 3500 - 500 * n; // only the small heals wait this long, not an emergency
		st.act = now + 800;
		return;
	}
	if (now < st.buff || md.battle_status.sp * 10 < md.battle_status.max_sp * 3) return;
	struct { uint16 skill, lv; sc_type type; uint32 sp; int32 grade; } const boons[] = {
		{ MER_BLESSING, 10, SC_BLESSING, 25, 1 },
		{ MER_INCAGI, 10, SC_INCREASEAGI, 20, 1 },
		{ MER_MAGNIFICAT, 5, SC_MAGNIFICAT, 35, 3 },
	};
	for (auto* who : people)
		for (const auto& boon : boons) {
			if (n < boon.grade || who->sc.getSCE(boon.type) || !bless(md, *who, boon.skill, boon.lv, boon.type, boon.sp)) continue;
			st.act = now + 1000;
			return;
		}
	st.buff = now + 3000;
}

// ---- the fighters

static int32 collect(block_list* bl, va_list ap) {
	auto* mob = static_cast<mob_data*>(bl);
	if (mob->target_id && mob->status.hp) va_arg(ap, std::vector<mob_data*>*)->push_back(mob);
	return 0;
}

static bool enemy(s_mercenary_data& md, mob_data* mob) {
	return mob && mob->prev && mob->m == md.m && mob->status.hp && check_distance_bl(md.master, mob, leash) &&
		battle_check_target(&md, mob, BCT_ENEMY) > 0 && status_check_visibility(&md, mob, false);
}

// A monster on its way to a tank does not turn to whoever stands closer.
bool holds(const block_list* target) {
	return target && target->type == BL_MER && role(*static_cast<const s_mercenary_data*>(target)) == Tank;
}

// Call the monsters that are after our side. Bosses listen half of the time.
static void roar(s_mercenary_data& md, t_tick now) {
	State& st = md.cz;
	const int32 n = grade(md);
	if (now < st.act || md.battle_status.sp < 15 || !status_check_skilluse(&md, &md, MER_PROVOKE, 0)) return;
	std::vector<mob_data*> mobs;
	map_foreachinallrange(collect, &md, st.tactic == Guard ? 5 : spell_range, BL_MOB, &mobs);
	const auto ours = wards(md);
	int32 called = 0;
	for (auto* mob : mobs) {
		if (std::none_of(ours.begin(), ours.end(), [&](map_session_data* who) { return who->id == mob->target_id; }) || !enemy(md, mob))
			continue;
		if (!called) spend(md, 15);
		const bool heeds = !status_has_mode(&mob->status, MD_STATUSIMMUNE) || rnd_chance(50, 100);
		clif_skill_nodamage(&md, *mob, MER_PROVOKE, 10, heeds);
		if (heeds) {
			mob->target_id = md.id;
			mob->state.aggressive = 0; // as Provoke does to an angry one, or it goes for the closest again
			if (mob->state.skillstate == MSS_FOLLOW) mob_setstate(*mob, MSS_RUSH);
			mob->attacked_id = mob->norm_attacked_id = 0;
		}
		if (++called >= (n == 3 ? 8 : 1 + 2 * n)) break;
	}
	st.act = now + (called ? 7000 - 1000 * n : think_ms * 2);
}

static mob_data* foe(s_mercenary_data& md, t_tick now) {
	map_session_data& sd = *md.master;
	State& st = md.cz;
	if (sd.ud.attacktimer != INVALID_TIMER && map_id2md(sd.ud.target)) focus(sd, sd.ud.target, true);
	if (mob_data* mob = st.focus ? map_id2md(st.focus) : nullptr; enemy(md, mob) &&
		(DIFF_TICK(now, st.hit) < 8000 || mob->target_id == sd.id || mob->target_id == md.id))
		return mob;
	st.focus = 0;
	// Otherwise whoever attacks us, unless the owner fell asleep: this is no way to train unattended.
	if (DIFF_TICK(last_tick, sd.idletime) >= 60) return nullptr;
	std::vector<mob_data*> mobs;
	map_foreachinallrange(collect, &sd, spell_range, BL_MOB, &mobs);
	mob_data* near = nullptr;
	for (auto* mob : mobs)
		if ((mob->target_id == sd.id || mob->target_id == md.id) && enemy(md, mob) &&
			(!near || distance_bl(&md, mob) < distance_bl(&md, near)))
			near = mob;
	return near;
}

static bool shoot(s_mercenary_data& md, const mob_data& mob, t_tick now) {
	State& st = md.cz;
	const bool aimed = now >= st.burst && md.battle_status.sp > 30;
	if (now < st.act || DIFF_TICK(md.ud.canact_tick, now) > 0 || md.battle_status.sp <= 12) return false;
	// Blows do not break the aim, or it would never shoot with a monster at its side.
	if (!unit_skilluse_id2(&md, mob.id, aimed ? MA_SHARPSHOOTING : MA_DOUBLE, aimed ? 5 : 10, aimed ? 800 : 0, 0, false)) {
		st.act = now + 1000;
		return false;
	}
	if (aimed) st.burst = now + 12000;
	st.act = now + 2100 - 300 * grade(md);
	return true;
}

static bool fight(s_mercenary_data& md, t_tick now) {
	const bool guard = md.cz.tactic == Guard;
	if (role(md) == Tank) roar(md, now);
	mob_data* mob = foe(md, now);
	const int32 range = status_get_range(&md);
	const bool near = mob && battle_check_range(&md, mob, range);
	if (!mob || (guard && !near)) {
		if (md.ud.target || md.ud.attacktimer != INVALID_TIMER) unit_stop_attack(&md);
		return false;
	}
	if (near) {
		if (role(md) == Damage && shoot(md, *mob, now)) return true;
		if ((md.ud.attacktimer == INVALID_TIMER || md.ud.target != mob->id) && DIFF_TICK(md.ud.canact_tick, now) <= 0)
			unit_attack(&md, mob->id, guard ? 0 : 1);
		return true;
	}
	if (md.ud.walktimer != INVALID_TIMER && md.ud.target_to == mob->id) return true;
	return unit_walktobl(&md, mob, range, 2) != 0;
}

// ---- walking

static void follow(s_mercenary_data& md, t_tick now) {
	map_session_data& sd = *md.master;
	State& st = md.cz;
	const int32 near = st.tactic == Guard ? 1 : 3;
	const bool still = md.x == st.x && md.y == st.y;
	st.x = md.x;
	st.y = md.y;
	if (!still || check_distance_bl(&sd, &md, near) || !unit_can_move(&md)) st.moved = now;
	if (check_distance_bl(&sd, &md, near)) return;
	if (DIFF_TICK(now, st.moved) >= 2500) { // no way through: appear beside the owner
		st.moved = now;
		unit_warp(&md, sd.m, sd.x, sd.y, CLR_TELEPORT);
		return;
	}
	if (md.ud.walktimer != INVALID_TIMER && md.ud.target_to == sd.id) return;
	if (md.battle_status.speed != status_get_speed(&sd)) status_calc_bl(&md, { SCB_SPEED });
	unit_walktobl(&md, &sd, near, 0);
}

static void think(s_mercenary_data& md, t_tick now) {
	map_session_data& sd = *md.master;
	State& st = md.cz;
	if (mercenary_get_lifetime(&md) < 50) return; // over this very moment
	if (md.db->lv != sd.status.base_level) rescale(md);
	const Away why = reason(md);
	if (why != st.away) {
		static const char* const labels[] = { "OnBack", "OnFallen", "OnOwnerDead", "OnBanned" };
		tell(sd, labels[why]);
		st.away = why;
		if (why == Here && std::exchange(st.back, 0)) { // on its feet again
			md.battle_status.hp = std::max(md.battle_status.hp, md.battle_status.max_hp / 2);
			mercenary_heal(&md, 1, 0); // shows it
		}
	}
	if (why) {
		if (md.prev) leave(md, why);
		return;
	}
	if (!md.prev && !enter(md)) return;
	if (!st.warned && mercenary_get_lifetime(&md) < 5 * 60000) {
		st.warned = true;
		tell(sd, "OnEnding");
	}
	const bool busy = st.tactic == Stay || md.ud.skilltimer != INVALID_TIMER || (role(md) != Healer && fight(md, now));
	if (!busy && role(md) == Healer) tend(md, now);
	if (busy || now < st.hold) st.moved = now; // standing still on purpose, not stuck
	else follow(md, now);
}

static TIMER_FUNC(think_timer) {
	s_mapiterator* iter = mapit_getallusers();
	for (auto* sd = reinterpret_cast<map_session_data*>(mapit_first(iter)); mapit_exists(iter); sd = reinterpret_cast<map_session_data*>(mapit_next(iter)))
		if (sd->md && managed(*sd->md) && sd->state.active && sd->prev && sd->m >= 0)
			think(*sd->md, tick);
	mapit_free(iter);
	return 0;
}

void init() {
	add_timer_func_list(think_timer, "cz_merc::think_timer");
	add_timer_interval(gettick() + think_ms, think_timer, 0, 0, think_ms);
}

} // namespace cz_merc
