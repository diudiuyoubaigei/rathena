// Copyright (c) rAthena Dev Teams - Licensed under GNU GPL
#pragma once
#include <common/mmo.hpp>

// One generated economy for both authenticated peers. The map uses only crop
// ids/prices for item_db admission and receipt checks; char owns all rolls.
namespace cz_life {
enum class Food : uint32 { none, str_food, agi_food, vit_food, dex_food, int_food, luk_food };

struct Item {
	t_itemid id = 0;
	uint32 amount = 0;
};

namespace rules {
struct Activity { uint32 limit, seconds; Item probe; };
struct Crop { t_itemid id; uint32 price, hours, low, high; };
struct Recipe { Food food; uint32 price; Item first, second; };
struct Drop {
	t_itemid id;
	uint32 weight, low = 1, high = 1, scale = 0, divisor = 1, xp = 0;
	uint32 chance(uint32 level) const { return weight + level * scale / divisor; }
};
#include <common/cz_life_rules.inc>
} // namespace rules
} // namespace cz_life
