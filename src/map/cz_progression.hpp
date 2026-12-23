// Copyright (c) rAthena Dev Teams - Licensed under GNU GPL
// Public Renewal training rules. No map-server dependencies or runtime overrides.
#ifndef CZ_PROGRESSION_HPP
#define CZ_PROGRESSION_HPP

#include <algorithm>
#include <cstdint>

namespace cz_progression {

using amount = std::uint64_t;
using wide = __uint128_t;
using level = std::uint32_t;

// Combined route + actual stage, never a prediction of the next job/branch.
enum class Stage : std::uint8_t {
	none, regular_novice, regular_first, regular_second, high_novice, high_first, high_second, high_third,
	taekwon, star_gladiator, soul_linker, star_emperor, soul_reaper, gunslinger, rebellion, ninja,
	kagerou, oboro, super_novice, super_novice_e, summoner
};

struct Rates {
	std::uint16_t base, job; // Additional percent after personal bonuses. 100 = 1.0x.
};

struct Band {
	level until; // Exclusive Base level. The final band includes Base cap for Job catch-up.
	Rates regular_kill, shared_kill;
};

struct Rule {
	Stage stage;
	level base_cap, job_cap; // Full points, not Job Master's optional early-change minima.
	Band bands[5];
};

constexpr Band unity(level until) {
	return {until, {100, 100}, {100, 100}};
}

#include "../../tools/cz-qol/progression_rates.inc"

constexpr const Rule* lookup(Stage stage) {
	for (const Rule& rule : rules) {
		if (stage == rule.stage)
			return &rule;
	}
	return nullptr;
}

constexpr bool valid(const Rule& rule) {
	level previous = 1;
	for (const Band& band : rule.bands) {
		if (band.until <= previous || band.regular_kill.base < 100 || band.regular_kill.job < 100 ||
			band.shared_kill.base < 100 || band.shared_kill.job < 100)
			return false;
		if (band.until == rule.base_cap + 1)
			return true;
		previous = band.until;
	}
	return false;
}

constexpr unsigned party_percent(bool shared, unsigned participants) {
	return !shared || participants <= 1 ? 100 : 100 + 35 * (std::min(participants, 4u) - 1);
}

constexpr std::uint16_t penalty(int difference, std::uint16_t original) {
	if (!original)
		return 0;
	int floor = 0;
	if (difference >= 16 && difference <= 25)
		floor = 40 + (25 - difference) * 75 / 10;
	else if (difference >= -30 && difference <= -6)
		floor = 70;
	else if (difference >= -40 && difference <= -31)
		floor = 10 + (difference + 40) * 6;
	return std::max<int>(original, floor);
}

struct Line {
	level current, cap;
	amount held, raw, bank_cap;
	const amount* costs; // Level L -> L+1 is entry L-1. Never spend the sentinel at cap.
	unsigned single_from; // First level subject to the original overcarry restriction, or 0.
};

struct Award {
	amount base = 0, job = 0;
};

// Keep both percent factors in the numerator until the final credit. A price is at most
// uint64 EXP * uint16 rate * 205; a band change multiplies this by at most another uint16.
inline constexpr unsigned unit = 100 * 100;

template <typename OnLevel>
inline bool settle(const Line& line, wide price, amount maximum, unsigned gain_per_mille, amount& credit, OnLevel on_level) {
	credit = 0;
	if (!line.raw)
		return true;
	if (!line.current || line.current > line.cap || !line.costs || line.held > maximum)
		return false;

	const bool full = line.current == line.cap;
	const amount first = full ? line.bank_cap : line.costs[line.current - 1];
	amount limit = maximum - line.held;
	if (gain_per_mille)
		limit = std::min<wide>(limit, wide(first) * gain_per_mille / 1000);
	amount ordinary = std::min(line.raw, limit);
	if (full) {
		// At cap keep the usual unscaled award and any pre-existing legal balance.
		credit = line.held >= line.bank_cap ? 0 : std::min(ordinary, line.bank_cap - line.held);
		return true;
	}

	// A class change may have retained more Base than the new job's next level costs.
	amount held = line.held;
	ordinary += held;
	for (level lv = line.current; lv < line.cap; ++lv) {
		const amount cost = line.costs[lv - 1];
		if (!cost)
			return false;
		const amount prepaid = std::min(held, cost);
		held -= prepaid;
		const amount due = cost - prepaid;
		if (due > limit - credit || due > price / unit) {
			credit += std::min<wide>(limit - credit, price / unit);
			return true;
		}
		credit += due;
		price -= wide(due) * unit;
		// Shadow only the ordinary grant's carry ceiling. Never bank a bonus on reaching cap.
		ordinary = ordinary > cost ? ordinary - cost : 0;
		if (line.single_from && lv >= line.single_from)
			ordinary = std::min(ordinary, cost - 1);
		on_level(lv + 1, credit, price);
	}
	if (held > line.bank_cap)
		return false;
	if (ordinary > held)
		credit += std::min(ordinary, line.bank_cap) - held;
	return true;
}

// Quote both lines without mutating the PC. A bad/missing row rejects the whole quote.
inline bool quote(const Rule& rule, const Line& base, const Line& job, bool shared, unsigned participants,
	amount maximum, unsigned gain_per_mille, Award& award) {
	if (!valid(rule) || base.cap != rule.base_cap || job.cap != rule.job_cap ||
		!base.current || base.current > base.cap || !job.current || job.current > job.cap)
		return false;
	const Band* band = rule.bands;
	while (base.current >= band->until)
		++band;
	const auto rates = [&]() { return shared ? band->shared_kill : band->regular_kill; };
	const unsigned team = party_percent(shared, participants);
	amount remaining_job = job.raw, band_start = 0;
	wide job_price = 0;
	auto cross_band = [&](level next, amount paid, wide& remaining_price) {
		if (next != band->until)
			return;
		const Rates old = rates();
		const amount spent = paid - band_start;
		// Allocate the same fraction of unpriced Job as Base consumed in this band.
		// Divide before multiplying by unit so even UINT64_MAX * UINT64_MAX fits.
		const wide whole = remaining_price + wide(spent) * unit;
		const wide product = wide(remaining_job) * spent;
		const amount part = whole ? product / whole * unit + (product % whole) * unit / whole : 0;
		job_price += wide(part) * old.job;
		remaining_job -= part;
		band_start = paid;
		++band;
		// Undo the old rate on the unspent fraction only, including fractional Base EXP.
		remaining_price = remaining_price * rates().base / old.base;
	};
	if (!settle(base, wide(base.raw) * rates().base * team, maximum, gain_per_mille, award.base, cross_band))
		return false;
	job_price += wide(remaining_job) * rates().job;
	return settle(job, job_price * team, maximum, gain_per_mille, award.job, [](level, amount, wide&) {});
}

} // namespace cz_progression

#endif // CZ_PROGRESSION_HPP
