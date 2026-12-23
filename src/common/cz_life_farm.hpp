// Copyright (c) rAthena Dev Teams - Licensed under GNU GPL
#pragma once
#include <common/cz_checkpoint.hpp>
#include <common/cz_life_rules.hpp>
#include <iterator>

namespace cz_save {
static_assert(std::size(cz_life::rules::crops) == 9);
// The real, non-instanced NPC. The map also applies its configured AREA_SIZE.
constexpr char farm_map[] = "prontera";
constexpr int32 farm_x = 164, farm_y = 185, farm_range = 15;
inline bool farm_near(int32 x, int32 y) {
	return x >= farm_x-farm_range && x <= farm_x+farm_range &&
		y >= farm_y-farm_range && y <= farm_y+farm_range;
}
// Explicit inventory policy for the nine ordinary healing items in both DBs.
// A new crop must be admitted here as well as in the generated economy.
inline uint32 farm_unit_weight(t_itemid id) {
	switch (id) {
		case 512: case 513: case 514: case 515: case 516: case 535: case 578: case 582: return 20;
		case 568: return 40;
		default: return 0;
	}
}
inline bool farm_plain(const item& it) {
	item plain{};
	plain.nameid = it.nameid;
	plain.identify = 1;
	plain.amount = it.amount;
	return farm_unit_weight(it.nameid) && it.amount > 0 && it.amount <= MAX_AMOUNT && equivalent(it,plain);
}
inline bool farm_yield(uint32 id, bool watered, uint16 amount) {
	for (const auto& crop : cz_life::rules::crops) {
		if (id != crop.id) continue;
		// Integer watering rounds down; not every value between the bounds is possible.
		for (uint32 base=crop.low; base<=crop.high; ++base)
			if (amount == (watered ? base*13/10 : base)) return true;
	}
	return false;
}
inline bool valid_farm(const FarmIntent& f) {
	const auto& k = f.key;
	if (!k.aid || !k.cid || !k.epoch || k.epoch >= UINT64_MAX-1 || !k.operation ||
		k.operation >= UINT64_MAX-1 || k.expected >= UINT64_MAX-1 ||
		f.protocol != farm_protocol || f.pack_version >= UINT64_MAX-1 || f.wallet < 0 ||
		f.wallet > MAX_ZENY || !f.capacity || f.slot > 3) return false;
	for (size_t i=0; i<std::size(cz_life::rules::crops); ++i) {
		const auto& limit = f.limits[i];
		if (limit.id != cz_life::rules::crops[i].id || !limit.maximum || limit.maximum > MAX_AMOUNT ||
			!limit.weight || limit.weight != farm_unit_weight(limit.id)) return false;
	}
	unsigned mask = 0;
	for (unsigned i=0; i<3; ++i) {
		if (f.rounds[i] >= UINT64_MAX-1) return false;
		if (f.rounds[i]) mask |= 1u << i;
	}
	if (f.action == FarmAction::status) return !f.slot && !mask && !f.choice;
	if (f.action == FarmAction::harvest) return !f.slot && !f.choice && mask;
	if (!f.slot || mask != (1u << (f.slot-1))) return false;
	if (f.action == FarmAction::start) return f.choice && f.choice <= std::size(cz_life::rules::crops);
	return !f.choice && (f.action == FarmAction::water || f.action == FarmAction::uproot || f.action == FarmAction::claim);
}
inline bool farm_credit(const FarmIntent& f, int8 code) {
	return code == 1 && (f.action == FarmAction::claim || f.action == FarmAction::harvest);
}
inline bool farm_empty_plots(const FarmReply& a) {
	const FarmPlot empty{};
	for (const auto& plot : a.plots) if (std::memcmp(&plot,&empty,sizeof(plot))) return false;
	return true;
}
// An explicit pre-write refusal or a fenced lookup of both ledgers can end
// the wait without advancing the revision. A stale writer is never a refusal.
inline bool farm_not_committed(const FarmIntent& f, const FarmReply& a, uint32 crc, bool queried) {
	if (!same(f.key,a.key) || a.protocol != farm_protocol || a.checksum != crc || a.code != -1 ||
		a.revision != f.key.expected || a.pack_version != f.pack_version || !farm_empty_plots(a)) return false;
	if (queried) return a.result == Result::absent && a.wallet == -1;
	return (a.result == Result::unavailable && a.wallet == -1) ||
		(a.result == Result::denied && a.wallet == f.wallet);
}
// Validate both a fresh reply and one recovered from the two durable ledgers.
inline bool valid_farm_reply(const FarmIntent& f, const FarmReply& a, uint32 crc) {
	if (!valid_farm(f) || a.result != Result::committed || a.protocol != farm_protocol ||
		!same(f.key,a.key) || a.checksum != crc || a.revision != f.key.expected+1 ||
		!a.code || a.code < -4 || a.code > 2) return false;
	if (a.code < 0) {
		// Only the decision advanced the account revision. No view, credit or debit.
		if (!farm_empty_plots(a)) return false;
		if (a.code == -2 && (f.action != FarmAction::start ||
			uint32(f.wallet) >= cz_life::rules::crops[f.choice-1].price)) return false;
		if (a.code == -4 && f.action == FarmAction::status) return false;
		return a.wallet == f.wallet && a.pack_version == f.pack_version;
	}
	const bool collecting = f.action == FarmAction::claim || f.action == FarmAction::harvest;
	const bool credit = farm_credit(f,a.code);
	const int64 charge = a.code == 1 && f.action == FarmAction::start ? cz_life::rules::crops[f.choice-1].price : 0;
	if ((a.code == 2 && !collecting) || a.pack_version != f.pack_version + credit ||
		a.wallet < 0 || int64(f.wallet) - charge != a.wallet) return false;
	for (unsigned i=0; i<3; ++i) {
		const auto& p = a.plots[i];
		if (p.round >= UINT64_MAX-1 || p.watered > 1 || (!p.crop && (p.left || p.due || p.watered)) ||
			(p.due && p.left) || bool(p.gain) != (credit && f.rounds[i])) return false;
		if (p.crop) {
			bool known = false;
			for (const auto& c : cz_life::rules::crops) if (p.crop == c.id && p.round &&
				p.left <= c.hours*3600 && (!p.due || farm_yield(p.crop,p.watered,p.due))) known = true;
			if (!known) return false;
		}
		if (!f.rounds[i]) continue;
		if (p.round != f.rounds[i]) return false;
		if (a.code == 2 && !p.due) return false;
		if (a.code == 1 && (collecting || f.action == FarmAction::uproot) && p.crop) return false;
		if (f.action == FarmAction::start && (p.crop != cz_life::rules::crops[f.choice-1].id || p.watered || p.due)) return false;
		if (f.action == FarmAction::water && !p.watered) return false;
	}
	return true;
}
// Bind the wire reply to the authoritative dialogue view, never to @ variables.
inline bool farm_transition(const FarmIntent& f, const FarmReply& a, const std::array<FarmPlot,3>& before) {
	if (a.code < 0 || f.action == FarmAction::status) return true;
	for (unsigned i=0; i<before.size(); ++i) {
		const auto& old = before[i];
		const auto& now = a.plots[i];
		if (!f.rounds[i]) {
			if (now.round != old.round || now.crop != old.crop || now.watered != old.watered || now.due != old.due) return false;
		} else if (f.action == FarmAction::start) {
			if (old.crop || old.round == UINT64_MAX || old.round+1 != now.round) return false;
		} else {
			if (!old.crop || old.round != now.round) return false;
			if (f.action == FarmAction::water) {
				if (!old.left || old.watered || now.crop != old.crop || now.due) return false;
			} else if (f.action == FarmAction::uproot) {
				if (!old.left) return false;
			} else {
				const uint16 quantity = a.code == 2 ? now.due : now.gain;
				if (old.left || !farm_yield(old.crop,old.watered,quantity) || (old.due && old.due != quantity) ||
					(a.code == 2 && (now.crop != old.crop || now.watered != old.watered))) return false;
			}
		}
	}
	return true;
}
} // namespace cz_save
