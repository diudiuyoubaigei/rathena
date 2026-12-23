// Copyright (c) rAthena Dev Teams - Licensed under GNU GPL
// For more information, see LICENCE in the main folder

#pragma once

#include <algorithm>
#include <map>
#include <optional>
#include <utility>
#include <vector>

#include "char.hpp"
#include "cz_directory.hpp"
#include "cz_life_legacy.hpp"

namespace cz_life::assets {

// From the authenticated, frozen map session at the locked pack revision. Only
// admit available ordinary stackables from item_db (no GUID, eggs, autoequip,
// scripted grants or protected types). Reject duplicate ids when decoding.
// maximum = min(MAX_AMOUNT, inventory stack limit), or MAX_AMOUNT if unlimited.
struct Limit {
	uint32 maximum{}, unit_weight{};
};
struct Input {
	uint32 weight{}, capacity{}; // sd.weight and sd.max_weight in native units
	std::map<t_itemid, Limit> items;
};

struct Policy {
	// Required on start, even for free work. Verify NPC/location, legacy source
	// exclusion and counter/XP cutover. The farm slot is also checked below.
	std::function<Admission(const Tx&, const Key&, uint32 choice, bool has_progress)> admit;
	// Required read-only protection check against trusted server data, including
	// custom locks. A candidate has id=0 and amount=1. Existing SQL rows have
	// their real id and amount. Return denied to protect, error on lookup failure.
	std::function<Admission(const Tx&, const item&)> access;
	// Install only with durable, transactional SC_*FOOD support. No map effects.
	std::function<bool(const Tx&, const Key&, Food)> store_food;
};

// Every changed row is an identified, ordinary stack. Zero before/after denotes
// an insert/delete. Row ids stay server-side and never designate live map slots.
struct Delta {
	int32 row;
	t_itemid id;
	uint32 before, after;
};

// One adapter per pinned operation, after account, character and inventory version
// have been locked and checked. Pass the locked SQL wallet. On !can_commit(code)
// or exception roll back and discard this object. Bump the pack version iff there
// are deltas, persist the receipt and commit before publishing wallet or reloading.
class Adapter {
	struct Pack {
		uint16 slots{}; // zero until the first item check locks and loads this snapshot
		std::vector<item> bag;
	};
	struct Plan {
		int32 wallet{};
		uint32 weight{};
		std::vector<Delta> rows;
	};
	struct Credit {
		Key key;
		Reward reward;
		Plan plan;
	};

	const Tx tx;
	const Input input;
	const Policy policy;
	Plan result;
	std::optional<Credit> staged;

	bool matches(const Tx& other, const Key& key) const {
		return tx.sql && tx.account_id && tx.char_id && tx.sql == other.sql &&
			tx.account_id == other.account_id && tx.char_id == other.char_id &&
			key.round && detail::valid(key.source, key.slot) && key.source != Source::pet;
	}

	Admission farm_slot(uint32 slot) const {
		if (!slot || slot > 3) return Admission::denied;
		// An unchanged imported crop is history, not an occupied new round.
		legacy::Snapshot snapshot;
		if (!legacy::read(tx,snapshot)) return Admission::error;
		return snapshot.matches(tx) ? Admission::ok : Admission::legacy;
	}

	bool load_pack(uint16& slots, std::vector<item>& bag) const {
		using namespace cz_directory::detail;
		if (!read(tx.sql, Sql_Query(tx.sql, "SELECT inventory_slots,zeny FROM `%s` "
			"WHERE account_id=%u AND char_id=%u FOR UPDATE", schema_config.char_db, tx.account_id, tx.char_id),
			1, 1, [&](Reader& r) {
				slots = r.get<uint16>();
				return slots && slots <= MAX_INVENTORY && r.get<int32>() == result.wallet;
			}))
			return false;
		return read(tx.sql, Sql_Query(tx.sql, "SELECT %s,s.favorite,s.equip_switch FROM `%s` s "
			"WHERE s.char_id=%u ORDER BY s.id LIMIT %u FOR UPDATE", fields, schema_config.inventory_db,
			tx.char_id, unsigned(slots) + 1), 0, slots, [&](Reader& r) {
				item row{};
				if (!instance(r, row) || (!bag.empty() && row.id <= bag.back().id))
					return false;
				row.favorite = r.get<char>();
				row.equipSwitch = r.get<uint32>();
				bag.push_back(row);
				return true;
			});
	}

	// Matches pc_checkadditem(nameid). same_stack then compares every card,
	// option, bound, UID, expiration, grade, identification and refine field.
	Admission candidate(t_itemid id, item& plain, Limit& limit) const {
		const auto found = input.items.find(id);
		if (!policy.access || found == input.items.end() || !found->second.maximum || found->second.maximum > MAX_AMOUNT)
			return Admission::error;
		limit = found->second;
		plain.nameid = id;
		plain.identify = 1;
		plain.amount = 1;
		return policy.access(tx, plain);
	}

