// Copyright (c) rAthena Dev Teams - Licensed under GNU GPL
// For more information, see LICENCE in the main folder

#ifndef CZ_LIFE_HPP
#define CZ_LIFE_HPP

#include <array>
#include <charconv>
#include <ctime>
#include <functional>
#include <iterator>

#include <common/cz_life_rules.hpp>
#include <common/random.hpp>
#include <common/sql.hpp>

// Char-server only. The caller authenticates the request, locks account, character
// and asset revision, and owns ONE transaction on this non-reconnecting handle.
// Check can_commit() before publishing a reply/revision. Roll back on exceptions.
namespace cz_life {

enum class Source : uint32 { farm = 1, pet, fish, herb, mine, cook };
enum class Phase : uint32 { empty, running, pending, claimed, uprooted };
enum class Care { water, tend, uproot };
enum class Code {
	ok, pending, pending_full, invalid, stale_round, occupied, not_ready, closed,
	already_done, daily_limit, legacy, denied, insufficient, pet_unavailable, error
};

// pending_full MUST be persisted to keep the fixed bundle available for a retry.
// None of the failure codes (including callback errors) permit partial writes.
[[nodiscard]] inline bool can_commit(Code code) {
	return code == Code::ok || code == Code::pending || code == Code::pending_full;
}

struct Tx {
	Sql* sql;
	uint32 account_id, char_id;
};

// Slots: farm 1..3, all others 1. Start requires latest round + 1 (initially 1).
// Every other mutation requires the exact current round; never substitute latest.
struct Key {
	Source source;
	uint32 slot;
	uint64 round;
};


struct Cost {
	uint32 zeny = 0;
	Item first, second;
	Item capacity_probe; // extra fishing gate, NOT a material or a promised drop
};

struct Reward {
	std::array<Item, 8> items{}; // unmerged; handle duplicate rolls in one batch
	uint32 count = 0, zeny = 0, fish_xp = 0;
	Food food = Food::none;
	static constexpr uint32 food_amount = 3, food_ms = 1800000;
};

struct Progress {
	uint32 day = 0, used = 0, level = 0; // server-local YYYYMMDD, zero-based fishing level
	uint64 exp = 0;
};

struct State {
	Key key{};
	Phase phase = Phase::empty;
	uint32 choice = 0, watered = 0, pet_id = 0, intimacy = 0;
	uint64 started_at = 0, ready_at = 0, closed_at = 0, tended_at = 0, now = 0;
	uint32 today = 0, daily_limit = 0;
	Progress progress;
	Reward reward; // public status reveals only finished, unclaimed results

