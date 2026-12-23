// Personal training stopwatch. Owned by one authenticated map session, never saved.
#pragma once

#include <cstdint>
#include <cstring>

namespace cz_dummy {
constexpr int seconds[] = {10, 30, 60};
constexpr int wait_ms = 60000;
constexpr const char* notice = "cz_dummy_info::OnSplit";

enum Phase : int { Empty, Waiting, Running, Complete, Expired };

struct Trial {
	int gid{}, map{}, kind{}; // 1 = small, 2 = medium, 3 = large
	int64_t armed{}, first{}, damage[3]{};
	int notified{-1}; // 0: first blow, 1..3: closed windows

	bool target(int id, int field, int type, const char* event) const {
		return gid && gid == id && map == field && type == 21063 + kind &&
			std::strcmp(event, "cz_dummy::OnDead") == 0;
	}

	Phase phase(int64_t now) const {
		if (!gid) return Empty;
		if (!damage[0]) return now >= armed && now - armed < wait_ms ? Waiting : Expired;
		return now - first < seconds[2] * 1000 ? Running : Complete;
	}

	// Half-open cumulative windows include the first hit, even at server tick zero.
	// The packet's raw damage may be larger than the actual remaining HP.
	bool hit(int64_t now, uint32_t before, uint32_t after) {
		if (before <= after || now < armed) return false;
		const auto state = phase(now);
		if (state == Waiting) first = now;
		else if (state != Running || now < first) return false;
		for (int i = 0; i < 3; ++i)
			if (now - first < seconds[i] * 1000)
				damage[i] += before - after;
		return state == Waiting; // only the opening hit schedules a notification
	}

	int closed(int64_t now) const {
		int n = 0;
		while (n < 3 && damage[0] && now - first >= seconds[n] * 1000) ++n;
		return n;
	}

	// Queued events are hints, not the clock. An old or late wakeup can never
	// advance a new round or deliver the same split a second time.
	bool notify(int64_t now) {
		if (!damage[0] || now < first || closed(now) <= notified) return false;
		notified = closed(now);
		return true;
	}
};
} // namespace cz_dummy