	// Read-only. Merge repeated rolls first, then reserve slots and weight for
	// the entire bundle. Finish checking all rows before reporting clean refusal.
	Capacity plan(const Item* lines, size_t count, uint32 zeny, bool add, Pack& pack, Plan& out) const {
		if (result.wallet < 0 || result.wallet > MAX_ZENY || zeny > MAX_ZENY)
			return Capacity::error;
		std::map<t_itemid, uint32> amounts;
		for (size_t i = 0; i < count; ++i) {
			const auto& line = lines[i];
			if (!line.id && !line.amount && !add) continue; // absent recipe ingredient
			if (!line.id || !line.amount || line.amount > MAX_AMOUNT)
				return Capacity::error;
			amounts[line.id] += line.amount;
		}
		auto& [slots, bag] = pack;
		if (!amounts.empty() && (!input.capacity || (!slots && !load_pack(slots, bag))))
			return Capacity::error;
		const int64 balance = int64(result.wallet) + (add ? int64(zeny) : -int64(zeny));
		bool refused = balance < 0 || balance > MAX_ZENY;
		size_t occupied = bag.size();
		uint64 weight = 0;
		for (const auto& [id, quantity] : amounts) {
			item plain{};
			Limit limit;
			if (candidate(id, plain, limit) != Admission::ok) return Capacity::error;
			weight += uint64(limit.unit_weight) * quantity;
			const item* target = nullptr;
			uint32 left = quantity;
			for (const auto& row : bag) {
				if (!cz_save::same_stack(row, plain)) continue;
				const auto before = uint32(row.amount);
				if (before > limit.maximum) return Capacity::error;
				// Never bypass a protected destination by opening a second stack.
				const auto permission = (row.equip || row.equipSwitch || row.favorite) ?
					Admission::denied : policy.access(tx, row);
				if (!add && permission == Admission::denied) continue;
				if (permission != Admission::ok) return Capacity::error;
				if (add) {
					if (target) return Capacity::error; // ambiguous destination
					target = &row;
				} else if (left) {
					const uint32 used = std::min(left, before);
					out.rows.push_back({row.id, id, before, before - used});
					left -= used;
				}
			}
			if (!add) {
				if (left) refused = true;
				continue;
			}
			const uint32 before = target ? target->amount : 0;
			if ((!target && ++occupied > slots) || quantity > limit.maximum - before)
				refused = true;
			else
				out.rows.push_back({target ? target->id : 0, id, before, before + quantity});
		}
		if (refused || (add && !amounts.empty() && uint64(result.weight) + weight > input.capacity))
			return Capacity::full;
		if (!add && weight > result.weight) return Capacity::error;
		out.wallet = static_cast<int32>(balance);
		out.weight = static_cast<uint32>(add ? result.weight + weight : result.weight - weight);
		return Capacity::fits;
	}

	// Each possible catch/drop and the extra fishing gate must fit independently.
	// Reuse the locked pack, never the speculative rows, weight or occupied slots.
	template<size_t N>
	Capacity check_drops(const rules::Drop (&table)[N], const Item& fixed, Pack& pack) const {
		const auto check = [&](const Item& line) {
			Plan trial;
			return plan(&line, 1, 0, true, pack, trial);
		};
		auto rc = fixed.id || fixed.amount ? check(fixed) : Capacity::fits;
		for (const auto& drop : table) {
			if (rc == Capacity::error) break;
			if (!drop.id) continue; // fishing miss
			const auto fit = check({drop.id, 1});
			if (fit != Capacity::fits) rc = fit;
		}
		return rc;
	}

	bool apply(Plan& p) {
		const auto* table = schema_config.inventory_db;
		for (auto& d : p.rows) {
			if (!d.before) {
				if (!detail::change(tx.sql, "INSERT INTO `%s` (char_id,nameid,amount,identify) VALUES (%u,%u,%u,1)",
					table, tx.char_id, d.id, d.after)) return false;
				const auto row = Sql_LastInsertId(tx.sql);
				if (!row || row > INT32_MAX) return false;
				d.row = static_cast<int32>(row);
			} else if (!d.after) {
				if (!detail::change(tx.sql, "DELETE FROM `%s` WHERE char_id=%u AND id=%d AND nameid=%u AND amount=%u LIMIT 1",
					table, tx.char_id, d.row, d.id, d.before)) return false;
			} else if (!detail::change(tx.sql, "UPDATE `%s` SET amount=%u "
				"WHERE char_id=%u AND id=%d AND nameid=%u AND amount=%u LIMIT 1",
				table, d.after, tx.char_id, d.row, d.id, d.before)) return false;
		}
		if (p.wallet != result.wallet && !detail::change(tx.sql, "UPDATE `%s` SET zeny=%d "
			"WHERE account_id=%u AND char_id=%u AND zeny=%d", schema_config.char_db, p.wallet,
			tx.account_id, tx.char_id, result.wallet)) return false;
		result.rows.insert(result.rows.end(), p.rows.begin(), p.rows.end());
		result.wallet = p.wallet;
		result.weight = p.weight;
		return true;
	}

