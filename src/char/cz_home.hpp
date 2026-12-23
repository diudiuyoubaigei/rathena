// Copyright (c) rAthena Dev Teams - Licensed under GNU GPL
#pragma once

#include <functional>
#include <map>
#include <set>
#include <string>
#include <utility>
#include <common/cz_home.hpp>
#include "cz_checkpoint.hpp"

namespace cz_home {

// Trusted, request-bound adapters, never client flags. Only charge may write.
// All SQL (including friendship, proof and asset locks) uses the same pinned handle.
struct Hooks {
	uint32 invite_seconds{}; // server policy, never supplied by the guest
	Actor peer{}; // request-bound counterpart; never substitute another character on that account
	std::function<bool(Sql&, Actor actor, Actor peer)> friends;
	// Approve the exact starter type/design, shop, actor and payment method.
	// Resolve current Zeny OR an allowlisted life-material bundle, never packet prices.
	std::function<Result(Sql&, Actor, const Room&, Order, Price&)> quote;
	std::function<Result(Sql&, Actor, Order, const Price&)> charge;
	// Resolve an approved design for THIS room, including available sprite directions.
	std::function<bool(const Room&, uint32 design, Kind&, uint8& directions)> design;
	// Read-only proof of the owner's actual achievement/boss record; no item transfer.
	std::function<bool(Sql&, uint32 owner, Kind, uint64 record)> proof;
	// Actual template/instance geometry. Supply ALL reserved arrivals, and the full
	// absolute footprint (including anchor) for the selected design and direction.
	std::function<bool(const Room&, std::vector<Cell>&)> landings;
	std::function<bool(const Room&, Cell)> walkable;
	std::function<bool(const Room&, const Fixture&, std::vector<Cell>&)> footprint;
	// Check actor/instance binding, scene restrictions, reachability, and range to
	// the target on interaction. Bind approval to this exact action and layout.
	std::function<bool(Actor, Action, const Scene&, uint64 target)> check;
};

// Caller authenticates actor, locks account/character/assets and checks the receipt
// first. Roll back the OUTER transaction on any non-ok result or exception. Commit
// versions and receipt together; publish scenes, storage requests and replies only
// after commit. Do not replay a prior access approval in place of a fresh check.
struct Tx {
	cz_char::Transaction& outer;
	Actor actor;
	const Hooks& hooks;
	bool enabled = false;
};

namespace detail {
using cz_char::column;
using cz_char::one;
using std::to_string;
static_assert(max_placed == 40, "Update cz_home_layout slot bound");

inline Result ready(const Tx& tx) {
	if (!tx.enabled) return Result::disabled;
	if (!tx.outer.active || !sql_handle) return Result::database;
	return tx.actor.account_id && tx.actor.char_id ? Result::ok : Result::invalid;
}

// Lock the home before ACL/catalogue/layout rows, even for a visiting account.
inline Result lock(const Tx& tx, uint32 owner, Room& room) {
	Result r = ready(tx);
	if (r != Result::ok) return r;
	if (!owner) return Result::invalid;
	if (Sql_Query(sql_handle, "SELECT room_type,layout_version FROM cz_home WHERE account_id=%u FOR UPDATE", owner) != SQL_SUCCESS)
		return Result::database;
	if (!Sql_NumRows(sql_handle)) return Result::missing;
	room.owner = owner;
	return one() && column(0, room.type) && room.type && column(1, room.version) && room.version ? Result::ok : Result::database;
}

struct Grant { uint64 generation{}, expires{}; uint32 state{}, owner_char_id{}, guest_char_id{}; };
inline bool bound(const Tx& tx, uint32 owner, uint32 guest, const Grant& g) {
	const bool outgoing = tx.actor.account_id == owner;
	const auto& a = outgoing ? tx.actor : tx.hooks.peer;
	const auto& b = outgoing ? tx.hooks.peer : tx.actor;
	return a.account_id == owner && b.account_id == guest && a.char_id == g.owner_char_id && b.char_id == g.guest_char_id;
}
// Always lock by account pair, even on a character mismatch. Filtering by
// character here would lose the previous generation on a legitimate reissue.
inline Result grant(uint32 owner, uint32 guest, Grant& g) {
	if (Sql_Query(sql_handle, "SELECT generation,expires_at,state,owner_char_id,guest_char_id FROM cz_home_acl "
		"WHERE account_id=%u AND guest_id=%u FOR UPDATE",
		owner, guest) != SQL_SUCCESS) return Result::database;
	if (!Sql_NumRows(sql_handle)) return Result::missing;
	return one() && column(0, g.generation) && g.generation && column(1, g.expires) && g.expires &&
		column(2, g.state) && g.state <= 2 && column(3, g.owner_char_id) && g.owner_char_id &&
		column(4, g.guest_char_id) && g.guest_char_id && g.owner_char_id != g.guest_char_id ? Result::ok : Result::database;
}
inline Result clock(uint64& now) {
	return Sql_QueryStr(sql_handle, "SELECT UNIX_TIMESTAMP()") == SQL_SUCCESS && one() && column(0, now) && now ? Result::ok : Result::database;
}
inline Result unexpired(uint64 expires) {
	uint64 now{};
	Result r = clock(now);
	if (r != Result::ok) return r;
	return expires > now ? Result::ok : Result::expired;
}
inline bool friends(const Tx& tx, uint32 owner, uint32 guest) {
	const auto& peer = tx.hooks.peer;
	return owner && guest && owner != guest && peer.char_id && peer.char_id != tx.actor.char_id &&
		((tx.actor.account_id == owner && peer.account_id == guest) || (tx.actor.account_id == guest && peer.account_id == owner)) &&
		tx.hooks.friends && tx.hooks.friends(*sql_handle, tx.actor, peer);
}
inline bool kind(Kind k) { return k >= Kind::bed && k <= Kind::boss; }
inline bool price(Payment payment, const Price& p) {
	if (payment == Payment::zeny) return p.zeny && p.zeny <= MAX_ZENY && p.materials.empty();
	if (payment != Payment::materials || p.zeny || p.materials.empty()) return false;
	std::set<t_itemid> ids;
	for (const auto& m : p.materials)
		if (!m.id || !m.amount || !ids.insert(m.id).second) return false;
	return true;
}

inline Result current(uint32 owner, Layout& layout) {
	if (Sql_Query(sql_handle, "SELECT slot_no,piece_id,x,y,direction,record_id FROM cz_home_layout "
		"WHERE account_id=%u ORDER BY slot_no LIMIT %u FOR UPDATE", owner, max_placed + 1) != SQL_SUCCESS ||
		Sql_NumRows(sql_handle) > max_placed) return Result::database;
	int32 status;
	while ((status = Sql_NextRow(sql_handle)) == SQL_SUCCESS) {
		uint32 slot{};
		Placement p{};
		if (!column(0, slot) || slot != layout.size() + 1 || !column(1, p.piece) || !column(2, p.at.x) ||
			!column(3, p.at.y) || !column(4, p.direction) || !column(5, p.record)) return Result::database;
		layout.push_back(p);
	}
	return status == SQL_NO_DATA ? Result::ok : Result::database;
}

// Resolve an entire proposed snapshot in one bounded, owner-scoped query. No
// borrowed copies, repeated identities, client-defined designs or item grants.
inline Result resolve(const Layout& layout, Scene& scene) {
	if (layout.empty()) return Result::ok;
	if (layout.size() > max_placed) return Result::limit;
	std::string sql = "SELECT piece_id,design_id,kind FROM cz_home_catalog WHERE account_id=" +
		to_string(scene.room.owner) + " AND piece_id IN (";
	std::map<uint64, size_t> positions;
	for (const auto& p : layout) {
		if (!p.piece || !positions.emplace(p.piece, scene.fixtures.size()).second) return Result::invalid;
		if (!scene.fixtures.empty()) sql += ',';
		sql += to_string(p.piece);
		scene.fixtures.push_back(Fixture{p});
	}
	sql += ") ORDER BY piece_id FOR UPDATE";
	if (Sql_QueryStr(sql_handle, sql.c_str()) != SQL_SUCCESS) return Result::database;
	if (Sql_NumRows(sql_handle) != layout.size()) return Result::denied;
	int32 status;
	while ((status = Sql_NextRow(sql_handle)) == SQL_SUCCESS) {
		uint64 id{};
		uint8 k{};
		if (!column(0, id) || !positions.count(id)) return Result::database;
		auto& f = scene.fixtures[positions.at(id)];
		if (!column(1, f.design) || !f.design || !column(2, k) || !kind(static_cast<Kind>(k))) return Result::database;
		f.kind = static_cast<Kind>(k);
		positions.erase(id);
	}
	return status == SQL_NO_DATA && positions.empty() ? Result::ok : Result::database;
}

inline Result validate(const Tx& tx, Action action, Scene& scene, uint64 target = 0) {
	const auto& h = tx.hooks;
	const auto& room = scene.room;
	if (!h.landings || !h.walkable || !h.check || (!scene.fixtures.empty() && (!h.design || !h.footprint)))
		return Result::unavailable;
	if (!h.landings(room, scene.landings) || scene.landings.empty()) return Result::blocked;
	std::set<std::pair<int32, int32>> used;
	auto reserve = [&](Cell c) {
		return coordinate(c) && used.emplace(c.x, c.y).second && h.walkable(room, c);
	};
	for (Cell c : scene.landings) if (!reserve(c)) return Result::blocked;
	bool found = false;
	for (auto& f : scene.fixtures) {
		const auto& p = f.placement;
		if (!coordinate(p.at)) return Result::blocked;
		Kind approved{};
		if (!h.design(room, f.design, approved, f.directions) || approved != f.kind || !allows(f.directions, p.direction))
			return Result::denied;
		if (p.record && ((f.kind != Kind::achievement && f.kind != Kind::boss) || !h.proof ||
			!h.proof(*sql_handle, room.owner, f.kind, p.record))) return Result::denied;
		std::vector<Cell> cells;
		if (!h.footprint(room, f, cells)) return Result::blocked;
		bool anchor = false;
		for (Cell c : cells) {
			if (!reserve(c)) return Result::blocked;
			if (c.x == p.at.x && c.y == p.at.y) anchor = true;
		}
		if (!anchor) return Result::blocked;
		if (p.piece == target) {
			found = true;
			if (f.kind == Kind::storage) scene.storage_account = tx.actor.account_id;
		}
	}
	if (action == Action::interact && !found) return Result::missing;
	return h.check(tx.actor, action, scene, target) ? Result::ok : Result::denied;
}
} // namespace detail

// Quote is a read-only product preview. Purchase resolves all terms afresh; the
// charge adapter must compare the confirmed offer/revision before debiting.
[[nodiscard]] inline Result quote(const Tx& tx, Order order, Offer& out) {
	out = {};
	if (!order.id || (order.product != Product::starter && order.product != Product::furniture) ||
		(order.payment != Payment::zeny && order.payment != Payment::materials)) return Result::invalid;
	Scene scene;
	Result r = detail::lock(tx, tx.actor.account_id, scene.room);
	if (order.product == Product::starter) {
		if (r == Result::ok) return Result::already_owned;
		if (r != Result::missing) return r;
		scene.room = Room{tx.actor.account_id, order.id, 1};
	} else if (r != Result::ok) return r;
	if (!tx.hooks.quote) return Result::unavailable;
	Offer offer;
	if (order.product == Product::furniture && (!tx.hooks.footprint || !tx.hooks.design ||
		!tx.hooks.design(scene.room, order.id, offer.kind, offer.directions) || !detail::kind(offer.kind) || !offer.directions))
		return Result::unavailable;
	r = tx.hooks.quote(*sql_handle, tx.actor, scene.room, order, offer.price);
	if (r != Result::ok) return r;
	if (!detail::price(order.payment, offer.price)) return Result::invalid;
	r = detail::validate(tx, Action::purchase, scene);
	if (r == Result::ok) out = std::move(offer);
	return r;
}

[[nodiscard]] inline Result purchase(const Tx& tx, Order order, Piece& copy) {
	copy = {};
	Offer offer;
	Result r = quote(tx, order, offer);
	if (r != Result::ok) return r;
	if (!tx.hooks.charge) return Result::unavailable;
	r = tx.hooks.charge(*sql_handle, tx.actor, order, offer.price);
	if (r != Result::ok) return r;
	if (order.product == Product::starter)
		return cz_char::changed(Sql_Query(sql_handle, "INSERT INTO cz_home(account_id,room_type) VALUES(%u,%u)",
			tx.actor.account_id, order.id)) ? Result::ok : Result::database;
	if (!cz_char::changed(Sql_Query(sql_handle, "INSERT INTO cz_home_catalog(account_id,design_id,kind) VALUES(%u,%u,%u)",
		tx.actor.account_id, order.id, static_cast<uint32>(offer.kind)))) return Result::database;
	copy = Piece{Sql_LastInsertId(sql_handle), order.id, offer.kind, false, offer.directions};
	return copy.id ? Result::ok : Result::database;
}

// Owner-only keyset page, including recalled copies. Page size is not a purchase cap.
[[nodiscard]] inline Result catalog(const Tx& tx, uint64 after, std::vector<Piece>& out) {
	out.clear();
	Room room;
	Result r = detail::lock(tx, tx.actor.account_id, room);
	if (r != Result::ok) return r;
	if (Sql_Query(sql_handle, "SELECT c.piece_id,c.design_id,c.kind,l.piece_id IS NOT NULL FROM cz_home_catalog c "
		"LEFT JOIN cz_home_layout l ON l.account_id=c.account_id AND l.piece_id=c.piece_id "
		"WHERE c.account_id=%u AND c.piece_id>%" PRIu64 " ORDER BY c.piece_id LIMIT %u FOR UPDATE",
		room.owner, after, max_placed) != SQL_SUCCESS) return Result::database;
	std::vector<Piece> pieces;
	int32 status;
	while ((status = Sql_NextRow(sql_handle)) == SQL_SUCCESS) {
		Piece p;
		uint8 k{}, placed{};
		if (!cz_char::column(0, p.id) || !p.id || !cz_char::column(1, p.design) || !p.design || !cz_char::column(2, k) ||
			!detail::kind(static_cast<Kind>(k)) || !cz_char::column(3, placed) || placed > 1) return Result::database;
		p.kind = static_cast<Kind>(k);
		p.placed = placed != 0;
		pieces.push_back(p);
	}
	if (status != SQL_NO_DATA) return Result::database;
	for (auto& p : pieces) {
		Kind approved{};
		uint8 mask{};
		if (tx.hooks.design && tx.hooks.design(room, p.design, approved, mask) && approved == p.kind)
			p.directions = mask;
	}
	out = std::move(pieces);
	return Result::ok;
}

[[nodiscard]] inline Result invite(const Tx& tx, uint32 guest, Invitation& out) {
	out = {};
	Room room;
	Result r = detail::lock(tx, tx.actor.account_id, room);
	if (r != Result::ok) return r;
	if (!guest || guest == room.owner) return Result::invalid;
	if (!tx.hooks.invite_seconds || !detail::friends(tx, room.owner, guest)) return Result::denied;
	detail::Grant g;
	r = detail::grant(room.owner, guest, g);
	if (r != Result::ok && r != Result::missing) return r;
	if (g.generation == UINT64_MAX) return Result::limit;
	uint64 now{};
	if (detail::clock(now) != Result::ok || now > UINT64_MAX - tx.hooks.invite_seconds) return Result::database;
	if (g.state && g.expires > now && !detail::bound(tx, room.owner, guest, g)) return Result::denied;
	const uint64 expires = now + tx.hooks.invite_seconds;
	const int32 rc = g.generation ?
		Sql_Query(sql_handle, "UPDATE cz_home_acl SET state=1,generation=generation+1,expires_at=%" PRIu64
			",owner_char_id=%u,guest_char_id=%u WHERE account_id=%u AND guest_id=%u AND generation=%" PRIu64,
			expires, tx.actor.char_id, tx.hooks.peer.char_id, room.owner, guest, g.generation) :
		Sql_Query(sql_handle, "INSERT INTO cz_home_acl(account_id,guest_id,owner_char_id,guest_char_id,generation,state,expires_at) "
			"VALUES(%u,%u,%u,%u,1,1,%" PRIu64 ")", room.owner, guest, tx.actor.char_id, tx.hooks.peer.char_id, expires);
	if (!cz_char::changed(rc)) return Result::database;
	out = Invitation{room.owner, guest, g.generation + 1, expires, false};
	return Result::ok;
}

// Recover the current generation after reconnect, without exposing other guests.
[[nodiscard]] inline Result invitation(const Tx& tx, uint32 owner, uint32 guest, Invitation& out) {
	out = {};
	if (!guest || guest == owner || (tx.actor.account_id != owner && tx.actor.account_id != guest)) return Result::denied;
	Room room;
	Result r = detail::lock(tx, owner, room);
	if (r != Result::ok) return r;
	detail::Grant g;
	r = detail::grant(owner, guest, g);
	if (r != Result::ok) return r;
	if (!g.state || !detail::bound(tx, owner, guest, g)) return Result::denied;
	if (tx.actor.account_id == guest && !detail::friends(tx, owner, guest)) return Result::denied;
	r = detail::unexpired(g.expires);
	if (r == Result::ok) out = Invitation{owner, guest, g.generation, g.expires, g.state == 2};
	return r;
}

[[nodiscard]] inline Result accept(const Tx& tx, uint32 owner, uint64 generation) {
	Invitation i;
	Result r = invitation(tx, owner, tx.actor.account_id, i);
	if (r != Result::ok) return r;
	if (i.generation != generation || i.accepted) return Result::stale;
	if (Sql_Query(sql_handle, "UPDATE cz_home_acl SET state=2 WHERE account_id=%u AND guest_id=%u AND generation=%" PRIu64
		" AND owner_char_id=%u AND guest_char_id=%u AND state=1 AND expires_at>UNIX_TIMESTAMP()",
		owner, i.guest, generation, tx.hooks.peer.char_id, tx.actor.char_id) != SQL_SUCCESS) return Result::database;
	return Sql_NumRowsAffected(sql_handle) == 1 ? Result::ok : Result::expired;
}

[[nodiscard]] inline Result revoke(const Tx& tx, uint32 guest, uint64 generation) {
	Room room;
	Result r = detail::lock(tx, tx.actor.account_id, room);
	if (r != Result::ok) return r;
	if (!guest || guest == room.owner || !generation) return Result::invalid;
	if (tx.hooks.peer.account_id != guest || !tx.hooks.peer.char_id || tx.hooks.peer.char_id == tx.actor.char_id) return Result::denied;
	if (Sql_Query(sql_handle, "UPDATE cz_home_acl SET state=0 WHERE account_id=%u AND guest_id=%u AND generation=%" PRIu64
		" AND owner_char_id=%u AND guest_char_id=%u AND state IN (1,2)",
		room.owner, guest, generation, tx.actor.char_id, tx.hooks.peer.char_id) != SQL_SUCCESS) return Result::database;
	return Sql_NumRowsAffected(sql_handle) == 1 ? Result::ok : Result::stale;
}

// A fresh call for EVERY entry, warp, reconnect, interaction or edit open. Only
// interactions take a target copy and the exact version observed by the map.
[[nodiscard]] inline Result access(const Tx& tx, uint32 owner, Action action, Scene& out, uint64 target = 0, uint64 version = 0) {
	out = {};
	if (action < Action::enter || action > Action::edit ||
		(action == Action::interact ? (!target || !version) : (target || version))) return Result::invalid;
	if (action == Action::edit && owner != tx.actor.account_id) return Result::denied;
	Scene scene;
	Result r = detail::lock(tx, owner, scene.room);
	if (r != Result::ok) return r;
	if (owner != tx.actor.account_id) {
		detail::Grant g;
		r = detail::grant(owner, tx.actor.account_id, g);
		if (r != Result::ok) return r;
		if (g.state != 2 || !detail::bound(tx, owner, tx.actor.account_id, g) ||
			!detail::friends(tx, owner, tx.actor.account_id)) return Result::denied;
		r = detail::unexpired(g.expires);
		if (r != Result::ok) return r;
		scene.expires_at = g.expires;
	}
	if (version && scene.room.version != version) return Result::stale;
	Layout saved;
	r = detail::current(owner, saved);
	if (r == Result::ok) r = detail::resolve(saved, scene);
	if (r == Result::ok) r = detail::validate(tx, action, scene, target);
	if (r == Result::ok && scene.expires_at) r = detail::unexpired(scene.expires_at);
	if (r == Result::ok) out = std::move(scene);
	return r;
}

[[nodiscard]] inline Result preview(const Tx& tx, uint64 expected, const Layout& draft, Scene& out) {
	out = {};
	Scene scene;
	Result r = detail::lock(tx, tx.actor.account_id, scene.room);
	if (r != Result::ok) return r;
	if (scene.room.version != expected) return Result::stale;
	r = detail::resolve(draft, scene);
	if (r == Result::ok) r = detail::validate(tx, Action::edit, scene);
	if (r == Result::ok) out = std::move(scene);
	return r;
}

// Whole-snapshot CAS. Removing a placement only frees its catalogue copy.
[[nodiscard]] inline Result save(const Tx& tx, uint64 expected, const Layout& draft, Scene& out) {
	out = {};
	Scene scene;
	Result r = preview(tx, expected, draft, scene);
	if (r != Result::ok) return r;
	if (expected == UINT64_MAX) return Result::limit;
	const auto owner = scene.room.owner;
	if (!cz_char::changed(Sql_Query(sql_handle, "UPDATE cz_home SET layout_version=layout_version+1 "
		"WHERE account_id=%u AND layout_version=%" PRIu64, owner, expected))) return Result::database;
	if (Sql_Query(sql_handle, "DELETE FROM cz_home_layout WHERE account_id=%u", owner) != SQL_SUCCESS ||
		Sql_NumRowsAffected(sql_handle) > max_placed) return Result::database;
	if (!draft.empty()) {
		std::string sql = "INSERT INTO cz_home_layout(account_id,slot_no,piece_id,x,y,direction,record_id) VALUES ";
		uint32 slot = 0;
		for (const auto& f : scene.fixtures) {
			const auto& p = f.placement;
			if (slot) sql += ',';
			sql += '(' + std::to_string(owner) + ',' + std::to_string(++slot) + ',' + std::to_string(p.piece) + ',' +
				std::to_string(p.at.x) + ',' + std::to_string(p.at.y) + ',' + std::to_string(p.direction) + ',' + std::to_string(p.record) + ')';
		}
		if (Sql_QueryStr(sql_handle, sql.c_str()) != SQL_SUCCESS || Sql_NumRowsAffected(sql_handle) != scene.fixtures.size())
			return Result::database;
	}
	++scene.room.version;
	out = std::move(scene);
	return Result::ok;
}
} // namespace cz_home
