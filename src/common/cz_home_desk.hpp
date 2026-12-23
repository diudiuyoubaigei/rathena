// Copyright (c) rAthena Dev Teams - Licensed under GNU GPL
#pragma once
#include "cz_checkpoint.hpp"
#include "cz_home.hpp"

// Authenticated map <-> char only. The NPC sees a compact, read-only floor,
// not catalogue ids, owner identifiers, ACL generations or database keys.
namespace cz_house {
using cz_save::HomeEdit;
constexpr uint16 request = 0x30a6, result = 0x38a6;
constexpr uint8 columns = 7, rows = 6, cells = columns * rows, entrance = 39, designs = 6;
constexpr uint32 lifetime = 600;
enum View : uint8 { own, shop, outgoing, incoming, visit };
enum Edit : uint8 { buy = 1, place, move, turn, recall, invite, accept, revoke, clear };
enum Code : int8 { ok = 1, unknown = -1, closed = -2, stale = -3, missing = -4,
	denied = -5, blocked = -6, expired = -7, busy = -8, insufficient = -9, owned = -10 };
#pragma pack(push,1)
struct Request {
	cz_save::Key key{};
	uint64 generation{};
	uint32 peer{}, character{};
	uint8 protocol{}, mode{}, product{};
};
struct Reply {
	Request query{};
	uint64 version{}, generation{};
	uint32 price{}, left{}, bag[designs]{};
	uint8 grid[cells]{}, state{};
	int8 code{};
};
#pragma pack(pop)
static_assert(sizeof(Request)==51 && sizeof(Reply)==143 && std::is_trivially_copyable<Reply>::value);
inline bool active(uint64 v) { return v && v != UINT64_MAX; }
inline bool address(int64 v) { return v >= 1 && v <= cells && v != entrance; }
inline bool friend_pair(const cz_save::Key& k, uint32 aid, uint32 cid) {
	return aid && cid && aid != k.aid && cid != k.cid;
}
inline bool valid(const Request& q) {
	if (q.protocol != cz_save::home_protocol || !q.key.aid || !q.key.cid || !q.key.epoch || !q.key.operation ||
		q.key.expected == UINT64_MAX || q.mode > visit) return false;
	if (q.mode <= shop) return !q.generation && !q.peer && !q.character && (!q.product || (q.mode == shop && q.product <= designs));
	return !q.product && friend_pair(q.key,q.peer,q.character) && (q.mode == visit ? q.generation != 0 : !q.generation);
}
inline bool matches(const Reply& p, const Request& q) {
	if (!valid(q) || std::memcmp(&p.query,&q,sizeof(q))) return false;
	if (p.code != ok) {
		Reply empty{}; empty.query=q; empty.code=p.code;
		return p.code >= owned && p.code <= unknown && !std::memcmp(&p,&empty,sizeof(p));
	}
	unsigned count = 0;
	for (uint8 i=0; i<cells; ++i) if (p.grid[i]) {
		if ((q.mode != own && q.mode != visit) || p.grid[i] > 4*designs || !address(i+1) || ++count > cz_home::max_placed) return false;
	}
	for (uint8 i=0; i<designs; ++i) if (p.bag[i] && q.mode != own) return false;
	if (q.mode == shop) return p.price && p.price <= MAX_ZENY && !p.state && !p.generation && !p.left &&
		(q.product ? active(p.version) : !p.version);
	if (p.price || !active(p.version)) return false;
	if (q.mode == own) return !p.state && !p.generation && !p.left;
	if (q.mode == visit) return p.state == 2 && p.generation == q.generation && p.left && p.left <= lifetime;
	return p.state <= 2 && (p.state ? p.generation && p.left && p.left <= lifetime : !p.left);
}
inline bool valid_edit(const cz_save::Key& k, const HomeEdit& e) {
	if (!k.aid || !k.cid || !k.epoch || !k.operation || k.expected >= UINT64_MAX-1 || e.protocol != cz_save::home_protocol ||
		!e.action || e.action > clear) return false;
	if (e.action >= invite && e.action <= revoke) {
		if (!friend_pair(k,e.peer,e.character) || !active(e.version) || e.price || e.a || e.b || e.c || e.state > 2 ||
			(e.state && !e.generation)) return false;
		if (e.action == invite) return e.generation != UINT64_MAX;
		return e.action == accept ? e.state == 1 : e.state != 0;
	}
	if (e.peer || e.character || e.state || e.generation) return false;
	if (e.action == buy) return e.price && e.price <= MAX_ZENY && e.a <= designs && !e.b && !e.c &&
		(e.a ? active(e.version) : !e.version);
	if (!active(e.version) || e.price) return false;
	if (e.action == clear) return !e.a && !e.b && !e.c;
	if (e.action == place) return e.a && e.a <= designs && address(e.b) && e.c <= 3;
	return address(e.a) && !e.c && (e.action == move ? address(e.b) && e.b != e.a : !e.b);
}
// Bind an explicit action to a fresh page; no price, room owner, friend id,
// catalogue key or layout version is a script operand.
inline int32 prepare(const Reply& p, const Request& q, int64 op, int64 a, int64 b, int64 c, HomeEdit& out) {
	out = {};
	if (p.code != ok || !matches(p,q) || op < buy || op > clear || a < 0 || a > cells || b < 0 || b > cells || c < 0 || c > 3) return stale;
	const auto mode = op == buy ? shop : (op == invite || op == revoke) ? outgoing : op == accept ? incoming : own;
	if (q.mode != mode || (mode != own && (a || b || c))) return stale;
	HomeEdit e{p.version,p.generation,q.peer,q.character,p.price,cz_save::home_protocol,
		static_cast<uint8>(op),static_cast<uint8>(op == buy ? q.product : a),static_cast<uint8>(b),static_cast<uint8>(c),p.state};
	if (!valid_edit(q.key,e)) return stale;
	if (op == place && (!p.bag[a-1] || p.grid[b-1] || std::count(p.grid,p.grid+cells,0) <= cells-cz_home::max_placed)) return blocked;
	if (op >= move && op <= recall && (!p.grid[a-1] || (op == move && p.grid[b-1]))) return blocked;
	out = e;
	return ok;
}
inline bool receipt(const cz_save::Manifest& m, const HomeEdit& e, int32 wallet, const cz_save::Receipt& ack) {
	return m.flags == cz_save::home_flag && !m.mask && !m.changes && !m.deposit && valid_edit(m.key,e) &&
		cz_save::same(m.key,ack.key) && ack.revision == m.key.expected+1 && !ack.touched && m.bank_before >= 0 &&
		ack.bank == m.bank_before && wallet >= 0 && ack.wallet >= 0 && int64(wallet)-e.price == ack.wallet;
}
} // namespace cz_house
