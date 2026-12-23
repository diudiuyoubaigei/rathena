// Copyright (c) rAthena Dev Teams - Licensed under GNU GPL
#ifndef CZ_CHAR_LOADOUT_HPP
#define CZ_CHAR_LOADOUT_HPP

#include <algorithm>
#include <charconv>
#include <chrono>
#include <climits>
#include <ctime>
#include <initializer_list>
#include <string_view>
#include <type_traits>

#include <common/cz_checkpoint.hpp>
#include <common/cz_loadout.hpp>
#include <common/random.hpp>
#include <common/sql.hpp>
#include "inter.hpp"

namespace cz_char { struct Transaction; }

namespace cz_loadout {

// Accept only a live lvalue of the outer coordinator's Transaction. Delay access to
// its definition until the call site so cz_checkpoint.hpp can include this header.
class TransactionView {
	const bool& active;
	Sql* const handle;
public:
	template<class T, std::enable_if_t<std::is_same_v<T, cz_char::Transaction>, int> = 0>
	TransactionView(T& tx) : active(tx.active), handle(sql_handle) {}
	Sql* get() const { return active && handle == sql_handle ? handle : nullptr; }
};

// Bound to this authenticated, frozen character/state and the exact map-approved
// request. No client-provided eligibility, item revisions, limits or pass flags.
// check/invested/qualify/version are read-only. pay/apply/charge/replace use ONLY the
// supplied transactional Sql handle and compare the locked rows/versions again.
// Publish staged map/cache changes only after the outer ledger transaction commits.
struct Hooks {
	ItemVersion version; // Content revision, stable across reconnect and ordinary equip changes.
	InvestedSkill invested;
	// Validate scene, current job, tree, prerequisites, investments, full equip and
	// unequip legality (including forced slots, binds, map bans). Supply pc_resetstate
	// totals, skill_point + refundable levels, pc_maxparameter caps and native cost.
	// SwitchState excludes this request itself. Save does not debit or enter cooldown.
	std::function<Result(Action, const Selection&, Limits&, SwitchState&, Fee&)> check;
	std::function<Result(Sql&, const Fee&)> pay; // Native switch fee only, not a reroll.
	// Apply exactly these allocations, remaining points and UID masks together.
	// Preserve non-invested skills, every skill cooldown and current HP/SP/AP
	// (clamp down to new maxima only); never call a reset/heal path.
	std::function<Result(Sql&, const Selection&)> apply;
	// Confirm scene, item_db type, allowed equipment and stable UID potential.
	std::function<Result(RollAction, const item&, const RollRequest&, Eligibility&)> qualify;
	// Debit the quote once; replace only option[0..4] on this UID and bump its version.
	std::function<Result(Sql&, const Quote&)> charge;
	std::function<Result(Sql&, const Pending&)> replace;
};

namespace detail {

// Prepared parameters only. Do not emit identities, names or SQL in diagnostics.
struct Param {
	uint64 number = 0;
	const std::string* blob = nullptr;
	Param(uint64 n) : number(n) {}
	Param(const std::string& bytes) : blob(&bytes) {}
};

inline bool execute(SqlStmt& stmt, const char* sql, std::initializer_list<Param> params) {
	if (stmt.PrepareStr(sql) != SQL_SUCCESS || stmt.NumParams() != params.size())
		return false;
	size_t i = 0;
	for (const auto& arg : params) {
		const int32 rc = arg.blob ? stmt.BindParam(i, SQLDT_BLOB, const_cast<char*>(arg.blob->data()), arg.blob->size())
			: stmt.BindParam(i, SQLDT_UINT64, const_cast<uint64*>(&arg.number), 0);
		if (rc != SQL_SUCCESS)
			return false;
		++i;
	}
	return stmt.Execute() == SQL_SUCCESS;
}

inline Result change(Sql& db, const char* sql, std::initializer_list<Param> params) {
	SqlStmt stmt(db);
	if (!execute(stmt, sql, params))
		return Result::database;
	return Sql_NumRowsAffected(&db) == 1 ? Result::ok : Result::stale;
}

inline bool number(SqlStmt& stmt, size_t column, uint64& value) {
	return stmt.BindColumn(column, SQLDT_UINT64, &value) == SQL_SUCCESS;
}

inline bool blob(SqlStmt& stmt, size_t column, std::string& bytes, uint32& size) {
	return stmt.BindColumn(column, SQLDT_BLOB, bytes.data(), bytes.size(), &size) == SQL_SUCCESS;
}

inline bool valid_name(const std::string& name) {
	if (name.empty() || name.size() > name_bytes || name.find_first_not_of(' ') == std::string::npos)
		return false;
	for (unsigned char ch : name)
		if (ch < 32 || ch == 127 || ch == ':' || ch == '^')
			return false; // No embedded NUL, control, menu or colour escapes.
	return true;
}

// Versioned decimal fields; no ABI/padding dependency. Counts, full consumption,
// conversion overflow and shape are checked before returning a stored snapshot.
inline constexpr size_t slot_bytes = 128 + MAX_SKILL * 10;
static_assert(slot_bytes <= 65535, "Loadout payload exceeds BLOB capacity");
struct Fields {
	std::string_view rest;
	template<class T> bool next(T& value) {
		if (rest.empty())
			return false;
		const auto end = rest.data() + rest.size();
		const auto field = std::from_chars(rest.data(), end, value);
		if (field.ec != std::errc{} || field.ptr == end || *field.ptr != ',')
			return false;
		rest.remove_prefix(field.ptr - rest.data() + 1);
		return true;
	}
};

inline std::string encode(const Build& data) {
	std::string bytes = "1," + std::to_string(data.wardrobe) + ",";
	for (auto value : data.base)
		bytes += std::to_string(value) + ",";
	for (auto value : data.trait)
		bytes += std::to_string(value) + ",";
	bytes += std::to_string(data.skills.size()) + ",";
	for (auto skill : data.skills)
		bytes += std::to_string(skill.id) + "," + std::to_string(skill.level) + ",";
	return bytes;
}

inline bool decode(Fields fields, Build& data) {
	uint32 format, count;
	if (!fields.next(format) || format != 1 || !fields.next(data.wardrobe))
		return false;
	for (auto& value : data.base)
		if (!fields.next(value))
			return false;
	for (auto& value : data.trait)
		if (!fields.next(value))
			return false;
	if (!fields.next(count) || count > MAX_SKILL)
		return false;
	data.skills.resize(count);
	for (auto& skill : data.skills)
		if (!fields.next(skill.id) || !fields.next(skill.level))
			return false;
	return fields.rest.empty() && shape(data) == Result::ok;
}

inline std::string encode(const Wardrobe& data) {
	std::string bytes = "1," + std::to_string(data.size()) + ",";
	for (auto piece : data)
		bytes += std::to_string(piece.uid) + "," + std::to_string(piece.version) + "," +
			std::to_string(piece.nameid) + "," + std::to_string(piece.positions) + ",";
	return bytes;
}

inline bool decode(Fields fields, Wardrobe& data) {
	uint32 format, count;
	if (!fields.next(format) || format != 1 || !fields.next(count) || count > gear_count)
		return false;
	data.resize(count);
	for (auto& piece : data)
		if (!fields.next(piece.uid) || !fields.next(piece.version) || !fields.next(piece.nameid) ||
			!fields.next(piece.positions))
			return false;
	return fields.rest.empty() && shape(data) == Result::ok;
}

// cz_services.txt:166-185: exact legacy weights and ranges, without replacement.
struct Rule {
	int16 id, low, high, weight;
	// Normalize heterogeneous units. Even a minimum line costs 20, a max or
	// fixed-value line costs 100. More potential does not mean five max rolls.
	uint32 cost(int32 value) const {
		return low == high ? 100 : 20 + 80 * (value - low) / (high - low);
	}
};
using Pool = std::vector<Rule>;
inline const Pool weapons = {
	{13,1,3,20}, {14,1,3,20}, {24,1,5,15}, {18,3,10,15}, {15,1,1,5},
	{97,2,6,3}, {98,2,6,3}, {99,2,6,3}, {100,2,6,3}, {101,2,6,3},
	{102,2,6,3}, {103,2,6,3}, {104,2,6,3}, {105,2,6,3}, {106,2,6,3}
};
inline const Pool armors = {
	{9,1,3,20}, {10,1,3,15}, {20,5,20,15}, {21,1,5,15}, {22,3,10,10},
	{3,1,2,5}, {4,1,2,5}, {5,1,2,5}, {6,1,2,5}, {7,1,2,5}, {8,1,2,5},
	{25,3,10,2}, {26,3,10,2}, {27,3,10,2}, {28,3,10,2}, {29,3,10,2},
	{30,3,10,2}, {31,3,10,2}, {32,3,10,2}, {33,3,10,2}, {34,3,10,2}
};
inline constexpr uint32 budgets[] = {0, 100, 170, 220, 260, 300};

inline bool locked(const Quote& quote, size_t i) {
	return (quote.request.locks & (1u << i)) != 0;
}

inline constexpr uint32 legacy_lines(uint32 ticket) {
	return ticket < 50 ? 1 : (ticket < 85 ? 2 : 3); // rnd_value(0,99), cz_services.txt:163-165
}

// Old legacy groups can be stronger than today's budget; only retained lines
// consume the new group's budget. No foreign ids, parameters or extra slots.
inline Result validate_group(const Quote& quote, const Options& group, bool candidate, uint32& spent) {
	const auto& pool = quote.rules.type == IT_WEAPON ? weapons : armors;
	std::bitset<107> used;
	bool empty = false;
	spent = 0;
	for (size_t i = 0; i < group.size(); ++i) {
		const auto& line = group[i];
		if (line.param != 0)
			return Result::bad_pool;
		if (!line.id) {
			if (line.value || locked(quote, i) || (candidate && i < quote.rules.potential && (!quote.rules.legacy || !i)))
				return Result::bad_pool;
			empty = true;
			continue;
		}
		if ((candidate && empty) || i >= quote.rules.potential)
			return Result::over_limit;
		const auto rule = std::find_if(pool.begin(), pool.end(), [&](const Rule& r) { return r.id == line.id; });
		if (rule == pool.end() || line.value < rule->low || line.value > rule->high || used[line.id])
			return Result::bad_pool;
		used.set(line.id);
		if (candidate && locked(quote, i) && (quote.original[i].id != line.id || quote.original[i].value != line.value))
			return Result::bad_pool;
		if (candidate || locked(quote, i))
			spent += rule->cost(line.value);
	}
	return spent <= quote.budget ? Result::ok : Result::over_limit;
}

inline Result price(Quote& quote) {
	const uint32 potential = quote.rules.potential;
	const bool weapon = quote.rules.type == IT_WEAPON;
	if ((!weapon && quote.rules.type != IT_ARMOR) || !potential || potential > MAX_ITEM_RDM_OPT)
		return Result::denied;
	if (!quote.request.position || (quote.request.position & (quote.request.position - 1)) ||
		!(quote.request.position & reroll_positions) ||
		(weapon && !(quote.request.position & (EQP_HAND_R | EQP_HAND_L))))
		return Result::invalid;
	if (quote.rules.legacy && (potential != 3 || quote.request.locks))
		return Result::invalid;
	if (quote.request.locks >= (1u << potential) - 1)
		return Result::over_limit; // No out-of-range bits or locking the entire group.
	quote.budget = quote.rules.legacy ? 300 : budgets[potential];
	auto rc = validate_group(quote, quote.original, false, quote.locked_strength);
	if (rc != Result::ok)
		return rc;
	const uint32 locks = static_cast<uint32>(std::bitset<5>(quote.request.locks).count());
	if (quote.locked_strength + 20 * (potential - locks) > quote.budget)
		return Result::over_limit;
	quote.fee = {100000u * (1 + locks), weapon ? 984u : 985u, 1};
	return Result::ok;
}

inline Result generate(const Quote& quote, Options& candidate) {
	const auto& pool = quote.rules.type == IT_WEAPON ? weapons : armors;
	std::bitset<107> used;
	const uint32 count = quote.rules.legacy ? legacy_lines(rnd_value(0, 99)) : quote.rules.potential;
	uint32 left = quote.budget - quote.locked_strength, open = count;
	candidate = {};
	for (size_t i = 0; i < candidate.size(); ++i) {
		if (locked(quote, i)) {
			candidate[i] = quote.original[i];
			used.set(candidate[i].id);
			--open;
		}
	}
	for (size_t i = 0; i < count; ++i) {
		if (locked(quote, i))
			continue;
		const uint32 available = left - 20 * (--open); // Reserve a minimum for every remaining line.
		int32 total = 0;
		for (const auto& rule : pool)
			if (!used[rule.id] && rule.cost(rule.low) <= available)
				total += rule.weight;
		if (!total)
			return Result::bad_pool;
		int32 ticket = rnd_value(1, total);
		for (const auto& rule : pool) {
			if (used[rule.id] || rule.cost(rule.low) > available || (ticket -= rule.weight) > 0)
				continue;
			int16 high = rule.high;
			while (rule.cost(high) > available)
				--high;
			const int16 value = rnd_value<int16>(rule.low, high);
			candidate[i] = {rule.id, value, 0};
			used.set(rule.id);
			left -= rule.cost(value);
			break;
		}
	}
	uint32 spent;
	return validate_group(quote, candidate, true, spent);
}

inline std::string encode(const Pending& draw) {
	const auto& q = draw.quote;
	std::string bytes = "2," + std::to_string(q.rules.legacy) + "," + std::to_string(q.equipped) + "," +
		std::to_string(q.nameid) + "," + std::to_string(q.request.position) + "," +
		std::to_string(q.request.locks) + "," + std::to_string(q.rules.type) + "," + std::to_string(q.rules.potential) + ",";
	for (const auto* group : {&q.original, &draw.candidate})
		for (const auto& line : *group)
			bytes += std::to_string(line.id) + "," + std::to_string(line.value) + "," + std::to_string(line.param) + ",";
	return bytes;
}

inline bool decode(Fields fields, Pending& draw) {
	auto& q = draw.quote;
	uint32 format, spent, legacy = 0;
	if (!fields.next(format) || (format != 1 && format != 2))
		return false;
	if (format == 2 && (!fields.next(legacy) || legacy > 1 || !fields.next(q.equipped) || !q.equipped || (q.equipped & ~regular)))
		return false;
	q.rules.legacy = legacy != 0;
	if (!fields.next(q.nameid) || !q.nameid || !fields.next(q.request.position) ||
		(format == 2 && !(q.request.position & q.equipped)) ||
		!fields.next(q.request.locks) || !fields.next(q.rules.type) || !fields.next(q.rules.potential))
		return false;
	for (auto* group : {&q.original, &draw.candidate}) {
		for (auto& line : *group) {
			int16 id, value, param;
			if (!fields.next(id) || !fields.next(value) || !fields.next(param) || param)
				return false;
			line = {id, value, 0};
		}
	}
	return fields.rest.empty() && price(q) == Result::ok &&
		validate_group(q, draw.candidate, true, spent) == Result::ok;
}

// Lock the rollout row in shared mode until the coordinator finishes. Shutdown
// stops new writes, never the locks, recovery or settlement of already-paid draws.
inline Result enabled(Sql& db) {
	SqlStmt stmt(db);
	uint64 allow = 0;
	if (!execute(stmt, "SELECT allow_loadout FROM cz_loadout_gate WHERE schema_rev=1 LOCK IN SHARE MODE", {}) ||
		stmt.NumRows() != 1 || !number(stmt, 0, allow) || stmt.NextRow() != SQL_SUCCESS)
		return Result::database;
	return allow == 1 ? Result::ok : Result::closed;
}

// One durable generation per UID, even after keep. A stale decision cannot consume
// a later draw for the same item/version. Owner 0 is an idle row, not a reservation.
inline Result available(Sql& db, uint64 uid, uint64& generation) {
	if (!uid)
		return Result::no_uid;
	SqlStmt stmt(db);
	if (!execute(stmt, "SELECT generation,char_id,item_version,OCTET_LENGTH(payload) FROM cz_loadout_roll WHERE uid=? FOR UPDATE", {uid}))
		return Result::database;
	generation = 0;
	if (!stmt.NumRows())
		return Result::ok;
	uint64 owner = 0, version = 0, bytes = 0;
	if (!number(stmt, 0, generation) || !number(stmt, 1, owner) || !number(stmt, 2, version) ||
		!number(stmt, 3, bytes) || stmt.NextRow() != SQL_SUCCESS)
		return Result::database;
	if (!generation || (owner ? !version || !bytes : version || bytes))
		return Result::corrupt;
	return owner ? Result::pending : Result::ok;
}

} // namespace detail

// Gate every transfer/destruction/modification of a unique item in its owner's
// transaction (trade/mail/cart/storage/drop/refine/etc.), including other services.
// Also block ordinary changes of the reserved equip position until settlement.
[[nodiscard]] inline Result guard_transfer(TransactionView tx, uint64 uid) {
	uint64 generation;
	return tx.get() ? detail::available(*tx.get(), uid, generation) : Result::denied;
}

// Read-only advisory lookup for the authenticated character, across ALL jobs.
// Decode exact uint64 fields, never substring-match a decimal UID. Not a transfer lock.
[[nodiscard]] inline Result uid_references(TransactionView tx, uint32 cid, uint64 uid, UidReferences& out) {
	if (!tx.get() || !cid || !uid)
		return Result::invalid;
	UidReferences refs;
	{
		SqlStmt stmt(*tx.get());
		if (!detail::execute(stmt, "SELECT job_id,slot_no,revision,payload FROM cz_loadout_slot "
			"WHERE char_id=? AND kind=2 ORDER BY job_id,slot_no", {cid}))
			return Result::database;
		uint64 job = 0, number = 0, revision = 0;
		uint32 size = 0;
		std::string bytes(64 + gear_count * 64, '\0');
		if (!detail::number(stmt, 0, job) || !detail::number(stmt, 1, number) || !detail::number(stmt, 2, revision) ||
			!detail::blob(stmt, 3, bytes, size))
			return Result::database;
		for (uint64 i = 0; i < stmt.NumRows(); ++i) {
			if (stmt.NextRow() != SQL_SUCCESS)
				return Result::database;
			Wardrobe snapshot;
			if (job >= JOB_MAX || !number || number > slot_count || !revision || size > bytes.size() ||
				!detail::decode({std::string_view(bytes.data(), size)}, snapshot))
				return Result::corrupt;
			for (const auto& gear : snapshot)
				if (gear.uid == uid)
					refs.wardrobes.push_back({uint32(job), {uint32(number), revision}, gear.positions});
		}
	}
	SqlStmt stmt(*tx.get());
	if (!detail::execute(stmt, "SELECT 1 FROM cz_loadout_roll WHERE uid=? AND char_id=?", {uid, cid}))
		return Result::database;
	refs.pending = stmt.NumRows() != 0;
	out = std::move(refs);
	return Result::ok;
}

// On reconnect fetch the handles from SQL (no client version/token required).
// Deletion and snapshot writers can also enumerate these even with the gate off.
[[nodiscard]] inline Result reservations(TransactionView tx, uint32 cid, std::vector<Reservation>& out) {
	if (!tx.get() || !cid)
		return Result::denied;
	SqlStmt stmt(*tx.get());
	if (!detail::execute(stmt, "SELECT uid,item_version,generation FROM cz_loadout_roll "
		"WHERE char_id=? ORDER BY uid FOR UPDATE", {cid}))
		return Result::database;
	if (stmt.NumRows() > MAX_INVENTORY)
		return Result::corrupt;
	Reservation key{};
	if (!detail::number(stmt, 0, key.uid) || !detail::number(stmt, 1, key.version) || !detail::number(stmt, 2, key.token))
		return Result::database;
	std::vector<Reservation> list;
	for (uint64 i = 0; i < stmt.NumRows(); ++i) {
		if (stmt.NextRow() != SQL_SUCCESS)
			return Result::database;
		if (!key.uid || !key.version || !key.token)
			return Result::corrupt;
		list.push_back(key);
	}
	out = std::move(list);
	return Result::ok;
}

// One authenticated request per instance. Parent holds account + character +
// inventory locks and owns the only transaction and idempotency ledger. Roll back
// on EVERY non-ok result or exception. Never send the candidate before commit.
class Service {
	TransactionView tx;
	const cz_save::Key key;
	const mmo_charstatus& actor;
	const s_storage& inventory;
	Expected expected;
	Hooks hooks;

