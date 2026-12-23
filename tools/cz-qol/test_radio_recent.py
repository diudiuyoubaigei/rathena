#!/usr/bin/env python3
"""Offline contracts and synthetic selections for jukebox previews (no script VM)."""
from pathlib import Path
import re
import unittest


ROOT = Path(__file__).resolve().parents[2]
SOURCE = (ROOT / 'npc/custom/cz/cz_services.txt').read_text(encoding='utf-8').split('::cz_jukebox')[1].split('\n}')[0]
SCRIPT = re.sub(r'//.*', '', SOURCE)
HEAD, REST = SCRIPT.split('case 7:')
RECENT, PREVIEW = REST.split('if (.@n < 1 || .@n > 150) close;')
RECORD, AFTER = PREVIEW.split('.@pos = inarray(cz_bgm_fav, .@n);')
LIMIT = int(re.search(r'\.@recent_limit = (\d+);', HEAD)[1])


def request(history, song):
    """Model copyarray's overlapping right shift, not a playback acknowledgement."""
    if not 1 <= song <= 150:
        return
    move = history.index(song) if song in history else min(LIMIT - 1, len(history))
    history[1:1 + move] = history[:move]
    history[:1] = [song]


def choose(history, shown, pick, confirm=False):
    # Zero-based song rows followed by refresh, clear and cancel.
    if not shown or shown != history:
        return None
    if pick == len(shown) + 1 and confirm:
        history.clear()
    elif 0 <= pick < len(shown):
        request(history, shown[pick])
        return shown[pick]


class RadioRecent(unittest.TestCase):
    def test_only_personal_requests_are_recorded(self):
        self.assertIn('按编号试听:随机试听:我的收藏（试听）:主城队列:退出收听并恢复地图音乐:离开:最近试听', HEAD)
        self.assertRegex(HEAD, r'case 6:\s*close;\s*$')
        self.assertNotIn('cz_bgm_recent', HEAD + AFTER)  # includes join, timer, commands and L_Play
        self.assertEqual(SCRIPT.count('callsub L_Play, .@n;'), 1)
        self.assertEqual(' '.join(RECORD.split()),
                         '@cz_bgm_radio = 0; callsub L_Play, .@n; '
                         '.@move = inarray(@cz_bgm_recent, .@n); if (.@move < 0) '
                         '.@move = min(.@recent_limit - 1, getarraysize(@cz_bgm_recent)); '
                         'copyarray @cz_bgm_recent[1], @cz_bgm_recent[0], .@move; @cz_bgm_recent[0] = .@n;')
        self.assertIn('已为你请求试听', AFTER)
        self.assertIn('继续自己听:" + (.@pos < 0 ? "加入收藏" : "移出收藏") + ":加入主城队列:恢复地图音乐', AFTER)
        self.assertIn('if (select("取消:免费点歌并收听本轮") != 2)', AFTER)

    def test_bounded_distinct_most_recent_first(self):
        self.assertEqual(LIMIT, 6)
        mine, other = [], []
        request(other, 8)
        requests = []
        for song in (0, 1, 150, 150, 9, 1, 7, 2, 4, 10, 7, 150, 151, -1):
            request(mine, song)
            if 1 <= song <= 150:
                requests.append(song)
            self.assertEqual(mine, list(dict.fromkeys(reversed(requests)))[:LIMIT])
        self.assertEqual(other, [8])

    def test_current_favorites_and_snapshot_before_replay_or_clear(self):
        steps = ['while (1)', 'min(.@recent_limit, getarraysize(@cz_bgm_recent))', 'if (!.@size)',
                 '本次登录还没有试听记录', 'close;', '试听请求', '以客户端为准', '.@menu$ = "";',
                 '.@shown[.@i] = @cz_bgm_recent[.@i];',
                 'inarray(cz_bgm_fav, .@shown[.@i]) >= 0 ? "（已收藏）" : "（未收藏）"',
                 '.@pick = select(.@menu$ + "刷新列表:清空最近试听:取消") - 1;',
                 'if (.@pick == .@size) continue;', 'if (.@pick < 0 || .@pick > .@size + 1) close;',
                 '.@clear = (.@pick == .@size + 1);', 'if (.@clear)', 'if (select("取消:确认清空") != 2) close;',
                 'if (@cz_bgm_recent[.@i] != .@shown[.@i]) break;',
                 'if (.@i != .@size || getarraysize(@cz_bgm_recent) != .@size)', 'close;',
                 'if (.@clear)', 'deletearray @cz_bgm_recent[0];', 'close;', '.@n = .@shown[.@pick];', 'break;']
        start = 0
        for step in steps:
            start = RECENT.index(step, start) + len(step)
        self.assertEqual(RECENT.count('cz_bgm_fav'), 1)
        self.assertEqual(RECENT.count('deletearray'), 1)
        self.assertNotRegex(RECENT, r'callsub|playBGM|goto|@cz_bgm_radio|#cz_bgm_after|\.(queue|owner|queued_at|now|session|turn)\b')

    def test_cancel_refresh_stale_clear_and_replay(self):
        history = [150, 1, 2]
        shown = history.copy()
        for pick in (-1, 3, 4, 5, 254):
            self.assertIsNone(choose(history, shown, pick))
            self.assertEqual(history, shown)
        for stale in ([], [150, 1], [150, 2, 1]):
            for pick in (0, len(stale) + 1):
                self.assertIsNone(choose(history, stale, pick, confirm=True))
                self.assertEqual(history, shown)
        self.assertEqual(choose(history, shown, 1), 1)
        self.assertEqual(history, [1, 150, 2])
        self.assertIsNone(choose(history, history.copy(), 4, confirm=True))
        self.assertEqual(history, [])


if __name__ == '__main__':
    unittest.main()
