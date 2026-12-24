// Copyright (c) rAthena Dev Teams - Licensed under GNU GPL
// For more information, see LICENCE in the main folder

// Mercenaries hired from the city guide. They are scaled to their owner and the map server
// itself runs them, so they behave the same with any client. Scroll mercenaries are untouched.
#ifndef CZ_MERCENARY_HPP
#define CZ_MERCENARY_HPP

#include <algorithm>
#include <cstdint>
#include <memory>
#include <utility>

class map_session_data;
struct block_list;
struct s_mercenary;
struct s_mercenary_data;
struct s_mercenary_db;

namespace cz_merc {

using Time = std::int64_t; // a t_tick

enum Role : std::int32_t { NoRole, Healer, Tank, Damage };
enum Tactic : std::int32_t { Assist = 1, Guard, Stay };
enum Away : std::int32_t { Here, Fallen, OwnerDead, Banned }; // why it is not on the map

// Class ids are 30000 + role * 10 + grade, named by tools/cz-qol/make_imports.py.
constexpr std::int32_t class_of(std::int32_t role, std::int32_t grade) {
	return role >= Healer && role <= Damage && grade >= 1 && grade <= 3 ? 30000 + role * 10 + grade : 0;
}
constexpr Role role_of(std::int32_t class_) {
	const auto n = class_ - 30000;
	return n > 0 && class_of(n / 10, n % 10) == class_ ? static_cast<Role>(n / 10) : NoRole;
}
constexpr std::int32_t grade_of(std::int32_t class_) { return class_ % 10; }

// Damage per second of the middle grade: ordinary monsters of the same level fall in about 15 s.
constexpr std::int64_t power(std::int32_t level) {
	constexpr std::int32_t steps[][2] = {
		{1, 4}, {20, 18}, {40, 75}, {60, 150}, {80, 290}, {100, 800}, {115, 1900}, {130, 6000},
		{150, 14000}, {170, 40000}, {190, 120000}, {210, 500000}, {230, 1200000}, {250, 2000000}, {275, 2800000}
	};
	const auto* low = steps[0];
	for (const auto& high : steps) {
		if (level <= high[0])
			return high[0] == low[0] ? high[1] :
				low[1] + static_cast<std::int64_t>(high[1] - low[1]) * (std::max(level, low[0]) - low[0]) / (high[0] - low[0]);
		low = high;
	}
	return low[1];
}

// What a healing spell restores: a share of the patient's maximum, plus the healer's own level.
constexpr std::int64_t healing(std::int32_t level, std::int32_t grade, std::int64_t max_hp) {
	return max_hp * (3 + 3 * grade) / 100 + level * (level + 20) / 8;
}

// The part of a blow that a guarding tank takes for its owner. At least one damage stays.
constexpr std::int64_t shared(std::int32_t grade, std::int64_t damage) {
	return damage > 1 ? damage / 100 * (15 + 10 * grade) + damage % 100 * (15 + 10 * grade) / 100 : 0;
}

// Runtime orders, part of s_mercenary_data. All times are ticks.
struct State {
	std::int32_t tactic{Assist}, away{Here};
	std::int32_t focus{};               // last monster the owner fought
	std::int16_t x{}, y{};              // last cell seen by the follow check
	Time hit{}, moved{};                // owner's last blow at the focus; our last step
	Time back{}, hold{};                // on its feet again; done with a hand-given move
	Time act{}, mend{}, burst{}, cure{}, buff{}, shield{};
	bool warned{};                      // told that the contract is running out
};

// Paid for when the char server delivers the contract, never before.
struct Order {
	std::int32_t class_{}, fee{};
	Time sent{};
};

bool deliver(map_session_data& sd, s_mercenary& merc, std::shared_ptr<s_mercenary_db>& db);
void equip(s_mercenary_data& md);
bool fall(s_mercenary_data& md);
bool managed(const s_mercenary_data& md);
bool absent(const s_mercenary_data& md);
bool holds(const block_list* target);
bool command(s_mercenary_data& md, std::int32_t target, std::int16_t x, std::int16_t y);
void focus(map_session_data& sd, std::int32_t mob_id, bool chosen = false);
std::int64_t strike(const block_list& src, const block_list& target, std::int64_t damage, std::uint16_t skill_id);
std::int64_t share(map_session_data& sd, block_list& src, std::int64_t damage);

std::int32_t hire(map_session_data& sd, std::int32_t role, std::int32_t grade, std::int32_t minutes, std::int32_t fee);
std::int32_t extend(map_session_data& sd, std::int32_t minutes, std::int32_t fee);
bool set_tactic(map_session_data& sd, std::int32_t tactic);
std::int32_t info(const map_session_data& sd, std::int32_t type);
void init();

} // namespace cz_merc

#endif /* CZ_MERCENARY_HPP */