	Result current() const {
		if (!tx.get() || !key.aid || !key.cid || !key.epoch || actor.account_id != key.aid || actor.char_id != key.cid ||
			actor.class_ < 0 || actor.class_ >= JOB_MAX || actor.inventory_slots != MAX_INVENTORY ||
			inventory.type != TABLE_INVENTORY || inventory.stor_id || inventory.id != actor.char_id ||
			inventory.max_amount != MAX_INVENTORY || inventory.amount > MAX_INVENTORY)
			return Result::denied;
		if (key.expected == UINT64_MAX || key.expected != expected.state_version || actor.class_ != expected.job)
			return Result::stale;
		return Result::ok;
	}

	// key must have passed the parent fence + ledger lookup. Re-check before
	// any callback that could write. A read-only request may have operation == 0.
	Result writable(bool settlement = false) const {
		auto rc = current();
		if (rc != Result::ok)
			return rc;
		if (!key.operation)
			return Result::denied;
		return settlement ? Result::ok : detail::enabled(*tx.get());
	}

	template<class T> Result read_slot(uint32 number, Slot<T>& out) const {
		auto rc = current();
		if (rc != Result::ok)
			return rc;
		if (!number || number > slot_count)
			return Result::invalid;
		constexpr uint32 kind = std::is_same_v<T, Build> ? 1 : 2;
		SqlStmt stmt(*tx.get());
		if (!detail::execute(stmt, "SELECT revision,label,payload FROM cz_loadout_slot "
			"WHERE char_id=? AND job_id=? AND kind=? AND slot_no=? FOR UPDATE",
			{actor.char_id, static_cast<uint32>(actor.class_), kind, number}))
			return Result::database;
		if (!stmt.NumRows())
			return Result::missing;
		Slot<T> slot{{number, 0}, std::string(name_bytes, '\0'), {}};
		std::string bytes(detail::slot_bytes, '\0');
		uint32 name_size, size;
		if (!detail::number(stmt, 0, slot.ref.revision) || !detail::blob(stmt, 1, slot.name, name_size) ||
			!detail::blob(stmt, 2, bytes, size) || stmt.NextRow() != SQL_SUCCESS)
			return Result::database;
		if (!slot.ref.revision || name_size > slot.name.size() || size > bytes.size())
			return Result::corrupt;
		slot.name.resize(name_size);
		bytes.resize(size);
		if (!detail::valid_name(slot.name) || !detail::decode({bytes}, slot.data))
			return Result::corrupt;
		out = std::move(slot);
		return Result::ok;
	}

