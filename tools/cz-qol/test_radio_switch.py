#!/usr/bin/env python3
"""Offline jukebox menu contracts and synthetic requests, not a running VM or client."""
import re
import unittest

from test_radio_recent import ROOT, SCRIPT, SOURCE, request


ENTRY, REST = ' '.join(SCRIPT.split()).split('L_Preview:')
PREVIEW, REST = REST.split('switch (.@action) {')
ORIGINAL, REST = REST.split('L_Favorites:')
PICKER = REST.split('L_Stale:')[0]


def favorite(shown, choice, current):
    if len(shown) > 10 or len(current) != len(shown):
        return None
    rows = [(i, n) for i, n in enumerate(shown) if 1 <= n <= 150 and shown.index(n) == i]
    if not 1 <= choice <= len(rows):
        return None
    slot, song = rows[choice - 1]
    return song if current[slot] == song else None


class RadioSwitch(unittest.TestCase):
    def test_original_four_then_manual_targets(self):
        self.assertIn('case 3: goto L_Favorites; case 4:', ENTRY)
        self.assertTrue(PREVIEW.startswith(' if (.@n < 1 || .@n > 150) close; @cz_bgm_radio = 0; callsub L_Play, .@n;'))
        self.assertEqual(SCRIPT.count('callsub L_Play, .@n;'), 1)
        self.assertIn('.@pos = inarray(cz_bgm_fav, .@n); .@prev = .@n == 1 ? 150 : .@n - 1; '
                      '.@next = .@n == 150 ? 1 : .@n + 1;', PREVIEW)
        self.assertIn('已为你请求试听第 " + .@n + " 号，能否听到以客户端为准。', PREVIEW)
        self.assertEqual(PREVIEW.split('next; .@action = select(')[1].strip(),
                         '"继续自己听:" + (.@pos < 0 ? "加入收藏" : "移出收藏") + ":加入主城队列:恢复地图音乐:'
                         '上一首（第 " + .@prev + " 号）:下一首（第 " + .@next + " 号）:从收藏换曲"); '
                         'if (.@action == 5 || .@action == 6) { .@n = .@action == 5 ? .@prev : .@next; '
                         'goto L_Preview; } if (.@action == 7) goto L_Favorites;')
        self.assertEqual(re.findall(r'case (\d+):', ORIGINAL), ['1', '2', '3', '4'])
        self.assertIn('case 1: close; case 2: if (.@pos >= 0) { deletearray cz_bgm_fav[.@pos], 1;', ORIGINAL)
        self.assertIn('cz_bgm_fav[getarraysize(cz_bgm_fav)] = .@n;', ORIGINAL)
        self.assertIn('case 4: goto L_Restore;', ORIGINAL)
        queue = ORIGINAL.split('case 3:')[1]
        confirm, commit = queue.split('if (select("取消:免费点歌并收听本轮") != 2) close;')
        self.assertIn('将第 " + .@n + " 号点给自愿收听的冒险者？', confirm)
        self.assertIn('.queue[.@size] = .@n;', commit)
        self.assertNotRegex(PREVIEW + PICKER + confirm, r'\.queue|\.owner|#cz_bgm_after|timer|sleep|freeloop|playBGM|prompt')

    def test_fresh_bounded_read_only_picker(self):
        steps = ['.@size = getarraysize(cz_bgm_fav);', 'if (.@size > 10)', 'close;', '.@menu$ = ""; .@rows = 0;',
                 'for (.@i = 0; .@i < .@size; .@i++)', '.@fav = cz_bgm_fav[.@i];',
                 'if (.@fav < 1 || .@fav > 150 || inarray(cz_bgm_fav, .@fav) != .@i) continue;',
                 '.@slot[.@rows] = .@i; .@shown[.@rows] = .@fav;', '.@menu$ += "第 " + .@fav + " 号:"; .@rows++;',
                 'if (!.@rows)', 'close;', '.@pick = select(.@menu$ + "取消并退出") - 1;',
                 'if (.@pick < 0 || .@pick >= .@rows) close;',
                 'getarraysize(cz_bgm_fav) != .@size || cz_bgm_fav[.@slot[.@pick]] != .@shown[.@pick]',
                 'close;', '.@n = .@shown[.@pick]; goto L_Preview;']
        offset = 0
        for step in steps:
            offset = PICKER.index(step, offset) + len(step)
        self.assertEqual(PICKER.count('goto '), 1)
        self.assertNotRegex(PICKER, r'callsub|deletearray|cz_bgm_fav\[[^;]*?\]\s*=(?!=)|@cz_bgm_')

    def test_bad_stale_and_cancelled_favorites(self):
        shown = [0, 1, 151, -3, 150, 1, 47]
        self.assertEqual([favorite(shown, x, shown) for x in (1, 2, 3)], [1, 150, 47])
        for x in (0, 4, 5, 255):
            self.assertIsNone(favorite(shown, x, shown))
        for bad in ([], [-1, 0, 999], list(range(1, 12))):
            self.assertIsNone(favorite(bad, 1, bad))
        for stale in (shown[:-1], shown + [3], [0, 1, 151, -3, 9, 1, 47]):
            self.assertIsNone(favorite(shown, 2, stale))

    def test_wrap_repeat_and_recent_six(self):
        history, song = [], 1
        request(history, song)
        for step in (-1, 1):
            for i in range(1, 151):
                prev, following = (150 if song == 1 else song - 1), (1 if song == 150 else song + 1)
                song = prev if step < 0 else following
                self.assertEqual(song, (step * i) % 150 + 1)
                request(history, song)
        self.assertEqual(history, [1, 150, 149, 148, 147, 146])
        for favs, pick in [([9, 149], 2), ([8], 1), ([8], 1), ([8], 2), ([7], 255)]:
            target = favorite(favs, pick, favs)
            if target is not None:
                request(history, target)
        self.assertEqual(history, [8, 149, 1, 150, 148, 147])

    def test_vm_cancel_pauses_and_menu_limits(self):
        engine = (ROOT / 'src/map/script.cpp').read_text(encoding='utf-8')
        select = engine.split('BUILDIN_FUNC(select)')[1].split('\n}', 1)[0]
        self.assertIn('st->state = RERUNLINE;', select)
        cancel = select.split('sd->npc_menu == 0xff')[1].split('} else')[0]
        self.assertIn('st->state = END;', cancel)  # select never returns 255, unlike prompt
        self.assertNotIn('script_pushint', cancel)
        self.assertIn('st->state = STOP;', engine.split('BUILDIN_FUNC(next)')[1].split('\n}', 1)[0])
        self.assertEqual(SOURCE.encode('gbk').decode('gbk'), SOURCE)
        limit = int(re.search(r'StringBuf_Length\(&buf\) >= (\d+)', select)[1])
        for menu in ('第 150 号:' * 10 + '取消并退出',
                     '继续自己听:移出收藏:加入主城队列:恢复地图音乐:上一首（第 148 号）:下一首（第 150 号）:从收藏换曲'):
            self.assertLess(len(menu.split(':')), 0xff)
            for encoding in ('gbk', 'utf-8'):
                self.assertLess(len(menu.encode(encoding)), limit)


if __name__ == '__main__':
    unittest.main()
