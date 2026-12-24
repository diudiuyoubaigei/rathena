// Riding tamed animals, and the race track where everybody rides at one pace.
#pragma once

#include <common/cbasetypes.hpp>

struct map_data;
class map_session_data;

namespace cz_ride {
constexpr uint16 pace = 90; // quicker than any plain mount, the same for everybody

struct Track {
	uint16 speed{}; // fixed walking speed, 0 = not on the track
	bool lent{};    // this mount belongs to the track and is taken back
};

bool allowed(const map_data& field);
void track(map_session_data& sd, int32 stage); // 0 off, 1 waiting on the grid, 2 running
void entering(map_session_data& sd, const map_data* field);
}