	template<class T> Result pinned(Ref ref, Slot<T>& slot) const {
		if (!ref.revision)
			return Result::stale;
		auto rc = read_slot(ref.number, slot);
		if (rc != Result::ok)
			return rc;
		return slot.ref.revision == ref.revision ? Result::ok : Result::stale;
	}

	Result check_gear(Selection& selection, bool switching) const {
		if (!hooks.version)
			return Result::denied;
		const auto& gear = selection.wardrobe->data;
		for (const auto& piece : gear) {
			const item* found;
			auto rc = exact_item(inventory, piece.uid, found);
			if (rc != Result::ok)
				return rc;
			if (found->nameid != piece.nameid || hooks.version(*found) != piece.version)
				return Result::stale;
			if (found->identify != 1 || found->attribute || found->equipSwitch ||
				(found->expire_time && found->expire_time <= std::time(nullptr)))
				return Result::conflict;
		}
		if (!switching)
			return Result::ok;
		Wardrobe equipped;
		auto rc = capture_wardrobe(inventory, hooks.version, equipped);
		if (rc != Result::ok)
			return rc;
		auto& changes = selection.changes;
		changes.remove = difference(equipped, gear);
		changes.equip = difference(gear, equipped);
		// Include displaced multi-slot pieces and explicit empties; unchanged pieces
		// are never touched. Lock each affected UID once in stable order.
		std::vector<uint64> ids;
		for (const Wardrobe* changed : {&changes.remove, &changes.equip})
			for (const auto& piece : *changed)
				ids.push_back(piece.uid);
		std::sort(ids.begin(), ids.end());
		ids.erase(std::unique(ids.begin(), ids.end()), ids.end());
		for (auto uid : ids)
			if ((rc = guard_transfer(tx, uid)) != Result::ok)
				return rc;
		return Result::ok;
	}

