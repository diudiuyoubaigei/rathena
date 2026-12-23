// Copyright (c) rAthena Dev Teams - Licensed under GNU GPL
// For more information, see LICENCE in the main folder

#ifndef CZ_INSTANCE_HPP
#define CZ_INSTANCE_HPP

#include <cstdint>

class map_session_data;
struct mob_data;

namespace cz_instance {

struct Rates {
	std::uint8_t hp, damage;
};

constexpr Rates rates(unsigned members) {
	switch (members) {
		case 1: return {55, 75};
		case 2: return {70, 85};
		case 3: return {85, 95};
		default: return {100, 100}; // No confirmed participants, or a full party.
	}
}

// Preserve misses, healing and at least one HP/damage. Avoid overflowing int64.
constexpr std::int64_t scale(std::int64_t value, unsigned percent) {
	if (value <= 0 || percent >= 100)
		return value;
	const auto result = value / 100 * percent + value % 100 * percent / 100;
	return result > 0 ? result : 1;
}

// Recheck the server switch, leader and live instance both before and after the menu.
bool can_select(const map_session_data& leader, std::int32_t instance_id);
bool select_friends(const map_session_data& leader, std::int32_t instance_id, bool friends);
bool friends_selected(std::int32_t instance_id);
unsigned locked_members(std::int32_t instance_id);

// Only for the caller standing in their own reviewed party instance. The most
// recent lock is NOT a live headcount or a promise about earlier spawns.
struct Report {
	enum State { None, Original, AwaitRoute, Quick, Waiting, Locked } state = None;
	unsigned stage = 0, members = 0;
};
Report report(const map_session_data& sd);

// Zero means do not grant the old bonus, including non-combat/unknown instances.
unsigned legacy_members(const map_session_data& sd);
void expire_legacy(map_session_data& sd, unsigned keep_members = 0);
inline bool legacy_allowed(const map_session_data& sd) { return legacy_members(sd) != 0; }

// Call once on a fresh spawn, after status_calc_mob(SCO_FIRST), before map_addblock.
void on_spawn(mob_data& md);
// Ordinary monster -> player attacks only. Never pass fixed/script/skill damage.
std::int64_t normal_damage(const mob_data& md, std::int64_t damage);

} // namespace cz_instance

#endif /* CZ_INSTANCE_HPP */
