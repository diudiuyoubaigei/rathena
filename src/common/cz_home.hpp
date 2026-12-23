// Copyright (c) rAthena Dev Teams - Licensed under GNU GPL
#pragma once

#include <algorithm>
#include <vector>
#include <common/mmo.hpp>

// Internal values, not wire structs. Account identities, policy and prices are server-side.
namespace cz_home {
inline constexpr uint32 max_placed = 40;

enum class Result : uint8 {
	ok, disabled, invalid, denied, missing, already_owned, stale, expired,
	insufficient, unavailable, limit, blocked, database
};
enum class Kind : uint8 { bed = 1, bookshelf, fireplace, storage, achievement, boss };
enum class Action : uint8 { enter = 1, teleport, reconnect, interact, edit, purchase };
enum class Product : uint8 { starter = 1, furniture };
enum class Payment : uint8 { zeny = 1, materials };

struct Actor { uint32 account_id{}, char_id{}; };
struct Room { uint32 owner{}, type{}; uint64 version{}; };
struct Invitation {
	uint32 owner{}, guest{};
	uint64 generation{}, expires_at{}; // DB Unix seconds; acceptance never extends it
	bool accepted{};
};
struct Order {
	Product product{};
	uint32 id{}; // starter room type or furniture design, never an inventory item
	Payment payment{};
};
struct Material { t_itemid id{}; uint32 amount{}; };
struct Price { uint32 zeny{}; std::vector<Material> materials; };
struct Offer { Price price; Kind kind{}; uint8 directions{}; };
struct Piece {
	uint64 id{}; // one permanent catalogue row per purchased copy
	uint32 design{};
	Kind kind{};
	bool placed{};
	uint8 directions{}; // zero if the design is no longer available; ownership survives
};
struct Cell { int32 x{}, y{}; };
struct Placement {
	uint64 piece{};
	Cell at{};
	uint32 direction{}; // map/path.hpp directions 0..7, not a client-supplied mask
	uint64 record{}; // achievement/boss record only; 0 clears the display
};
using Layout = std::vector<Placement>;
struct Fixture {
	Placement placement;
	uint32 design{};
	Kind kind{};
	uint8 directions{};
};
struct Scene {
	Room room;
	std::vector<Cell> landings;
	std::vector<Fixture> fixtures;
	uint64 expires_at{}; // 0 for owner; never a reusable authorization token
	uint32 storage_account{}; // only set by a checked storage interaction
};

// Draft edits are local only. Preview AND save re-resolve all copies and geometry.
inline constexpr bool coordinate(Cell c) {
	return c.x >= 0 && c.x <= INT16_MAX && c.y >= 0 && c.y <= INT16_MAX;
}
inline constexpr bool allows(uint8 mask, uint32 direction) {
	return direction < 8 && (mask & (1u << direction));
}
inline auto locate(Layout& draft, uint64 id) {
	return std::find_if(draft.begin(), draft.end(), [id](const Placement& p) { return p.piece == id; });
}
[[nodiscard]] inline Result place(Layout& draft, const Placement& p, uint8 directions) {
	if (!p.piece || !coordinate(p.at) || !allows(directions, p.direction) || locate(draft, p.piece) != draft.end()) return Result::invalid;
	if (draft.size() >= max_placed) return Result::limit;
	draft.push_back(p);
	return Result::ok;
}
[[nodiscard]] inline Result rotate(Layout& draft, uint64 id, uint32 direction, uint8 directions) {
	auto it = locate(draft, id);
	if (it == draft.end()) return Result::missing;
	if (!allows(directions, direction)) return Result::invalid;
	it->direction = direction;
	return Result::ok;
}
[[nodiscard]] inline Result recall(Layout& draft, uint64 id) {
	auto it = locate(draft, id);
	if (it == draft.end()) return Result::missing;
	draft.erase(it);
	return Result::ok;
}
} // namespace cz_home