	Result approve(Action action, Selection& selection) const {
		if (!hooks.check)
			return Result::denied;
		if (selection.build && action != Action::save) {
			if (!hooks.invested)
				return Result::denied;
			const Build live = capture_build(actor, hooks.invested);
			if (shape(live) != Result::ok)
				return Result::corrupt;
			diff(live, selection.build->data, selection.changes);
		}
		if (selection.wardrobe) {
			auto rc = check_gear(selection, action != Action::save);
			if (rc != Result::ok)
				return rc;
		}
		Limits limits{};
		SwitchState state{};
		Fee fee{};
		auto rc = hooks.check(action, selection, limits, state, fee);
		if (rc != Result::ok)
			return rc;
		if (action == Action::activate && !state.allowed())
			return Result::denied;
		if (fee.zeny > MAX_ZENY || fee.amount > MAX_AMOUNT || bool(fee.stone) != bool(fee.amount))
			return Result::invalid;
		selection.fee = fee;
		return selection.build ? remaining_points(selection.build->data, limits, selection.remaining) : Result::ok;
	}

	template<class T> Result store(const Slot<T>& slot) const {
		auto rc = writable();
		if (rc != Result::ok)
			return rc;
		const Ref ref = slot.ref;
		if (!detail::valid_name(slot.name) || ref.revision == UINT64_MAX)
			return Result::invalid;
		Slot<T> previous;
		rc = read_slot(ref.number, previous);
		if (rc != Result::ok && rc != Result::missing)
			return rc;
		if (previous.ref.revision != ref.revision)
			return Result::stale;
		if ((rc = shape(slot.data)) != Result::ok)
			return rc;
		Selection selection;
		if constexpr (std::is_same_v<T, Build>) {
			selection.build = slot;
			if (slot.data.wardrobe && (rc = read_slot(slot.data.wardrobe, selection.wardrobe.emplace())) != Result::ok)
				return rc;
		} else {
			selection.wardrobe = slot;
		}
		if ((rc = approve(Action::save, selection)) != Result::ok)
			return rc;
		const auto payload = detail::encode(slot.data);
		Sql& db = *tx.get();
		constexpr uint32 kind = std::is_same_v<T, Build> ? 1 : 2;
		const uint32 job = actor.class_;
		if (!ref.revision)
			return detail::change(db, "INSERT INTO cz_loadout_slot (char_id,job_id,kind,slot_no,revision,label,payload) "
				"VALUES (?,?,?,?,1,?,?)", {actor.char_id, job, kind, ref.number, slot.name, payload});
		return detail::change(db, "UPDATE cz_loadout_slot SET label=?,payload=?,revision=revision+1 "
			"WHERE char_id=? AND job_id=? AND kind=? AND slot_no=? AND revision=?",
			{slot.name, payload, actor.char_id, job, kind, ref.number, ref.revision});
	}

