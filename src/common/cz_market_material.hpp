// Copyright (c) rAthena Dev Teams - Licensed under GNU GPL
#pragma once
#include "mmo.hpp"

namespace cz_market {
// Explicit Renewal buy-request allowlist; the item DB policy is still mandatory.
inline constexpr bool material(t_itemid id) {
	switch (id) {
		case 756: case 757: case 984: case 985: // rough/refined Oridecon, Elunium
		case 909: case 914: case 935: // Jellopy, Fluff, Shell
		case 998: case 999: case 1002: case 1003: // Iron, Steel, Iron Ore, Coal
		case 1010: case 1011: // Phracon, Emveretarcon
			return true;
		default:
			return false;
	}
}
} // namespace cz_market