	bool active() const { return phase == Phase::running || phase == Phase::pending; }
	uint32 used_today() const { return today == progress.day ? progress.used : 0; }
};

enum class Admission { error, ok, legacy, denied, insufficient };
enum class Capacity { error, fits, full };

struct Hooks {
	// Required even for free starts. Verify NPC/location, old-slot exclusion and
	// old counters/XP cutover (has_progress=false is NOT proof of a new player),
	// reject unsupported effects, check each possible field drop and capacity_probe
	// independently, then atomically debit the exact materials and Zeny in this Tx.
	std::function<Admission(const Tx&, const Key&, uint32 choice, const Cost&, bool has_progress)> take;
	// Read/lock the actual active pet and its owner (expected=0 on departure).
	// Pet transfer/egg/delete paths must also respect cz_life_round.live_pet.
	std::function<bool(const Tx&, const Key&, uint32 expected, s_pet&)> lock_pet;
	// Read-only, all lines together: item validity, weight, stack/slot, Zeny cap.
	// Only a clean capacity refusal may return full. No mutation in this hook.
	std::function<Capacity(const Tx&, const Key&, const Reward&)> fits;
	// Same Tx: persist the entire inventory/Zeny credit or durable SC_*FOOD effect.
	// No scripts, transient buffs, partial credits or post-commit inventory writes.
	// fish_xp is informational; it is applied here, not by the adapter.
	std::function<bool(const Tx&, const Key&, const Reward&)> receive;
};


namespace detail {

inline uint32 id(Source source) { return static_cast<uint32>(source); }
inline bool valid(Source source, uint32 slot) {
	return source >= Source::farm && source <= Source::cook && slot >= 1 && slot <= (source == Source::farm ? 3u : 1u);
}

// choice is a 1-based crop/recipe index, expedition hours, or zero for field work.
inline bool terms(Source source, uint32 choice, Cost& cost, uint32& seconds) {
	switch (source) {
		case Source::farm: {
			if (!choice || choice > std::size(rules::crops))
				return false;
			const auto& crop = rules::crops[choice - 1];
			cost.zeny = crop.price;
			seconds = crop.hours * 3600;
			return true;
		}
		case Source::cook: {
			if (!choice || choice > std::size(rules::recipes))
				return false;
			const auto& recipe = rules::recipes[choice - 1];
			cost = {recipe.price, recipe.first, recipe.second, {}};
			seconds = 0;
			return true;
		}
		case Source::pet:
			for (auto hours : rules::pet_hours) {
				if (choice == hours) {
					seconds = hours * 3600;
					return true;
				}
			}
			return false;
		case Source::fish:
		case Source::herb:
		case Source::mine: {
			const auto& activity = source == Source::fish ? rules::fishing : rules::gathering;
			cost.capacity_probe = activity.probe;
			seconds = activity.seconds;
			return choice == 0;
		}
	}
	return false;
}

inline uint32 rolls(uint32 hours, uint32 intimacy) {
	uint32 bonus = intimacy >= 900 ? 2 : intimacy >= 750 ? 1 : 0;
	// Short trips cannot farm more friendship rolls per hour than 4h trips.
	return hours / 2 + (hours == 2 ? bonus / 2 : bonus);
}

template<size_t N>
inline void pick(Reward& reward, const rules::Drop (&table)[N], uint32 level = 0) {
	uint32 total = 0;
	for (const auto& row : table)
		total += row.chance(level);
	uint32 ticket = rnd_value<uint32>(1, total);
	for (const auto& row : table) {
		if (ticket <= row.chance(level)) {
			if (row.id)
				reward.items.at(reward.count++) = {row.id, rnd_value(row.low, row.high)};
			reward.fish_xp = row.xp;
			return;
		}
		ticket -= row.chance(level);
	}
}

// Draw only at paid/admitted start, never in finish/status/claim. The base crop
// roll stays private and immutable; one pre-maturity watering scales it on read.
inline Reward draw(Source source, uint32 choice, uint32 level, uint32 intimacy) {
	Reward reward;
	switch (source) {
		case Source::farm: {
			const auto& crop = rules::crops[choice - 1];
			reward.items[reward.count++] = {crop.id, rnd_value(crop.low, crop.high)};
			break;
		}
		case Source::pet:
			for (uint32 n = rolls(choice, intimacy); n; --n)
				pick(reward, rules::pet);
			reward.zeny = choice * rnd_value<uint32>(1000, 3000);
			break;
		case Source::fish: pick(reward, rules::fish, level); break;
		case Source::herb: pick(reward, rules::herb); break;
		case Source::mine: pick(reward, rules::mine); break;
		case Source::cook: reward.food = rules::recipes[choice - 1].food; break;
	}
	return reward;
}

// All SQL arguments are typed integers or fixed SQL literals, never packet text.
template<class... Args>
inline bool query(Sql* db, const char* sql, Args... args) {
	if (Sql_Query(db, sql, args...) != SQL_SUCCESS) {
		Sql_ShowDebug(db);
		return false;
	}
	return true;
}

template<class... Args>
inline bool change(Sql* db, const char* sql, Args... args) {
	return query(db, sql, args...) && Sql_NumRowsAffected(db) == 1;
}

struct Rows {
	Sql* db;
	~Rows() { Sql_FreeResult(db); }

	template<class T>
	bool number(size_t col, T& out) const {
		char* data = nullptr;
		size_t length = 0;
		if (Sql_GetData(db, col, &data, &length) != SQL_SUCCESS || !data || !length)
			return false;
		auto parsed = std::from_chars(data, data + length, out);
		return parsed.ec == std::errc{} && parsed.ptr == data + length;
	}