	template<class T> Result duplicate(Ref source, Ref destination, const std::string& name) const {
		if (source.number == destination.number)
			return Result::invalid;
		Slot<T> slot;
		auto rc = pinned(source, slot);
		if (rc != Result::ok)
			return rc;
		slot.ref = destination;
		slot.name = name;
		return store(slot);
	}

	Result select(Ref build, Ref wardrobe, Action action, Fee confirmed, Selection& out) const {
		if ((!build.number && !wardrobe.number) || (!build.number && build.revision) || (!wardrobe.number && wardrobe.revision))
			return Result::invalid;
		Selection selection;
		auto rc = action == Action::activate ? writable() : current();
		if (rc != Result::ok)
			return rc;
		Sql& db = *tx.get();
		if (build.number && (rc = pinned(build, selection.build.emplace())) != Result::ok)
			return rc;
		if (selection.build && selection.build->data.wardrobe && selection.build->data.wardrobe != wardrobe.number)
			return Result::stale; // Never silently follow an unconfirmed link.
		if (wardrobe.number && (rc = pinned(wardrobe, selection.wardrobe.emplace())) != Result::ok)
			return rc;
		if ((rc = approve(action, selection)) != Result::ok)
			return rc;
		uint64 until = 0;
		{
			SqlStmt stmt(db);
			if (!detail::execute(stmt, "SELECT ready_ms FROM cz_loadout_cooldown WHERE char_id=? FOR UPDATE", {actor.char_id}))
				return Result::database;
			if (stmt.NumRows() && (!detail::number(stmt, 0, until) || stmt.NextRow() != SQL_SUCCESS || !until))
				return Result::database;
		}
		const uint64 now = std::chrono::duration_cast<std::chrono::milliseconds>(
			std::chrono::system_clock::now().time_since_epoch()).count();
		selection.wait_ms = until > now ? until - now : 0;
		if (action == Action::activate) {
			if (selection.wait_ms)
				return Result::cooldown;
			if (!same_fee(selection.fee, confirmed))
				return Result::stale;
			const bool paid = confirmed.zeny || confirmed.amount;
			if (!hooks.apply || (paid && !hooks.pay))
				return Result::denied;
			if (actor.zeny < 0 || uint32(actor.zeny) < confirmed.zeny)
				return Result::insufficient;
			if (until)
				rc = detail::change(db, "UPDATE cz_loadout_cooldown SET ready_ms=? WHERE char_id=? AND ready_ms=?",
					{now + cooldown_ms, actor.char_id, until});
			else
				rc = detail::change(db, "INSERT INTO cz_loadout_cooldown (char_id,ready_ms) VALUES (?,?)",
					{actor.char_id, now + cooldown_ms});
			if (rc != Result::ok || (paid && (rc = hooks.pay(db, selection.fee)) != Result::ok) ||
				(rc = hooks.apply(db, selection)) != Result::ok)
				return rc;
			selection.wait_ms = cooldown_ms;
		}
		out = std::move(selection);
		return Result::ok;
	}

