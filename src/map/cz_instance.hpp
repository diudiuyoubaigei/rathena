// Copyright (c) rAthena Dev Teams - Licensed under GNU GPL
// For more information, see LICENCE in the main folder

#ifndef CZ_INSTANCE_HPP
#define CZ_INSTANCE_HPP

#include <cstdint>

class map_session_data;
struct mob_data;

// Friends mode: a party instance whose monsters are sized for the players inside.
namespace cz_instance {

struct Rates {
	std::uint8_t hp, damage;
};

constexpr Rates rates(unsigned members) {
	switch (members) {
		case 1: return {55, 75};
		case 2: return {70, 85};
		case 3: return {85, 95};
		default: return {100, 100};
	}
}

// Preserve misses, healing and at least one HP/damage. Avoid overflowing int64.
constexpr std::int64_t scale(std::int64_t value, unsigned percent) {
	if (value <= 0 || percent >= 100)
		return value;
	const auto result = value / 100 * percent + value % 100 * percent / 100;
	return result > 0 ? result : 1;
}

// Rounded up, so that scale(unscale(x)) is x again.
constexpr std::int64_t unscale(std::int64_t value, unsigned percent) {
	if (value <= 0 || !percent || percent >= 100)
		return value;
	return value / percent * 100 + (value % percent * 100 + percent - 1) / percent;
}

enum class Mode { None, Original, Friends };

// Ask whoever just opened this instance, once the current dialogue is over.
void ask(std::int32_t char_owner, std::int32_t instance_id);
// The party leader or the opener may switch friends mode on, at any time and only once.
// Loading: allowed, but this client cannot show a menu yet. AskLeader: somebody else may.
enum class Offer { No, Yes, Active, Loading, AskLeader };
Offer offer(const map_session_data& sd, std::int32_t instance_id);
bool enable(const map_session_data& sd, std::int32_t instance_id);

// members: the head count last used on this player's map, 0 before the first monster there.
struct Report {
	Mode mode = Mode::None;
	unsigned members = 0;
};
Report report(const map_session_data& sd);
// Players inside right now in friends mode, otherwise 0. For puzzles that need several people.
unsigned people(std::int32_t instance_id);

// On every spawn, after status_calc_mob(SCO_FIRST) and before map_addblock.
void on_spawn(mob_data& md);
// The monster is about to be hurt or has just attacked: size it now if nobody was inside when it spawned.
void on_contact(mob_data& md);
// After status_calc_mob has reset the status of a living monster.
void on_recalc(mob_data& md);
// Ordinary monster -> player attacks only. Never pass fixed/script/skill damage.
std::int64_t normal_damage(mob_data& md, std::int64_t damage);

// The scripts of a dungeon are written for the original HP (phases, heals, set values):
// npc_id sees and sets original numbers there, every other script the real ones.
std::int64_t hp_to_script(std::int32_t npc_id, const mob_data& md, std::int64_t hp);
std::int64_t hp_from_script(std::int32_t npc_id, const mob_data& md, std::int64_t hp);

// Dungeon scripts give their monsters English names: shows the Chinese one of the monster database instead.
const char* monster_name(std::int16_t m, const char* name);

} // namespace cz_instance

#endif /* CZ_INSTANCE_HPP */
