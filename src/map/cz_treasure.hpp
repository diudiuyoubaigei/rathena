// Copyright (c) rAthena Dev Teams - Licensed under GNU GPL
// Treasure maps: the two items. Their type and script come from tools/cz-qol/make_imports.py,
// the hunt itself is npc/custom/cz/cz_adventure.txt.
#pragma once

#include <common/mmo.hpp>

namespace cz_treasure {
constexpr t_itemid map_item = 7962, shovel = 6381;

// Neither opens a target cursor, so both also work while mounted or sitting.
constexpr bool tool(t_itemid id) {
	return id == map_item || id == shovel;
}
} // namespace cz_treasure