	Result inspect(RollAction action, const RollRequest& request, Quote& quote) const {
		auto rc = current();
		if (rc != Result::ok)
			return rc;
		if (!hooks.qualify || !hooks.version)
			return Result::denied;
		const item* found;
		if ((rc = exact_item(inventory, request.uid, found)) != Result::ok)
			return rc;
		if (!request.version || hooks.version(*found) != request.version)
			return Result::stale;
		if (found->identify != 1 || found->attribute || found->equipSwitch || !(found->equip & request.position) ||
			(found->equip & ~regular) || (found->expire_time && found->expire_time <= std::time(nullptr)))
			return Result::denied;
		for (const auto& entry : inventory.u.items_inventory)
			if (&entry != found && (entry.equip & found->equip))
				return Result::conflict;
		quote.request = request;
		quote.nameid = found->nameid;
		quote.equipped = found->equip;
		for (size_t i = 0; i < quote.original.size(); ++i)
			quote.original[i] = found->option[i];
		if ((rc = hooks.qualify(action, *found, request, quote.rules)) != Result::ok)
			return rc;
		return detail::price(quote);
	}

	Result load_draw(uint64 uid, uint64 version, uint64 token, Pending& draw) const {
		auto rc = current();
		if (rc != Result::ok)
			return rc;
		if (!uid || !version)
			return Result::invalid;
		{
			SqlStmt stmt(*tx.get());
			if (!detail::execute(stmt, "SELECT generation,item_version,payload FROM cz_loadout_roll "
				"WHERE uid=? AND char_id=? FOR UPDATE", {uid, actor.char_id}))
				return Result::database;
			if (!stmt.NumRows())
				return Result::missing;
			std::string bytes(256, '\0');
			uint32 size;
			auto& request = draw.quote.request;
			request.uid = uid;
			if (!detail::number(stmt, 0, draw.token) || !detail::number(stmt, 1, request.version) ||
				!detail::blob(stmt, 2, bytes, size) || stmt.NextRow() != SQL_SUCCESS)
				return Result::database;
			if (request.version != version || (token && token != draw.token))
				return Result::stale;
			if (!draw.token || size > bytes.size())
				return Result::corrupt;
			bytes.resize(size);
			if (!detail::decode({bytes}, draw))
				return Result::corrupt;
		}
		return Result::ok;
	}

