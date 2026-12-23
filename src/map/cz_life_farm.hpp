// Copyright (c) rAthena Dev Teams - Licensed under GNU GPL
#pragma once

#include <array>
#include <cstdint>
#include <memory>

#include <common/cz_checkpoint.hpp>
#include <common/timer.hpp>

class map_session_data;
struct script_state;

namespace cz_map {

// A farm request owns its durable business intent until the script continuation
// has consumed the validated result.  It deliberately stores no script_state*:
// script states are found again through st_db and checked against this identity.
enum class FarmPhase : uint8 { checkpoint, intent, loading, ready };

struct FarmPending {
	cz_save::FarmIntent intent{};
	cz_save::FarmReply reply{};
	std::unique_ptr<s_storage> before;
	std::array<cz_save::FarmPlot,3> source{};
	uint64 ticket{};                 // independent from script_state::id
	uint64 checkpoint_operation{};   // ordinary save which fences this intent
	uint64 operation{};              // immutable farm operation used for roster/release
	uint64 epoch{};
	uint32 script_id{};              // lookup key in st_db, never a pointer
	int32 script_rid{}, script_oid{}, npc_id{}, script_pos{};
	int16 map{}, x{}, y{};
	uint16 inventory_slots{};
	uint32 checksum{};
	t_tick started{}, sent{};
	uint8 attempts{};
	int8 result{};
	FarmPhase phase{FarmPhase::checkpoint};
	bool checkpoint_replayed{}; // An absent lookup already triggered a resend of the frozen save.
	bool query_sent{}, cancelled{}, timed_out{};
};

// Returned by farm_call while the script line is waiting for the char reply.
constexpr int32 farm_wait = INT32_MIN;

bool farm_pending(const map_session_data& sd);
uint64 farm_operation(const map_session_data& sd);

// Called by the custom script builtins.  The call either returns a synchronous
// rejection/result or farm_wait after freezing the authenticated session.
int32 farm_call(script_state& st, cz_save::FarmAction action, uint8 slot, uint8 choice);

// Inter-server and checkpoint hooks.  They consume malformed/late frames only
// after fencing the session; a false return means the packet was not farm-owned.
bool farm_received(int32 fd);
bool farm_checkpoint_committed(map_session_data& sd);
bool farm_load_received(map_session_data& sd, uint8 i, const cz_save::Loaded& response, const s_storage& snapshot);
void farm_recover(map_session_data& sd, bool reconnect);

} // namespace cz_map
