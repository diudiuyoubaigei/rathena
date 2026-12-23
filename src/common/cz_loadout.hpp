// Copyright (c) rAthena Dev Teams - Licensed under GNU GPL
#ifndef CZ_COMMON_LOADOUT_HPP
#define CZ_COMMON_LOADOUT_HPP

#include <algorithm>
#include <array>
#include <bitset>
#include <functional>
#include <optional>
#include <string>
#include <utility>
#include <vector>

#include <common/mmo.hpp>

// Shared value types, not packet layouts. Check field widths before narrowing wire values.
namespace cz_loadout {

inline constexpr uint32 slot_count = 5;
inline constexpr uint32 name_bytes = 48;
inline constexpr uint32 cooldown_ms = 30000;
inline constexpr uint32 regular = EQP_HEAD_TOP | EQP_HEAD_MID | EQP_HEAD_LOW | EQP_HAND_R |
	EQP_HAND_L | EQP_ARMOR | EQP_GARMENT | EQP_SHOES | EQP_ACC_RL;
inline constexpr uint32 costume = EQP_COSTUME_HEAD_TOP | EQP_COSTUME_HEAD_MID |
	EQP_COSTUME_HEAD_LOW | EQP_COSTUME_GARMENT;
inline constexpr uint32 shadow = EQP_SHADOW_ARMOR | EQP_SHADOW_WEAPON | EQP_SHADOW_SHIELD |
	EQP_SHADOW_SHOES | EQP_SHADOW_ACC_RL;
inline constexpr uint32 gear_positions = regular | costume | shadow;
inline constexpr size_t gear_count = 20;
inline constexpr uint32 reroll_positions = regular & ~(EQP_HEAD_MID | EQP_HEAD_LOW);
static_assert(MAX_ITEM_RDM_OPT == 5, "Review the loadout schema if option capacity changes");

enum class Result : uint8 {
	ok, invalid, denied, stale, missing, no_uid, conflict, over_limit, cooldown,
	pending, bad_pool, insufficient, failed, corrupt, database, closed
};

enum class Action { save, preview, activate };
enum class RollAction { preview, draw, replace };
enum class Decision { keep = 1, replace = 2 };

struct Expected {
	int32 job = -1; // Exact status.class_ (including JOB_NOVICE == 0), not class masks.
	uint64 state_version = UINT64_MAX; // Initial checkpoint revision 0 is valid.
};

struct Ref {
	uint32 number = 0; // 1..5; {0,0} means no selection.
	uint64 revision = 0; // 0 on a numbered slot means create only.
};

struct Investment {
	uint16 id = 0;
	uint8 level = 0;
};

using Stats = std::array<uint16, 6>;
struct Build {
	Stats base{}; // STR AGI VIT INT DEX LUK, not derived battle stats
	Stats trait{}; // POW STA WIS SPL CON CRT
	std::vector<Investment> skills;
	uint32 wardrobe = 0; // Optional link in the same job. Activation pins its revision too.
};

// Match pc_resetskill: map excludes non-refundable quest/wedding/spirit/fixed skills.
using InvestedSkill = std::function<bool(uint16)>;
// A temporarily boosted skill stores its underlying permanent level in the flag.
template<class Invested>
inline Build capture_build(const mmo_charstatus& character, Invested invested) {
	Build build;
	build.base = {character.str, character.agi, character.vit, character.int_, character.dex, character.luk};
	build.trait = {character.pow, character.sta, character.wis, character.spl, character.con, character.crt};
	for (const auto& skill : character.skill) {
		uint8 level = skill.flag == SKILL_FLAG_PERMANENT ? skill.lv : 0;
		if (skill.flag >= SKILL_FLAG_REPLACED_LV_0)
			level = static_cast<uint8>(skill.flag - SKILL_FLAG_REPLACED_LV_0);
		if (level && skill.lv && skill.id && invested(skill.id))
			build.skills.push_back({skill.id, level});
	}
	return build;
}

struct Points {
	uint32 status = 0, trait = 0, skill = 0;
};

struct Limits {
	Stats base_cap{}, trait_cap{};
	Points total; // Current spendable totals including invested points, never old unspent balances.
};

inline Result shape(const Build& build) {
	if (build.wardrobe > slot_count || build.skills.size() > MAX_SKILL)
		return Result::over_limit;
	for (auto value : build.base)
		if (!value)
			return Result::invalid;
	std::bitset<HM_SKILLBASE> seen;
	for (const auto& skill : build.skills) {
		if (!skill.id || skill.id >= HM_SKILLBASE || !skill.level || seen[skill.id])
			return Result::invalid;
		seen.set(skill.id);
	}
	return Result::ok;
}

// Mirrors pc_need_status_point / pc_need_trait_point. Map must separately check the
// actual skill tree, prerequisites, job advancement, rank and learned/granted flags.
inline Result remaining_points(const Build& build, const Limits& limits, Points& out) {
	const auto result = shape(build);
	if (result != Result::ok)
		return result;
	Points left = limits.total;
	for (size_t i = 0; i < build.base.size(); ++i) {
		if (build.base[i] > limits.base_cap[i] || build.trait[i] > limits.trait_cap[i] ||
			build.trait[i] > left.trait)
			return Result::over_limit;
		left.trait -= build.trait[i];
		for (uint32 low = 1; low < build.base[i]; ++low) {
#ifdef RENEWAL_STAT
			const uint32 cost = low < 100 ? 2 + (low - 1) / 10 : 16 + 4 * ((low - 100) / 5);
#else
			const uint32 cost = 1 + (low + 9) / 10;
#endif
			if (cost > left.status)
				return Result::over_limit;
			left.status -= cost;
		}
	}
	for (const auto& skill : build.skills) {
		if (skill.level > left.skill)
			return Result::over_limit;
		left.skill -= skill.level;
	}
	out = left;
	return Result::ok;
}

struct Gear {
	uint64 uid = 0, version = 0;
	t_itemid nameid = 0; // Consistency check only; NEVER a lookup key.
	uint32 positions = 0; // One entry for a multi-position item, with the complete EQP mask.
};
using Wardrobe = std::vector<Gear>;
using ItemVersion = std::function<uint64(const item&)>; // Stable server revision; 0 = unknown.

inline Result shape(const Wardrobe& gear) {
	if (gear.size() > gear_count)
		return Result::over_limit;
	uint32 occupied = 0;
	for (size_t i = 0; i < gear.size(); ++i) {
		const Gear& piece = gear[i];
		if (!piece.uid)
			return Result::no_uid;
		if (!piece.version || !piece.nameid || !piece.positions || (piece.positions & ~gear_positions))
			return Result::invalid;
		if (((piece.positions & regular) && (piece.positions & ~regular)) ||
			((piece.positions & costume) && (piece.positions & ~costume)) ||
			(piece.positions & occupied) || (piece.positions & EQP_ACC_RL) == EQP_ACC_RL ||
			(piece.positions & EQP_SHADOW_ACC_RL) == EQP_SHADOW_ACC_RL)
			return Result::conflict;
		for (size_t j = 0; j < i; ++j)
			if (gear[j].uid == piece.uid)
				return Result::conflict;
		occupied |= piece.positions;
	}
	return Result::ok;
}

inline Result exact_item(const s_storage& inventory, uint64 uid, const item*& out) {
	out = nullptr;
	if (!uid)
		return Result::no_uid;
	if (inventory.type != TABLE_INVENTORY || inventory.stor_id || inventory.amount > MAX_INVENTORY)
		return Result::invalid;
	for (const item& entry : inventory.u.items_inventory) {
		if (entry.unique_id != uid)
			continue;
		if (out || !entry.nameid || entry.amount != 1)
			return Result::conflict;
		out = &entry;
	}
	return out ? Result::ok : Result::missing;
}

// Full snapshot of gear, not ammo/consumables. Empty positions intentionally unequip.
inline Result capture_wardrobe(const s_storage& inventory, const ItemVersion& version, Wardrobe& out) {
	if (inventory.type != TABLE_INVENTORY || inventory.stor_id || inventory.amount > MAX_INVENTORY || !version)
		return Result::denied;
	Wardrobe gear;
	for (const item& entry : inventory.u.items_inventory) {
		if (!entry.equip || entry.equip == EQP_AMMO)
			continue;
		const item* found;
		auto result = exact_item(inventory, entry.unique_id, found);
		if (result != Result::ok)
			return result;
		gear.push_back({entry.unique_id, version(entry), entry.nameid, entry.equip});
	}
	const auto result = shape(gear);
	if (result == Result::ok)
		out = std::move(gear);
	return result;
}

template<class T> struct Slot {
	Ref ref;
	std::string name;
	T data;
};
using BuildSlot = Slot<Build>;
using WardrobeSlot = Slot<Wardrobe>;

struct Fee {
	uint32 zeny = 0;
	t_itemid stone = 0;
	uint32 amount = 0;
};

inline constexpr bool same_fee(Fee a, Fee b) {
	return a.zeny == b.zeny && a.stone == b.stone && a.amount == b.amount;
}

// Trusted, freshly evaluated by the native hook, never deserialized from a client.
struct SwitchState {
	bool town = false, home = false, out_of_combat = false, trade_free = false, no_in_flight = false;
	constexpr bool allowed() const { return (town || home) && out_of_combat && trade_free && no_in_flight; }
};

struct SkillDelta { uint16 id; int16 levels; };
struct Changes {
	std::array<int32, 6> base{}, trait{}; // target minus actual investment
	std::vector<SkillDelta> skills;
	Wardrobe remove, equip; // complete UID masks, including explicit removals to empty slots
};

// Both snapshots must have passed shape(). Include skills removed entirely.
inline void diff(const Build& from, const Build& to, Changes& changes) {
	for (size_t i = 0; i < from.base.size(); ++i) {
		changes.base[i] = int32(to.base[i]) - from.base[i];
		changes.trait[i] = int32(to.trait[i]) - from.trait[i];
	}
	std::array<int16, HM_SKILLBASE> levels{};
	for (auto skill : from.skills)
		levels.at(skill.id) -= skill.level;
	for (auto skill : to.skills)
		levels.at(skill.id) += skill.level;
	changes.skills.clear();
	for (uint16 id = 1; id < levels.size(); ++id)
		if (levels[id])
			changes.skills.push_back({id, levels[id]});
}

inline Wardrobe difference(const Wardrobe& from, const Wardrobe& to) {
	Wardrobe result;
	for (const auto& piece : from) {
		const auto same = [&](const Gear& other) {
			return piece.uid == other.uid && piece.positions == other.positions;
		};
		if (std::none_of(to.begin(), to.end(), same))
			result.push_back(piece);
	}
	return result;
}

struct Selection {
	std::optional<BuildSlot> build;
	std::optional<WardrobeSlot> wardrobe;
	Changes changes;
	Fee fee; // Native switch cost, confirmed again at activation.
	Points remaining; // Valid after approval, only when build is present.
	uint64 wait_ms = 0;
};

using Options = std::array<s_item_randomoption, MAX_ITEM_RDM_OPT>;
inline bool same_options(const Options& a, const Options& b) {
	for (size_t i = 0; i < a.size(); ++i)
		if (a[i].id != b[i].id || a[i].value != b[i].value || a[i].param != b[i].param)
			return false;
	return true;
}

struct RollRequest {
	uint64 uid = 0, version = 0;
	uint32 position = 0; // One EQP bit from reroll_positions, not the EQI index.
	uint32 locks = 0; // Bit i locks option i at that same index.
};

struct Eligibility {
	uint32 type = IT_UNKNOWN; // Confirmed by map item_db, not supplied by a player.
	uint32 potential = 0; // Stable server policy for this equipment, 1..5.
	bool legacy = false; // Original 50/35/15% group, capacity 3, no locks. Server policy only.
};

struct Quote {
	RollRequest request;
	t_itemid nameid = 0;
	uint32 equipped = 0; // Complete occupied mask; request.position selects one legacy NPC slot.
	Eligibility rules;
	Options original{};
	uint32 budget = 0, locked_strength = 0;
	Fee fee;
};

struct Reservation { uint64 uid, version, token; };
struct WardrobeRef { uint32 job; Ref slot; uint32 positions; };
struct UidReferences {
	std::vector<WardrobeRef> wardrobes; // Soft references, including obsolete versions.
	bool pending = false; // Hard reservation, even when the service is closed.
};

struct Pending {
	uint64 token = 0; // Unique draw, not just the (possibly unchanged) equipment revision.
	Quote quote;
	Options candidate{};
};

} // namespace cz_loadout
#endif // CZ_COMMON_LOADOUT_HPP