	// Reservations pin the exact item, not an inventory index. Neither keep nor
	// checkpoint validation requires a new quote, current NPC state or payment.
	Result verify(const Pending& draw) const {
		if (!hooks.version)
			return Result::denied;
		const auto& q = draw.quote;
		const item* found;
		auto rc = exact_item(inventory, q.request.uid, found);
		if (rc != Result::ok)
			return rc;
		if (found->nameid != q.nameid || hooks.version(*found) != q.request.version ||
			!(found->equip & q.request.position) || (q.equipped && found->equip != q.equipped) || found->equipSwitch)
			return Result::stale;
		Options live{};
		std::copy_n(found->option, live.size(), live.begin());
		return same_options(live, q.original) ? Result::ok : Result::stale;
	}

public:
	Service(TransactionView tx, const cz_save::Key& locked_key, const mmo_charstatus& actor,
		const s_storage& inventory, Expected expected, Hooks hooks)
		: tx(tx), key(locked_key), actor(actor), inventory(inventory), expected(expected), hooks(std::move(hooks)) {}

	// Never accept client-provided stats, skill levels, item lists or names as UID
	// substitutes. Snapshots come solely from the locked character and inventory.
	[[nodiscard]] Result read(uint32 number, BuildSlot& out) const { return read_slot(number, out); }
	[[nodiscard]] Result read(uint32 number, WardrobeSlot& out) const { return read_slot(number, out); }
	[[nodiscard]] Result save_build(Ref to, const std::string& name, uint32 wardrobe = 0) const {
		auto rc = current();
		if (rc != Result::ok)
			return rc;
		if (!hooks.invested)
			return Result::denied;
		BuildSlot slot{to, name, capture_build(actor, hooks.invested)};
		slot.data.wardrobe = wardrobe;
		return store(slot);
	}
	[[nodiscard]] Result save_wardrobe(Ref to, const std::string& name) const {
		WardrobeSlot slot{to, name, {}};
		auto rc = current();
		if (rc != Result::ok || (rc = capture_wardrobe(inventory, hooks.version, slot.data)) != Result::ok)
			return rc;
		return store(slot);
	}
	[[nodiscard]] Result copy_build(Ref from, Ref to, const std::string& name) const { return duplicate<Build>(from, to, name); }
	[[nodiscard]] Result copy_wardrobe(Ref from, Ref to, const std::string& name) const { return duplicate<Wardrobe>(from, to, name); }

	// Pass {} for an unused component. For a linked build, pin both revisions.
	[[nodiscard]] Result preview(Ref build, Ref wardrobe, Selection& out) const {
		return select(build, wardrobe, Action::preview, {}, out);
	}
	[[nodiscard]] Result activate(Ref build, Ref wardrobe, Fee confirmed, Selection& out) const {
		return select(build, wardrobe, Action::activate, confirmed, out);
	}

