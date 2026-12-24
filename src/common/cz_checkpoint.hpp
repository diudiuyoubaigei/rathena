// Copyright (c) rAthena Dev Teams - Licensed under GNU GPL
#pragma once

#include <algorithm>
#include <array>
#include <cstddef>
#include <cstring>
#include <type_traits>
#include <vector>
#include "mmo.hpp"
#include "grfio.hpp"

// Only for the authenticated map <-> char link. Never cast an unaligned FIFO to these types.
namespace cz_save {
constexpr uint16 load_request = 0x308c, save_request = 0x308d, check_request = 0x308e;
constexpr uint16 load_result = 0x388d, save_result = 0x388e;
constexpr uint16 index_request = 0x308f, index_result = 0x388f;
constexpr uint16 farm_request = 0x30a4, farm_result = 0x38a4;
constexpr uint8 farm_protocol = 1, farm_flag = 32;
constexpr uint8 market_protocol = 4, market_flag = 64;
constexpr uint8 home_protocol = 1, home_flag = 128;
enum class FarmAction : uint8 { status = 1, start, water, uproot, claim, harvest };
constexpr uint16 hello = 0x0ce0, capabilities = 0x0ce1, warehouse_request = 0x0ce2, warehouse_result = 0x0ce3;
constexpr uint16 web_revision = 1, web_features = 7; // framed inventory, keyset directory, versioned moves
constexpr uint8 movement = 16, page_rows = 50, candidate_limit = 128, batch_limit = 64;
enum class Action : uint8 { lookup = 1, open = 2, take = 3, deposit = 4 };
enum class Reason : uint8 { ok, syncing, stale, invalid, disabled, scene, fighting, occupied, protected_item, weight, space, amount, uncertain, unsupported, not_committed };
using Digest = std::array<uint8,32>;
using Versions = std::array<uint64,16>;
constexpr uint8 accepted = 0xc6, schema = 1;
constexpr uint32 fragment_bytes = 48000, max_bytes = 1024 * 1024;
constexpr uint8 pack = 0, cart = 1, shared = 2, extended = 3, caches = 4;
constexpr uint8 quit = 1, handoff = 2, auto_trade = 4, selection = 8;
constexpr uint8 slots = 16;
using Bytes = std::vector<uint8>;

enum class Result : uint8 { committed, absent, retry, stale, invalid, unavailable, full, denied, changed, market_limit,
	home_missing, home_owned, home_expired, home_blocked };

#pragma pack(push, 1)
struct Session { uint64 epoch, revision; uint8 bank_enabled, directory_enabled, transfer_enabled; };
struct Key { uint32 aid, cid; uint64 epoch, operation, expected; };
struct Resume { Key key; uint8 leaving; };
// Query mode is outside the digest. Keep the original business intent unchanged
// across a lost reply; no browser-supplied round, price, limit or reward.
struct FarmLimit { uint32 id, maximum, weight; };
struct FarmIntent {
	Key key;
	uint64 pack_version, rounds[3];
	int32 wallet;
	uint32 weight, capacity;
	uint8 protocol;
	FarmAction action;
	uint8 slot, choice;
	FarmLimit limits[9];
};
struct FarmFrame { FarmIntent intent; uint32 checksum; uint8 query; };
struct FarmPlot {
	uint64 round;
	uint32 crop, left;
	uint16 due, gain;
	uint8 watered;
};
struct FarmReply {
	Key key;
	uint64 revision, pack_version;
	int32 wallet;
	uint32 checksum;
	uint8 protocol;
	Result result;
	int8 code;
	FarmPlot plots[3];
};
struct Container { uint8 kind, number; uint64 version; };
struct Load { Key key; Container target; uint8 mode; };
struct Loaded { Load request; uint64 version; Result result; };
struct Fragment { Key key; uint32 bytes, checksum; uint16 index, count; };
// Body: Manifest, mmo_charstatus, [Container + s_storage] in cache order, then registry deltas.
struct Manifest { Key key; uint8 flags, mask; uint32 changes; int32 bank_before, deposit; };
// Exclusive counter intent. Never carries a writable bag snapshot. Goods moving in
// or out use the locked inventory revision plus server-side stack/weight limits.
// kind=0 is a claim. For offers hours=24/72 means a new listing, otherwise
// bind every shown term to a locked public row, including the cumulative fee base.
struct MarketTerms {
	uint32 price, listed, step, high, remaining, gross;
	uint8 kind, hours;
};
struct MarketPayout {
	uint64 claim_id, version, order;
	uint32 balance;
	uint8 reason, protocol;
	uint8 group, stacks; // shelf and stackability, from the map server's item database
	uint32 weight, capacity, unit_weight;
	uint64 pack_version;
	uint16 maximum, before;
	item goods{}; // what the thing is, see identity(); empty when only gold moves
	MarketTerms trade{};
};
// Account room changes share the existing immutable checkpoint and receipt.
// No layout, furniture identity or wallet snapshot supplied by a client.
struct HomeEdit {
	uint64 version, generation;
	uint32 peer, character, price;
	uint8 protocol, action, a, b, c, state;
};
struct Registry { uint32 index; uint8 kind, name_len, data_len; };
struct Receipt { Key key; uint64 revision; uint32 checksum; int32 wallet, bank; Result result; uint16 touched; };
// Only map and char see owner, cursor, persistent row ids, digest or UID. Web addresses
// a single immutable page by its request number and a 1-based position on that page.
struct IndexCursor { uint64 versions[slots], filter; uint32 row; uint8 storage; };
struct IndexRequest { Key key; IndexCursor after; int16 bound; uint8 count; };
struct IndexReply { Key key; IndexCursor next; uint32 total; Result result; uint8 count,more; };
struct IndexRow { uint64 version; Digest digest; item data; uint8 storage; };
// An ordinary save precedes every move. The business frame has no inventory snapshot:
// char reloads the locked authoritative rows and applies only the specified deltas.
struct Movement {
	uint64 pack_version, storage_version; Digest digest;
	uint32 weight, capacity, unit_weight; // map-authoritative, checked again with wide arithmetic
	Action action; uint8 storage,count;
};
struct MoveLine { item source; uint16 index,amount,pack_before,maximum; };
// No SQL ids, account identifiers or item UIDs cross this boundary.
struct WebRequest { uint32 nonce,page; Action action; int8 bound; uint8 count,slot; uint16 amount; };
struct WebMaterial { uint16 index; uint32 nameid; uint16 keep,expected; };
struct WebReply { uint32 nonce,page,total; Action action; Reason reason; uint8 more,count; };
struct WebRow {
	uint32 nameid; uint16 amount,limit; uint8 storage,bound,refine,grade,identified;
	Reason reason; uint32 cards[MAX_SLOTS]; s_item_randomoption options[MAX_ITEM_RDM_OPT];
};
#pragma pack(pop)

// Mix every layout the peers exchange; protocol changes also bump the explicit revision.
constexpr uint32 abi_value() {
	uint32 code = 0x435a0109u;
	for (uint32 word : std::initializer_list<uint32>{sizeof(item), sizeof(s_storage), sizeof(mmo_charstatus),
		sizeof(s_storage_table), sizeof(Resume), sizeof(Session), sizeof(Manifest), sizeof(Receipt), sizeof(Fragment), sizeof(Load),
		sizeof(IndexRequest), sizeof(IndexReply), sizeof(IndexRow), sizeof(Movement), sizeof(MoveLine),
		sizeof(MarketPayout), offsetof(MarketPayout,goods), market_protocol, market_flag,
		sizeof(HomeEdit), offsetof(HomeEdit,price), home_protocol, home_flag,
		sizeof(FarmFrame), sizeof(FarmReply), offsetof(FarmIntent,limits), offsetof(FarmReply,plots), farm_protocol,
		offsetof(item, option), offsetof(item, unique_id), offsetof(s_storage, u), offsetof(mmo_charstatus, inventory_slots),
		offsetof(mmo_charstatus, skill), MAX_INVENTORY, MAX_STORAGE, MAX_CART, MAX_ITEM_RDM_OPT, MAX_SLOTS, PACKETVER})
		code = (code ^ word) * 16777619u;
	return code;
}
constexpr uint32 abi = abi_value();
static_assert(sizeof(HomeEdit) == 34 && std::is_trivially_copyable<HomeEdit>::value);
static_assert(sizeof(MarketPayout) == 82 + sizeof(item) && std::is_trivially_copyable<MarketPayout>::value);
static_assert(sizeof(FarmIntent) == 188 && sizeof(FarmFrame) == 193);
static_assert(sizeof(FarmPlot) == 21 && sizeof(FarmReply) == 122 && sizeof(FarmReply) <= 512);
static_assert(std::is_trivially_copyable<FarmFrame>::value && std::is_trivially_copyable<FarmReply>::value);
static_assert(sizeof(mmo_charstatus) + 25 + sizeof(Session) < UINT16_MAX);
static_assert(sizeof(Loaded) + 4 + sizeof(s_storage) < UINT16_MAX);
static_assert(sizeof(Fragment) + 4 + fragment_bytes < UINT16_MAX);
static_assert(sizeof(Manifest) + sizeof(mmo_charstatus) + caches * (sizeof(Container) + sizeof(s_storage)) < max_bytes);
static_assert(MAX_INVENTORY == 600 && MAX_STORAGE == 600 && MAX_CART == 100);
static_assert(sizeof(WebRequest)==14 && sizeof(WebMaterial)==10 && sizeof(WebReply)==16 && sizeof(WebRow)==55);
static_assert(4 + sizeof(IndexReply) + page_rows*sizeof(IndexRow) < UINT16_MAX);
static_assert(4 + sizeof(WebReply) + page_rows*sizeof(WebRow) < INT16_MAX);
static_assert(4 + sizeof(IndexRequest) + candidate_limit*sizeof(t_itemid) < UINT16_MAX);
static_assert(sizeof(Manifest)+sizeof(mmo_charstatus)+sizeof(Movement)+batch_limit*sizeof(MoveLine)<max_bytes);

// SQL row numbers are table-local. Compare every instance field independently of its row.
inline bool equivalent(item a, item b) {
	a.id = b.id = 0;
	return std::memcmp(&a,&b,sizeof(item)) == 0;
}
inline bool same_stack(const item& a, const item& b) {
	return a.nameid && a.nameid == b.nameid && a.identify == b.identify && a.refine == b.refine &&
		a.attribute == b.attribute && a.bound == b.bound && a.unique_id == b.unique_id &&
		a.expire_time == b.expire_time && a.enchantgrade == b.enchantgrade &&
		std::memcmp(a.card,b.card,sizeof(a.card)) == 0 && std::memcmp(a.option,b.option,sizeof(a.option)) == 0;
}

// A bare stack without any per-instance state. The map server also checks the item type and
// its storage restriction (cz_warehouse.inc); the char server has no item database.
inline bool plain_material(const item& it) {
	if (!it.nameid || it.identify != 1 || it.expire_time || it.favorite || it.equip || it.equipSwitch ||
		it.unique_id || it.bound || it.refine || it.attribute || it.enchantgrade || it.amount <= 0 || it.amount > MAX_AMOUNT) return false;
	for (int i=0;i<MAX_SLOTS;++i) if (it.card[i]) return false;
	for (int i=0;i<MAX_ITEM_RDM_OPT;++i) if (it.option[i].id || it.option[i].value || it.option[i].param) return false;
	return true;
}

inline bool same(const Key& a, const Key& b) { return std::memcmp(&a, &b, sizeof(Key)) == 0; }
// Everything that tells one instance from another. The row number and the count belong
// to a bag slot. The struct is packed, so equal instances are equal bytes.
inline item identity(item it) {
	it.id = 0;
	it.amount = 0;
	return it;
}
inline bool identical(const item& a, const item& b) {
	const item x = identity(a), y = identity(b);
	return std::memcmp(&x,&y,sizeof(item)) == 0;
}
// The market never holds rented, bound, worn, switch-set or locked things, nor pet eggs.
inline bool free_item(const item& it) {
	return it.nameid && it.nameid <= INT32_MAX && !it.expire_time && !it.bound && !it.equip && !it.equipSwitch &&
		!it.favorite && it.card[0] != 0x0100 && it.identify >= 0 && it.identify <= 1;
}
// A buy request asks for the bare item, so every seller's copy is exactly the same.
inline item bare(t_itemid id) {
	item it{};
	it.nameid = id;
	it.identify = 1;
	return it;
}
inline bool valid_goods(const MarketPayout& p) {
	return free_item(p.goods) && !p.goods.id && !p.goods.amount && p.group >= 1 && p.group <= 4 && p.stacks <= 1 &&
		(p.stacks ? !p.goods.unique_id : p.balance == 1 || p.goods.unique_id || !p.pack_version);
}
inline bool valid_payout(const MarketPayout& p) {
	const MarketTerms empty{};
	if (std::memcmp(&empty,&p.trade,sizeof(empty)) || p.protocol != market_protocol || !p.claim_id || !p.version || p.version == UINT64_MAX || !p.order || !p.balance) return false;
	if (!p.goods.nameid) return (p.reason == 2 || p.reason == 3) && p.balance <= MAX_ZENY && !p.weight && !p.group && !p.stacks &&
		!p.capacity && !p.unit_weight && !p.pack_version && !p.maximum && !p.before;
	return (p.reason == 1 || p.reason == 4) && valid_goods(p) && p.pack_version && (p.stacks || !p.before) &&
		p.pack_version < UINT64_MAX-1 && p.maximum && p.maximum <= MAX_AMOUNT && uint64(p.before)+p.balance <= p.maximum &&
		p.capacity && uint64(p.weight)+uint64(p.unit_weight)*p.balance <= p.capacity;
}
inline bool sends_goods(const MarketPayout& p) {
	return p.trade.kind && (p.trade.hours ? p.trade.kind != 2 : p.trade.kind == 2);
}
inline bool changes_pack(const MarketPayout& p) {
	return p.trade.kind ? sends_goods(p) : p.goods.nameid != 0;
}
inline uint64 market_cost(const MarketPayout& p) {
	return !p.trade.kind || sends_goods(p) ? 0 : uint64(p.trade.price) * (p.trade.kind == 2 ? p.balance : 1u);
}
inline uint64 market_gross(const MarketPayout& p) {
	return sends_goods(p) ? uint64(p.trade.price) * (p.trade.kind == 2 ? p.balance : 1u) : 0;
}
inline uint64 market_fee(const MarketPayout& p) {
	return (uint64(p.trade.gross) + market_gross(p))/50 - p.trade.gross/50;
}
inline bool valid_terms(const MarketPayout& p) {
	const auto& t = p.trade;
	if (p.protocol != market_protocol || p.claim_id || p.reason || !free_item(p.goods) || p.goods.id || p.goods.amount ||
		!p.balance || p.balance > MAX_AMOUNT || !t.kind || t.kind > 3 || !t.price || t.price > MAX_ZENY ||
		(t.kind == 3 ? !t.step || t.step > MAX_ZENY : t.step || t.high) ||
		(t.kind == 2 && (uint64(t.price)*p.balance > MAX_ZENY || !identical(p.goods,bare(p.goods.nameid))))) return false;
	if (t.hours) return (t.hours == 24 || t.hours == 72) && !p.version && !p.order && !t.remaining &&
		!t.listed && !t.high && !t.gross;
	if (!p.order || !p.version || p.version == UINT64_MAX || !t.listed || t.listed > MAX_ZENY ||
		!t.remaining || t.remaining > MAX_AMOUNT || (t.kind == 2 ? p.balance > t.remaining : p.balance != t.remaining) ||
		(t.kind != 2 && t.gross)) return false;
	if (t.kind == 3) return (!t.high || t.high >= t.listed) &&
		t.price >= (t.high ? uint64(t.high)+t.step : t.listed);
	return t.price == t.listed && (t.kind != 2 || (uint64(t.gross)+uint64(t.remaining)*t.price <= MAX_ZENY &&
		t.gross % t.price == 0 && uint64(t.gross)/t.price + t.remaining <= MAX_AMOUNT));
}
inline bool valid_counter(const MarketPayout& p) {
	if (!p.trade.kind) return valid_payout(p);
	if (!valid_terms(p) || !valid_goods(p) || (p.trade.kind == 2 && !p.stacks)) return false;
	if (!sends_goods(p)) return !p.pack_version && !p.before && !p.weight && !p.unit_weight && !p.capacity && !p.maximum;
	return p.pack_version && p.pack_version < UINT64_MAX-1 && p.before >= p.balance && p.before <= MAX_AMOUNT &&
		(p.stacks || p.before == p.balance) && uint64(p.unit_weight)*p.before <= p.weight && market_gross(p) > market_fee(p);
}
inline bool payout_receipt(const Manifest& m, const MarketPayout& p, int32 before, const Receipt& ack) {
	return m.flags == market_flag && !m.mask && !m.deposit && !m.changes && valid_counter(p) && before >= 0 && before <= MAX_ZENY &&
		same(m.key,ack.key) && m.key.expected < UINT64_MAX-1 && ack.revision == m.key.expected+1 && !ack.touched &&
		m.bank_before >= 0 && ack.bank == m.bank_before && ack.wallet >= 0 && ack.wallet <= MAX_ZENY &&
		int64(before)+(p.goods.nameid ? 0 : p.balance)-int64(market_cost(p)) == ack.wallet;
}
inline uint8 slot(uint8 kind, uint8 number) {
	if (kind == TABLE_STORAGE && number < slots) return number ? extended : shared;
	if (!number && (kind == TABLE_INVENTORY || kind == TABLE_CART)) return kind - 1;
	return caches;
}
inline uint32 owner(const Key& k, uint8 kind) { return kind == TABLE_STORAGE ? k.aid : k.cid; }
inline uint32 checksum(const Bytes& bytes) { return static_cast<uint32>(grfio_crc32(bytes.data(), static_cast<uint32>(bytes.size()))); }
inline uint16 fragments(uint32 n) { return static_cast<uint16>((n + fragment_bytes - 1) / fragment_bytes); }
inline bool valid_frame(const Fragment& h, size_t n) {
	return h.key.aid && h.key.cid && h.key.epoch && h.key.operation && h.bytes <= max_bytes &&
		h.bytes >= sizeof(Manifest) + sizeof(mmo_charstatus) && h.count == fragments(h.bytes) && h.index < h.count &&
		n == std::min(fragment_bytes, h.bytes - h.index * fragment_bytes);
}
inline bool valid_store(const Key& k, const Container& c, const s_storage& s, bool loading) {
	if (slot(c.kind, c.number) >= caches || s.type != c.kind || s.stor_id != c.number || s.id != owner(k, c.kind)) return false;
	const int32 n = s.type == TABLE_CART ? MAX_CART : s.type == TABLE_STORAGE ? MAX_STORAGE : MAX_INVENTORY;
	if (s.max_amount != n || s.amount > n) return false;
	const item* rows = s.type == TABLE_CART ? s.u.items_cart : s.type == TABLE_STORAGE ? s.u.items_storage : s.u.items_inventory;
	int32 used = 0;
	for (int32 i = 0; i < n; ++i) {
		if (!rows[i].nameid) { if (rows[i].amount) return false; continue; }
		if (rows[i].amount < 1 || rows[i].amount > MAX_AMOUNT || rows[i].bound < 0 || rows[i].bound >= BOUND_MAX) return false;
		++used;
	}
	// Only the storage UI maintains amount on map. Count pack/cart before serialising.
	return (!loading && s.type != TABLE_STORAGE) || used == s.amount;
}
inline bool append(Bytes& out, const void* p, size_t n) {
	if (n > max_bytes || out.size() > max_bytes - n) return false;
	if (n) out.insert(out.end(), static_cast<const uint8*>(p), static_cast<const uint8*>(p) + n);
	return true;
}
template<typename T> bool put(Bytes& out, const T& value) {
	static_assert(std::is_trivially_copyable<T>::value);
	return append(out, &value, sizeof(T));
}
struct Reader {
	const Bytes& bytes;
	size_t at = 0;
	bool read(void* out, size_t n) {
		if (at > bytes.size() || n > bytes.size() - at) return false;
		if (n) std::memcpy(out, bytes.data() + at, n);
		at += n;
		return true;
	}
	template<typename T> bool get(T& out) { return read(&out, sizeof(out)); }
	bool done() const { return at == bytes.size(); }
};
} // namespace cz_save