	Admission take(const Tx& t, const Key& key, uint32 choice, const Cost& cost, bool progress) {
		staged.reset();
		if (!matches(t, key) || !policy.admit || (key.source == Source::cook && !policy.store_food))
			return Admission::denied;
		auto allowed = policy.admit(tx, key, choice, progress);
		if (allowed != Admission::ok) return allowed;
		if (key.source == Source::farm) {
			allowed = farm_slot(key.slot);
			if (allowed != Admission::ok) return allowed;
			// Check the crop policy before selling the seed. Space is checked at claim.
			if (!choice || choice > std::size(rules::crops)) return Admission::denied;
			item plain{};
			Limit limit;
			allowed = candidate(rules::crops[choice - 1].id, plain, limit);
			if (allowed != Admission::ok) return allowed;
		}
		Pack pack;
		Capacity space = Capacity::fits;
		switch (key.source) {
			case Source::fish: space = check_drops(rules::fish, cost.capacity_probe, pack); break;
			case Source::herb: space = check_drops(rules::herb, cost.capacity_probe, pack); break;
			case Source::mine: space = check_drops(rules::mine, cost.capacity_probe, pack); break;
			default: break;
		}
		if (space != Capacity::fits) return space == Capacity::full ? Admission::insufficient : Admission::error;
		// Farm seeds cost only the Zeny quoted by rules::crops. The crop id
		// denotes the harvest. Recipes also consume one or two ordinary stacks.
		const Item materials[] = {cost.first, cost.second};
		Plan debit;
		const auto rc = plan(materials, std::size(materials), cost.zeny, false, pack, debit);
		if (rc == Capacity::full) return Admission::insufficient;
		return rc == Capacity::fits && apply(debit) ? Admission::ok : Admission::error;
	}

	Capacity fits(const Tx& t, const Key& key, const Reward& reward) {
		staged.reset();
		if (!matches(t, key) || reward.count > reward.items.size()) return Capacity::error;
		if (reward.food != Food::none && (key.source != Source::cook || !policy.store_food || reward.count || reward.zeny))
			return Capacity::error;
		Credit credit{key, reward, {}};
		Pack pack;
		const auto rc = plan(reward.items.data(), reward.count, reward.zeny, true, pack, credit.plan);
		if (rc == Capacity::fits) staged.emplace(std::move(credit));
		return rc;
	}

	bool receive(const Tx& t, const Key& key, const Reward& reward) {
		if (!staged) return false;
		auto credit = std::move(*staged);
		staged.reset();
		const auto& r = credit.reward;
		if (!matches(t, key) || key.source != credit.key.source || key.slot != credit.key.slot || key.round != credit.key.round ||
			r.count != reward.count || r.zeny != reward.zeny || r.food != reward.food || r.fish_xp != reward.fish_xp)
			return false;
		for (uint32 i = 0; i < r.count; ++i)
			if (r.items[i].id != reward.items[i].id || r.items[i].amount != reward.items[i].amount) return false;
		return r.food == Food::none ? apply(credit.plan) : policy.store_food(tx, key, r.food);
	}

public:
	Adapter(Tx t, int32 locked_wallet, Input in, Policy checks)
		: tx(t), input(std::move(in)), policy(std::move(checks)), result{locked_wallet, input.weight, {}} {}
	Adapter(const Adapter&) = delete;
	Adapter& operator=(const Adapter&) = delete;

	// Borrow only for synchronous cz_life::start/finish/claim calls. Leaving
	// lock_pet unset keeps expeditions closed until all pet writers honor it.
	[[nodiscard]] Hooks hooks() & {
		Hooks h;
		h.take = [this](const Tx& t, const Key& k, uint32 c, const Cost& cost, bool p) { return take(t, k, c, cost, p); };
		h.fits = [this](const Tx& t, const Key& k, const Reward& r) { return fits(t, k, r); };
		h.receive = [this](const Tx& t, const Key& k, const Reward& r) { return receive(t, k, r); };
		return h;
	}

	int32 wallet() const { return result.wallet; }
	uint32 weight() const { return result.weight; }
	const std::vector<Delta>& deltas() const { return result.rows; }
};
} // namespace cz_life::assets