	// Preview never samples RNG, debits or reveals an unpaid group.
	[[nodiscard]] Result preview_roll(const RollRequest& request, Quote& out) const {
		Quote quote;
		auto rc = inspect(RollAction::preview, request, quote);
		if (rc == Result::ok && (rc = detail::enabled(*tx.get())) == Result::ok &&
			(rc = guard_transfer(tx, request.uid)) == Result::ok)
			out = quote;
		return rc;
	}

	// Confirm the server-side preview, not user-provided option triples. Rebuild
	// the quote from the locked inventory and server policy before any RNG or debit.
	[[nodiscard]] Result draw(const Quote& confirmed, Pending& out) const {
		auto rc = writable();
		if (rc != Result::ok)
			return rc;
		if (!hooks.charge)
			return Result::denied;
		Sql& db = *tx.get();
		const auto& request = confirmed.request;
		Pending draw;
		if ((rc = inspect(RollAction::draw, request, draw.quote)) != Result::ok)
			return rc;
		const auto& q = draw.quote;
		if (q.nameid != confirmed.nameid || q.equipped != confirmed.equipped || q.rules.type != confirmed.rules.type ||
			q.rules.potential != confirmed.rules.potential || q.rules.legacy != confirmed.rules.legacy ||
			q.budget != confirmed.budget || !same_fee(q.fee, confirmed.fee) || !same_options(q.original, confirmed.original))
			return Result::stale;
		uint64 previous;
		if ((rc = detail::available(db, request.uid, previous)) != Result::ok)
			return rc;
		if (previous == UINT64_MAX)
			return Result::over_limit;
		if (actor.zeny < 0 || uint32(actor.zeny) < q.fee.zeny)
			return Result::insufficient;
		draw.token = previous + 1;
		if ((rc = detail::generate(draw.quote, draw.candidate)) != Result::ok)
			return rc;
		const auto bytes = detail::encode(draw);
		if (bytes.size() > 256)
			return Result::over_limit;
		if (previous)
			rc = detail::change(db, "UPDATE cz_loadout_roll SET generation=?,char_id=?,item_version=?,payload=? "
				"WHERE uid=? AND generation=? AND char_id=0",
				{draw.token, actor.char_id, request.version, bytes, request.uid, previous});
		else
			rc = detail::change(db, "INSERT INTO cz_loadout_roll (uid,generation,char_id,item_version,payload) VALUES (?,1,?,?,?)",
				{request.uid, actor.char_id, request.version, bytes});
		if (rc != Result::ok || (rc = hooks.charge(db, draw.quote)) != Result::ok)
			return rc;
		out = draw;
		return Result::ok;
	}

	[[nodiscard]] Result resume(uint64 uid, uint64 version, Pending& out) const {
		Pending draw;
		auto rc = load_draw(uid, version, 0, draw);
		if (rc == Result::ok)
			out = draw;
		return rc;
	}

	// Invoke on the staged image of EVERY ordinary full pack save after locking
	// its checkpoint container. Reject deletion/transfer/edits, but not logout
	// with an unchanged reservation. For a decision run AFTER its release.
	[[nodiscard]] Result guard_snapshot() const {
		auto rc = current();
		std::vector<Reservation> list;
		if (rc != Result::ok || (rc = reservations(tx, key.cid, list)) != Result::ok)
			return rc;
		for (const auto& ref : list) {
			Pending draw;
			if ((rc = load_draw(ref.uid, ref.version, ref.token, draw)) != Result::ok ||
				(rc = verify(draw)) != Result::ok)
				return rc;
		}
		return Result::ok;
	}

	// No input options and no payment path on settlement. Keep leaves the verified
	// original untouched. Replace writes all five positions, including trailing zeros.
	[[nodiscard]] Result decide(uint64 uid, uint64 version, uint64 token, Decision choice) const {
		if (!token || (choice != Decision::keep && choice != Decision::replace))
			return Result::invalid;
		const bool replace = choice == Decision::replace;
		if (replace && !hooks.replace)
			return Result::denied;
		Pending draw;
		auto rc = writable(true);
		if (rc != Result::ok || (rc = load_draw(uid, version, token, draw)) != Result::ok ||
			(rc = verify(draw)) != Result::ok)
			return rc;
		Sql& db = *tx.get();
		if (replace) {
			Quote live;
			if ((rc = inspect(RollAction::replace, draw.quote.request, live)) != Result::ok)
				return rc;
			if (live.rules.type != draw.quote.rules.type || live.rules.potential != draw.quote.rules.potential ||
				live.rules.legacy != draw.quote.rules.legacy)
				return Result::stale;
			if ((rc = hooks.replace(db, draw)) != Result::ok)
				return rc;
		}
		return detail::change(db, "UPDATE cz_loadout_roll SET char_id=0,item_version=0,payload='' "
			"WHERE uid=? AND char_id=? AND generation=? AND item_version=?", {uid, actor.char_id, token, version});
	}
};

} // namespace cz_loadout
#endif // CZ_CHAR_LOADOUT_HPP
