// Copyright (c) rAthena Dev Teams - Licensed under GNU GPL
#pragma once
#include "cz_home.hpp"
#include <common/cz_home_desk.hpp>

// The first residence is a persistent floor displayed inside an NPC dialogue.
// It is not a walkable map. There is no map warp, item grant, storage request or
// permission to interact with a fixture. Any later 3D scene needs its own checks.
namespace cz_house {
using H = cz_home::Result;
using cz_home::Actor;
using cz_home::Cell;
using cz_home::Room;
using cz_home::Scene;
using cz_home::Kind;
using cz_home::Order;
using cz_home::Product;
using cz_home::Payment;
using cz_home::Price;
using cz_home::Tx;
using cz_char::one;
using cz_char::column;
constexpr uint32 room_type = 1;
inline Cell cell(uint8 n) { return {(n-1)%columns,(n-1)/columns}; }
inline int32 number(Cell c) { return c.y*columns+c.x+1; }
inline bool same_actor(Actor a, Actor b) { return a.account_id == b.account_id && a.char_id == b.char_id; }
struct Policy { uint32 cost[designs+1]{}; };
inline Code status(H r) {
	switch (r) {
		case H::ok: return ok;
		case H::disabled: case H::unavailable: return closed;
		case H::denied: return denied;
		case H::missing: return missing;
		case H::already_owned: return owned;
		case H::insufficient: return insufficient;
		case H::limit: case H::blocked: return blocked;
		case H::expired: return expired;
		case H::database: return unknown;
		default: return stale;
	}
}
inline Order product(uint8 id) {
	return {id ? Product::furniture : Product::starter, id ? uint32(id) : room_type, Payment::zeny};
}
// Both characters must still be each other's friends. A different character on
// either account cannot use that relation to open a stale invitation.
inline bool mutual(Actor a, Actor b) {
	return a.account_id && a.char_id && b.account_id && b.char_id && a.account_id != b.account_id && a.char_id != b.char_id &&
		Sql_Query(sql_handle,"SELECT 1 FROM `%s` f JOIN `%s` g ON g.char_id=f.friend_id AND g.friend_id=f.char_id "
			"JOIN `%s` c ON c.char_id=f.friend_id WHERE f.char_id=%u AND f.friend_id=%u "
			"AND c.account_id=%u AND c.delete_date=0 LIMIT 1 LOCK IN SHARE MODE",schema_config.friend_db,
			schema_config.friend_db,schema_config.char_db,a.char_id,b.char_id,b.account_id) == SQL_SUCCESS && one();
}
inline cz_home::Hooks hooks(Actor actor, Actor other, const Policy& policy) {
	cz_home::Hooks h;
	h.invite_seconds = lifetime;
	h.peer = other;
	h.friends = [actor,other](Sql& sql,Actor a,Actor b) {
		return &sql == sql_handle && same_actor(a,actor) && same_actor(b,other) && mutual(actor,other);
	};
	h.design = [](const Room& r,uint32 d,Kind& kind,uint8& mask) {
		if (r.type != room_type || !d || d > designs) return false;
		kind = static_cast<Kind>(d); mask = 0x55; // 0,2,4,6: one quarter turn each
		return true;
	};
	h.landings = [](const Room& r,std::vector<Cell>& out) {
		if (r.type != room_type) return false;
		out.push_back(cell(entrance)); return true;
	};
	h.walkable = [](const Room& r,Cell c) {
		return r.type == room_type && c.x >= 0 && c.x < columns && c.y >= 0 && c.y < rows;
	};
	h.footprint = [](const Room&,const cz_home::Fixture& f,std::vector<Cell>& out) {
		out.push_back(f.placement.at); return true;
	};
	h.check = [actor,other](Actor a,cz_home::Action action,const Scene& s,uint64 target) {
		if (target || !same_actor(a,actor) || s.room.type != room_type || s.storage_account) return false;
		if (s.room.owner != a.account_id) return action == cz_home::Action::enter && s.expires_at && s.room.owner == other.account_id;
		return action == cz_home::Action::enter || action == cz_home::Action::edit || action == cz_home::Action::purchase;
	};
	h.quote = [actor,policy](Sql& sql,Actor a,const Room& r,Order order,Price& out) {
		if (&sql != sql_handle || !same_actor(a,actor) || a.account_id != r.owner || r.type != room_type ||
			order.payment != Payment::zeny || !order.id || order.id > designs || (order.product == Product::starter && order.id != room_type)) return H::denied;
		out.zeny = policy.cost[order.product == Product::starter ? 0 : order.id];
		return out.zeny && out.zeny <= MAX_ZENY ? H::ok : H::disabled;
	};
	return h;
}
// Count unplaced copies without loading an unbounded catalogue into a page.
inline H floor(const Tx& tx, uint32 owner, Reply& p) {
	Scene s;
	const H r = cz_home::access(tx,owner,cz_home::Action::enter,s);
	if (r != H::ok) return r;
	p.version = s.room.version;
	for (const auto& f : s.fixtures) {
		const int32 n = number(f.placement.at);
		if (!address(n) || p.grid[n-1] || f.design < 1 || f.design > designs || f.placement.direction%2) return H::blocked;
		p.grid[n-1] = static_cast<uint8>((f.design-1)*4+f.placement.direction/2+1);
	}
	if (owner != tx.actor.account_id) return H::ok;
	if (Sql_Query(sql_handle,"SELECT c.design_id,COUNT(*) FROM cz_home_catalog c LEFT JOIN cz_home_layout l "
		"ON l.account_id=c.account_id AND l.piece_id=c.piece_id WHERE c.account_id=%u AND c.kind=c.design_id "
		"AND c.design_id BETWEEN 1 AND 6 AND l.piece_id IS NULL GROUP BY c.design_id",owner) != SQL_SUCCESS) return H::database;
	int32 rc;
	while ((rc = Sql_NextRow(sql_handle)) == SQL_SUCCESS) {
		uint32 d{}, n{};
		if (!column(0,d) || !d || d>designs || !column(1,n) || !n || p.bag[d-1]) return H::database;
		p.bag[d-1]=n;
	}
	return rc == SQL_NO_DATA ? H::ok : H::database;
}
// Preserve even an inactive generation so an old page cannot replace a newer grant.
inline H ticket(const Tx& tx,uint32 owner,uint32 guest,Reply& p,bool editing = false) {
	Room r;
	auto rc = cz_home::detail::lock(tx,owner,r);
	if (rc != H::ok) return rc;
	if (r.type != room_type) return H::unavailable;
	p.version = r.version;
	cz_home::detail::Grant g;
	rc = cz_home::detail::grant(owner,guest,g);
	if (rc == H::missing) return H::ok;
	if (rc != H::ok) return rc;
	const bool bound = cz_home::detail::bound(tx,owner,guest,g);
	// Hide mismatches like a missing invitation on reads; never treat a hidden
	// row as generation zero on a write. Only owners can reissue inactive rows.
	if (!bound && tx.actor.account_id != owner) return editing ? H::denied : H::ok;
	uint64 now{};
	if (g.state && cz_home::detail::clock(now) != H::ok) return H::database;
	if (!bound && g.state && g.expires > now) return editing ? H::denied : H::ok;
	p.generation = g.generation;
	if (!g.state || g.expires <= now) return H::ok;
	if (g.expires-now > lifetime) return H::invalid;
	p.state = static_cast<uint8>(g.state);
	p.left = static_cast<uint32>(g.expires-now);
	return H::ok;
}
inline H view(const Tx& tx, const Request& q, Reply& p) {
	p = {};
	if (!valid(q) || !same_actor(tx.actor,{q.key.aid,q.key.cid})) return H::denied;
	const auto aid = q.key.aid;
	if (q.mode == own) return floor(tx,aid,p);
	if (q.mode == shop) {
		cz_home::Offer offer;
		H rc = cz_home::quote(tx,product(q.product),offer);
		if (rc != H::ok) return rc;
		p.price = offer.price.zeny;
		if (!q.product) return H::ok;
		Room r;
		rc = cz_home::detail::lock(tx,aid,r);
		if (rc == H::ok) p.version = r.version;
		return rc;
	}
	const uint32 owner = q.mode == outgoing ? aid : q.peer, guest = q.mode == outgoing ? q.peer : aid;
	if (!same_actor(tx.hooks.peer,{q.peer,q.character}) || !cz_home::detail::friends(tx,owner,guest)) return H::denied;
	Reply fresh{};
	H rc = ticket(tx,owner,guest,fresh);
	if (rc != H::ok) return rc;
	if (q.mode == visit) {
		if (fresh.state != 2 || fresh.generation != q.generation) return H::expired;
		rc = floor(tx,owner,fresh); // fresh access, not a reusable view or grant
		if (rc != H::ok) return rc;
	}
	p = fresh;
	return H::ok;
}
inline H arrange(const Tx& tx,const HomeEdit& e) {
	Scene s;
	auto rc = cz_home::access(tx,tx.actor.account_id,cz_home::Action::edit,s);
	if (rc != H::ok) return rc;
	if (s.room.version != e.version) return H::stale;
	cz_home::Layout draft;
	for (const auto& f : s.fixtures) draft.push_back(f.placement);
	if (e.action == place) {
		if (draft.size() >= cz_home::max_placed) return H::limit;
		uint64 copy{};
		if (Sql_Query(sql_handle,"SELECT c.piece_id FROM cz_home_catalog c LEFT JOIN cz_home_layout l "
			"ON l.account_id=c.account_id AND l.piece_id=c.piece_id WHERE c.account_id=%u AND c.design_id=%u "
			"AND c.kind=c.design_id AND l.piece_id IS NULL ORDER BY c.piece_id LIMIT 1 FOR UPDATE",
			tx.actor.account_id,unsigned(e.a)) != SQL_SUCCESS) return H::database;
		if (!one() || !column(0,copy) || !copy) return H::blocked;
		rc = cz_home::place(draft,{copy,cell(e.b),2u*e.c,0},0x55);
	} else {
		auto it = std::find_if(draft.begin(),draft.end(),[&](const auto& item) { return number(item.at) == e.a; });
		if (it == draft.end()) return H::stale;
		if (e.action == move) it->at = cell(e.b);
		else if (e.action == turn) rc = cz_home::rotate(draft,it->piece,(it->direction+2)%8,0x55);
		else if (e.action == recall) rc = cz_home::recall(draft,it->piece);
		else return H::invalid;
	}
	return rc == H::ok ? cz_home::save(tx,e.version,draft,s) : rc;
}
inline H permissions(const Tx& tx,const HomeEdit& e) {
	const uint32 aid = tx.actor.account_id;
	if (e.action == clear) {
		Room r;
		H rc = cz_home::detail::lock(tx,aid,r);
		if (rc != H::ok) return rc;
		if (r.version != e.version || r.type != room_type) return H::stale;
		// Includes revoked friendships: owners never have to re-add a friend to close the door.
		return Sql_Query(sql_handle,"UPDATE cz_home_acl SET state=0 WHERE account_id=%u AND state IN (1,2) "
			"AND owner_char_id>0 AND guest_char_id>0",aid)==SQL_SUCCESS ? H::ok : H::database;
	}
	const uint32 owner = e.action == accept ? e.peer : aid, guest = e.action == accept ? aid : e.peer;
	Reply p{};
	auto rc = ticket(tx,owner,guest,p,true);
	if (rc != H::ok) return rc;
	if (p.generation != e.generation || p.state != e.state || p.version != e.version) return H::stale;
	if (e.action == revoke) return cz_home::revoke(tx,guest,e.generation);
	if (e.action == accept) return cz_home::accept(tx,owner,e.generation);
	cz_home::Invitation i;
	return e.action == invite ? cz_home::invite(tx,guest,i) : H::invalid;
}
inline H change(cz_char::Transaction& outer,const cz_save::Key& k,const HomeEdit& e,const Policy& policy,int32 wallet,int32& next) {
	if (!outer.active || !valid_edit(k,e) || wallet < 0 || next != wallet) return H::invalid;
	const Actor actor{k.aid,k.cid};
	auto h = hooks(actor,{e.peer,e.character},policy);
	const Tx tx{outer,actor,h,true};
	if (e.action != buy) return e.action >= invite ? permissions(tx,e) : arrange(tx,e);
	if (policy.cost[e.a] != e.price) return H::stale;
	if (int64(wallet) < e.price) return H::insufficient;
	if (e.a) {
		Room r;
		const auto rc = cz_home::detail::lock(tx,k.aid,r);
		if (rc != H::ok) return rc;
		if (r.version != e.version) return H::stale;
	}
	const auto offer = product(e.a);
	bool charged = false;
	h.charge = [&](Sql& sql,Actor a,Order order,const Price& price) {
		if (&sql != sql_handle || charged || !same_actor(a,actor) || order.product != offer.product || order.id != offer.id ||
			order.payment != Payment::zeny || price.zeny != e.price || !price.materials.empty()) return H::stale;
		if (!cz_char::changed(Sql_Query(&sql,"UPDATE `%s` SET zeny=zeny-%u WHERE account_id=%u AND char_id=%u "
			"AND delete_date=0 AND zeny=%d LIMIT 1",schema_config.char_db,e.price,k.aid,k.cid,wallet))) return H::database;
		charged = true;
		return H::ok;
	};
	cz_home::Piece copy;
	const H rc = cz_home::purchase(tx,offer,copy);
	if (rc != H::ok) return rc;
	if (!charged || (e.a && (!copy.id || copy.design != e.a || copy.placed))) return H::database;
	next = wallet - int32(e.price);
	return H::ok;
}
} // namespace cz_house