	template<class... T>
	bool read(T&... values) const {
		size_t i = 0;
		return Sql_NumColumns(db) == sizeof...(T) && Sql_NextRow(db) == SQL_SUCCESS && (number(i++, values) && ...);
	}
};

inline bool clock(State& state) {
	const auto now = std::time(nullptr);
	if (now <= 0)
		return false;
	std::tm local{};
#ifdef WIN32
	if (localtime_s(&local, &now) != 0)
#else
	if (!localtime_r(&now, &local))
#endif
		return false;
	state.now = static_cast<uint64>(now);
	state.today = (local.tm_year + 1900) * 10000 + (local.tm_mon + 1) * 100 + local.tm_mday;
	return true;
}

inline bool load_progress(const Tx& tx, State& state) {
	auto source = state.key.source;
	if (source != Source::fish && source != Source::herb && source != Source::mine)
		return true;
	state.daily_limit = source == Source::fish ? rules::fishing.limit : rules::gathering.limit;
	if (!query(tx.sql, "SELECT account_id,day_key,used,fish_level,fish_exp FROM cz_life_progress "
		"WHERE char_id=%u AND source_id=%u FOR UPDATE", tx.char_id, id(source)))
		return false;
	Rows rows{tx.sql};
	if (!Sql_NumRows(tx.sql))
		return state.key.round == 0; // never silently reset a missing counter
	uint32 owner;
	auto& p = state.progress;
	return rows.read(owner, p.day, p.used, p.level, p.exp) && owner == tx.account_id && p.day != 0 &&
		p.used <= state.daily_limit && p.level <= 49 && (p.level == 49 || p.exp < (p.level + 1) * 100) &&
		(source == Source::fish || (!p.level && !p.exp));
}

inline Code load(const Tx& tx, Source source, uint32 slot, State& state) {
	if (!tx.sql || !tx.account_id || !tx.char_id || !valid(source, slot))
		return Code::invalid;
	state.key = {source, slot, 0};
	if (!query(tx.sql, "SELECT account_id,round_no,choice,phase,started_at,ready_at,closed_at,watered,tended_at,"
		"pet_id,intimacy,item_count,reward_zeny,fish_xp,food FROM cz_life_round "
		"WHERE char_id=%u AND source_id=%u AND slot_id=%u ORDER BY round_no DESC LIMIT 1 FOR UPDATE",
		tx.char_id, id(source), slot))
		return Code::error;
	{
		Rows rows{tx.sql};
		if (Sql_NumRows(tx.sql)) {
			uint32 owner, phase, food, seconds;
			Cost cost;
			auto& r = state.reward;
			if (!rows.read(owner, state.key.round, state.choice, phase, state.started_at, state.ready_at,
				state.closed_at, state.watered, state.tended_at, state.pet_id, state.intimacy, r.count, r.zeny, r.fish_xp, food) ||
				owner != tx.account_id || !state.key.round || phase < 1 || phase > 4 || food > 6 || r.count > r.items.size() ||
				!terms(source, state.choice, cost, seconds) || !state.started_at || state.ready_at < state.started_at ||
				state.ready_at - state.started_at != seconds || state.watered > 1 ||
				(source != Source::farm && (state.watered || state.tended_at || phase == 4)) ||
				(source == Source::pet ? (!state.pet_id || state.intimacy < 250 || state.intimacy > 1000) : (state.pet_id || state.intimacy)))
				return Code::error;
			state.phase = static_cast<Phase>(phase);
			if (state.active() != (state.closed_at == 0))
				return Code::error;
			r.food = static_cast<Food>(food);
		}
	}
	if (!load_progress(tx, state) || !clock(state) || state.today < state.progress.day)
		return Code::error;
	return Code::ok;
}

inline Code current(const Tx& tx, const Key& key, State& state) {
	if (!key.round)
		return Code::invalid;
	auto result = load(tx, key.source, key.slot, state);
	if (result != Code::ok)
		return result;
	if (key.round != state.key.round)
		return Code::stale_round;
	return state.active() ? Code::ok : Code::closed;
}

inline bool check_pet(const Tx& tx, const Key& key, const Hooks& hooks, uint32& pet_id, uint32& intimacy) {
	s_pet pet{};
	if (!hooks.lock_pet || !hooks.lock_pet(tx, key, pet_id, pet) || pet.account_id != tx.account_id ||
		pet.char_id != tx.char_id || pet.incubate || pet.pet_id <= 0 || pet.intimate < 0 || pet.intimate > 1000)
		return false;
	if (pet_id)
		return pet_id == static_cast<uint32>(pet.pet_id); // never reprice a trip using current friendship
	if (pet.intimate < 250)
		return false;
	pet_id = static_cast<uint32>(pet.pet_id);
	intimacy = pet.intimate;
	return true;
}

inline bool charge_attempt(const Tx& tx, const State& state) {
	if (!state.daily_limit)
		return true;
	if (!state.progress.day)
		return change(tx.sql, "INSERT INTO cz_life_progress (char_id,source_id,account_id,day_key,used) VALUES (%u,%u,%u,%u,1)",
			tx.char_id, id(state.key.source), tx.account_id, state.today);
	return change(tx.sql, "UPDATE cz_life_progress SET day_key=%u,used=%u "
		"WHERE char_id=%u AND source_id=%u AND account_id=%u AND day_key=%u AND used=%u",
		state.today, state.used_today() + 1, tx.char_id, id(state.key.source), tx.account_id, state.progress.day, state.progress.used);
}

inline bool credit_xp(const Tx& tx, const State& state) {
	if (state.key.source != Source::fish)
		return true;
	auto p = state.progress;
	if (p.exp > UINT64_MAX - state.reward.fish_xp)
		return false;
	p.exp += state.reward.fish_xp;
	const uint32 threshold = (p.level + 1) * 100;
	if (p.level < 49 && p.exp >= threshold) {
		p.exp -= threshold;
		++p.level;
	}
	return change(tx.sql, "UPDATE cz_life_progress SET fish_level=%u,fish_exp=%" PRIu64
		" WHERE char_id=%u AND source_id=%u AND account_id=%u AND fish_level=%u AND fish_exp=%" PRIu64,
		p.level, p.exp, tx.char_id, id(state.key.source), tx.account_id, state.progress.level, state.progress.exp);
}

inline bool save(const Tx& tx, const Key& key, uint32 choice, uint64 now, uint32 seconds,
	uint32 pet_id, uint32 intimacy, const Reward& reward) {
	if (!change(tx.sql, "INSERT INTO cz_life_round (char_id,source_id,slot_id,round_no,account_id,choice,phase,"
		"started_at,ready_at,pet_id,intimacy,item_count,reward_zeny,fish_xp,food) "
		"VALUES (%u,%u,%u,%" PRIu64 ",%u,%u,1,%" PRIu64 ",%" PRIu64 ",%u,%u,%u,%u,%u,%u)",
		tx.char_id, id(key.source), key.slot, key.round, tx.account_id, choice, now, now + seconds,
		pet_id, intimacy, reward.count, reward.zeny, reward.fish_xp, static_cast<uint32>(reward.food)))
		return false;
	for (uint32 i = 0; i < reward.count; ++i) {
		const auto& item = reward.items[i];
		if (!change(tx.sql, "INSERT INTO cz_life_item (char_id,source_id,slot_id,round_no,line_no,item_id,amount) "
			"VALUES (%u,%u,%u,%" PRIu64 ",%u,%u,%u)", tx.char_id, id(key.source), key.slot, key.round,
			i + 1, item.id, item.amount))
			return false;
	}
	return true;
}

template<size_t N>
inline bool allowed(const rules::Drop (&table)[N], const Item& item, uint32 xp = 0) {
	for (const auto& row : table) {
		if (item.id == row.id && item.amount >= row.low && item.amount <= row.high && row.xp == xp)
			return true;
	}
	return false;
}

// Load ALL rows and validate against the source before any adapter sees a bundle.
// Never substitute a new draw for a missing line, a bad amount or a bad snapshot.
inline bool read_reward(const Tx& tx, State& state) {
	const auto& key = state.key;
	auto& r = state.reward;
	if (!query(tx.sql, "SELECT line_no,item_id,amount FROM cz_life_item WHERE char_id=%u AND source_id=%u "
		"AND slot_id=%u AND round_no=%" PRIu64 " ORDER BY line_no FOR UPDATE",
		tx.char_id, id(key.source), key.slot, key.round))
		return false;
	Rows rows{tx.sql};
	if (Sql_NumRows(tx.sql) != r.count || (key.source != Source::pet && r.zeny) ||
		(key.source != Source::fish && r.fish_xp) || (key.source != Source::cook && r.food != Food::none))
		return false;
	for (uint32 i = 0; i < r.count; ++i) {
		uint32 line;
		auto& item = r.items[i];
		if (!rows.read(line, item.id, item.amount) || line != i + 1 || !item.id || !item.amount || item.amount > MAX_AMOUNT)
			return false;
	}
	auto& first = r.items[0];
	switch (key.source) {
		case Source::farm: {
			const auto& crop = rules::crops[state.choice - 1];
			if (r.count != 1 || first.id != crop.id || first.amount < crop.low || first.amount > crop.high)
				return false;
			if (state.watered)
				first.amount = first.amount * 13 / 10;
			return true;
		}
		case Source::pet:
			if (r.count != rolls(state.choice, state.intimacy) || r.zeny < state.choice * 1000 ||
				r.zeny > state.choice * 3000 || r.zeny % state.choice)
				return false;
			for (uint32 i = 0; i < r.count; ++i) {
				if (!allowed(rules::pet, r.items[i]))
					return false;
			}
			return true;
		case Source::fish: return r.count <= 1 && allowed(rules::fish, first, r.fish_xp);
		case Source::herb: return r.count == 1 && allowed(rules::herb, first);
		case Source::mine: return r.count == 1 && allowed(rules::mine, first);
		case Source::cook: return r.count == 0 && r.food == rules::recipes[state.choice - 1].food;
	}
	return false;
}

inline bool update(const Tx& tx, const State& state, const char* assignment) {
	const auto& key = state.key;
	return change(tx.sql, "UPDATE cz_life_round SET %s WHERE char_id=%u AND source_id=%u AND slot_id=%u "
		"AND round_no=%" PRIu64 " AND account_id=%u AND phase=%u", assignment, tx.char_id, id(key.source),
		key.slot, key.round, tx.account_id, static_cast<uint32>(state.phase));
}

inline bool close_round(const Tx& tx, const State& state, Phase target) {
	const auto& key = state.key;
	return change(tx.sql, "UPDATE cz_life_round SET phase=%u,closed_at=%" PRIu64
		" WHERE char_id=%u AND source_id=%u AND slot_id=%u AND round_no=%" PRIu64 " AND account_id=%u AND phase=%u",
		static_cast<uint32>(target), state.now, tx.char_id, id(key.source), key.slot, key.round, tx.account_id,
		static_cast<uint32>(state.phase));
}

inline Code prepare(const Tx& tx, const Key& key, const Hooks& hooks, State& state) {
	auto code = current(tx, key, state);
	if (code != Code::ok)
		return code;
	if (state.now < state.ready_at)
		return Code::not_ready;
	if (key.source == Source::pet && !check_pet(tx, key, hooks, state.pet_id, state.intimacy))
		return Code::pet_unavailable;
	if (!read_reward(tx, state))
		return Code::error;
	if (state.phase == Phase::running && !update(tx, state, "phase=2"))
		return Code::error;
	state.phase = Phase::pending;
	return Code::pending;
}
} // namespace detail

// No writes, not even a daily reset. Empty or closed slots accept key.round+1.
[[nodiscard]] inline Code status(const Tx& tx, Source source, uint32 slot, State& out) {
	State state;
	auto code = detail::load(tx, source, slot, state);
	if (code != Code::ok)
		return code;
	if (state.phase == Phase::pending) {
		if (!detail::read_reward(tx, state))
			return Code::error;
	} else {
		state.reward = {};
	}
	out = state;
	return Code::ok;
}

[[nodiscard]] inline Code start(const Tx& tx, const Key& key, uint32 choice, const Hooks& hooks) {
	Cost cost;
	uint32 seconds;
	if (!key.round || !hooks.take || !detail::terms(key.source, choice, cost, seconds))
		return Code::invalid;
	State before;
	auto code = detail::load(tx, key.source, key.slot, before);
	if (code != Code::ok)
		return code;
	if (before.key.round != key.round - 1)
		return Code::stale_round;
	if (before.active())
		return Code::occupied;
	if (before.daily_limit && before.used_today() >= before.daily_limit)
		return Code::daily_limit;
	uint32 pet_id = 0, intimacy = 0;
	if (key.source == Source::pet && !detail::check_pet(tx, key, hooks, pet_id, intimacy))
		return Code::pet_unavailable;
	switch (hooks.take(tx, key, choice, cost, before.progress.day != 0)) {
		case Admission::ok: break;
		case Admission::legacy: return Code::legacy;
		case Admission::denied: return Code::denied;
		case Admission::insufficient: return Code::insufficient;
		default: return Code::error;
	}
	// Admission can wait on inventory or pet locks. Never backdate a short action
	// or charge a stale day across midnight. A backwards clock requires a retry.
	const auto checked_at = before.now;
	if (!detail::clock(before) || before.now < checked_at || before.today < before.progress.day ||
		!detail::charge_attempt(tx, before))
		return Code::error;
	const auto reward = detail::draw(key.source, choice, before.progress.level, intimacy);
	return detail::save(tx, key, choice, before.now, seconds, pet_id, intimacy, reward) ? Code::ok : Code::error;
}

// Optional tending is recorded once; it neither gates a harvest nor stacks a
// second multiplier. Uprooting is explicit, before maturity only and nonrefundable.
[[nodiscard]] inline Code care(const Tx& tx, const Key& key, Care action) {
	if (key.source != Source::farm)
		return Code::invalid;
	State state;
	auto code = detail::current(tx, key, state);
	if (code != Code::ok)
		return code;
	if (state.phase != Phase::running || state.now >= state.ready_at || state.now < state.started_at)
		return Code::closed;
	switch (action) {
		case Care::water:
			if (state.watered)
				return Code::already_done;
			return detail::update(tx, state, "watered=1") ? Code::ok : Code::error;
		case Care::tend:
			if (state.tended_at)
				return Code::already_done;
			return detail::change(tx.sql, "UPDATE cz_life_round SET tended_at=%" PRIu64 " WHERE char_id=%u "
				"AND source_id=1 AND slot_id=%u AND round_no=%" PRIu64 " AND account_id=%u AND phase=1 AND tended_at=0",
				state.now, tx.char_id, key.slot, key.round, tx.account_id) ? Code::ok : Code::error;
		case Care::uproot:
			return detail::close_round(tx, state, Phase::uprooted) ? Code::ok : Code::error;
	}
	return Code::invalid;
}

// Idempotent until claimed. No item, Zeny or XP is credited here.
[[nodiscard]] inline Code finish(const Tx& tx, const Key& key, const Hooks& hooks) {
	State state;
	return detail::prepare(tx, key, hooks, state);
}

// A zero round skips that plot. Walk plots in canonical order, prepare the full
// bundle, then stage ONE plan. A full bag keeps all chosen rounds pending.
// The caller rolls back every result other than ok and pending_full.
[[nodiscard]] inline Code harvest(const Tx& tx, const std::array<uint64, 3>& rounds,
	const Hooks& hooks, std::array<uint16, 3>& quantities) {
	quantities = {};
	if (!hooks.fits || !hooks.receive) return Code::invalid;
	std::array<State, 3> plots{};
	Reward bundle;
	Key first{};
	for (size_t i = 0; i < plots.size(); ++i) {
		if (!rounds[i]) continue;
		const Key key{Source::farm, static_cast<uint32>(i + 1), rounds[i]};
		auto& state = plots[i];
		const Code code = detail::prepare(tx, key, hooks, state);
		if (code != Code::pending) return code;
		if (!bundle.count) first = key;
		if (state.reward.count != 1 || state.reward.zeny || state.reward.fish_xp || state.reward.food != Food::none)
			return Code::error;
		bundle.items[bundle.count++] = state.reward.items[0];
		quantities[i] = static_cast<uint16>(state.reward.items[0].amount);
	}
	if (!bundle.count) return Code::invalid;
	switch (hooks.fits(tx, first, bundle)) {
		case Capacity::full: return Code::pending_full;
		case Capacity::fits: break;
		default: return Code::error;
	}
	if (!hooks.receive(tx, first, bundle)) return Code::error;
	for (const auto& plot : plots)
		if (plot.key.round && !detail::close_round(tx, plot, Phase::claimed)) return Code::error;
	return Code::ok;
}

// Can also finish a mature round in the caller's transaction. Only the read-only
// preflight may cause pending_full. Any failure after receive begins is fatal.
[[nodiscard]] inline Code claim(const Tx& tx, const Key& key, const Hooks& hooks) {
	if (!hooks.fits || !hooks.receive)
		return Code::invalid;
	State state;
	auto code = detail::prepare(tx, key, hooks, state);
	if (code != Code::pending)
		return code;
	const auto& reward = state.reward;
	if (reward.count || reward.zeny || reward.food != Food::none) {
		switch (hooks.fits(tx, key, reward)) {
			case Capacity::fits: break;
			case Capacity::full: return Code::pending_full;
			default: return Code::error;
		}
		if (!hooks.receive(tx, key, reward))
			return Code::error;
	}
	if (!detail::credit_xp(tx, state) || !detail::close_round(tx, state, Phase::claimed))
		return Code::error;
	return Code::ok;
}

} // namespace cz_life
#endif /* CZ_LIFE_HPP */
