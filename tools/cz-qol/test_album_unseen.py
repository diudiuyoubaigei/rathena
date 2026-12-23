#!/usr/bin/env python3
"""Offline album filter contracts and synthetic pages; not a script VM."""
import re
import unittest

if __package__:
    from .test_album_desk import DESK, LIST, NPC, ROOT, SIZE, Stack, inspect
else:
    from test_album_desk import DESK, LIST, NPC, ROOT, SIZE, Stack, inspect


SCAN, PAGE = ' '.join(LIST.split()).split('if (!.@c) {', 1)
PAGE, ACTIONS = PAGE.split('L_ListActions:')


def page(bag, known, unseen, start):
    ids = list(dict.fromkeys(s.item for s in bag if s.card and not (unseen and s.item in known)))
    start = min(start, max(0, (len(ids) - 1) // SIZE * SIZE))
    return start, [(item, inspect(bag, item, item in known)) for item in ids[start:start + SIZE]]


class AlbumUnseen(unittest.TestCase):
    def test_filter_after_dedup_before_paging(self):
        self.assertIn('L_Desk: .@unseen = 0;', ' '.join(DESK.split()))
        self.assertLess(SCAN.index('callsub L_Bag;'), SCAN.index('.@scan++;'))
        self.assertTrue(SCAN.endswith('.@scan++; .@c = 0; .@i = 0; while (.@i < @inventorylist_count) { '
            '.@id = @inventorylist_id[.@i]; .@i++; if (getiteminfo(.@id, ITEMINFO_TYPE) != IT_CARD || '
            '.@seen[.@id] == .@scan) continue; .@seen[.@id] = .@scan; .@cards[.@c] = .@id; '
            '.@c += !(.@unseen && getd("cz_album_" + .@id)); } '))
        self.assertEqual(LIST.count('callsub(L_Protect,'), 1)
        self.assertLess(PAGE.index('for (.@i = 0; .@i < .@rows; .@i++)'), PAGE.index('callsub(L_Protect,'))
        self.assertIn('未收录不等于可交', PAGE)
        # Same full-bag bound as the desk, but filtered += costs 16 ops instead of 9 for ++.
        engine = (ROOT / 'src/map/script.cpp').read_text(encoding='utf-8')
        cmd = int(re.search(r'([0-9]+), [0-9]+, //warn_func_mismatch_paramnum/check_cmdcount/check_gotocount', engine)[1])
        self.assertLess(600 * (9 + 10 + 9 + 20 + 10 + 10 + 16 + 5) + SIZE * 1024 + 4096, cmd)

    def test_empty_and_populated_actions(self):
        self.assertIn('背包里没有未收录的卡片', PAGE)
        self.assertIn('.@menu$ = "离开:返回主菜单"; .@opts = 1; goto L_ListActions; } .@pages =', PAGE)
        self.assertTrue(PAGE.endswith('.@menu$ += ":跳到指定页"; } '))
        self.assertTrue(ACTIONS.startswith(' .@refresh = .@opts; .@opts++; .@menu$ += ":按当前条件重查"; '
            '.@toggle = .@opts; .@opts++; .@menu$ += (.@unseen ? ":显示全部" : ":只看未收录"); '
            '.@pick = select(.@menu$) - 2; clear; if (!.@c && .@pick == -1) close; '
            'if (.@pick == -1) goto L_Desk; if (.@pick < 0 || .@pick >= .@opts) close; '
            'if (.@pick == .@refresh) goto L_List; if (.@pick == .@toggle) { '
            '.@unseen = !.@unseen; .@start = 0; goto L_List; } if (!.@c) goto L_Desk; if (.@pick == .@prev)'))
        self.assertEqual(NPC.count('.@unseen = '), 2)
        full = '取消，返回主菜单' + ''.join(f':{i + 1}. 已收录 #4294967295' for i in range(SIZE))
        for menu in ('离开:返回主菜单', full + ':上一页:下一页:跳到指定页'):
            for toggle in ('只看未收录', '显示全部'):
                for enc in ('utf-8', 'gbk'):
                    self.assertLess(len(f'{menu}:按当前条件重查:{toggle}'.encode(enc)), 255)

    def test_shrinking_pages_and_protected_unseen(self):
        bag = [Stack(i, 5000 + i) for i in range(600)]
        known = set(range(5000, 5587))
        self.assertEqual(page(bag, known, False, 594)[0], 594)
        self.assertEqual(page(bag, known, True, 594), (12, [(5599, (599, 1, '未交'))]))
        known.add(5599)  # last page disappears on return after submission
        self.assertEqual(page(bag, known, True, 12)[0], 6)
        known.update(range(5587, 5599))
        self.assertEqual(page(bag, known, True, 6), (0, []))
        self.assertEqual(page(bag, known, False, 0)[1][0], (5000, (0, 1, '已收录')))
        bag[:2] = [Stack(0, qty=3), Stack(1, 501, card=False)]
        bag[-2:] = [Stack(598, 4700, flag='enchant'), Stack(599)]
        self.assertEqual(page(bag, known, True, 0), (0, [(4001, (0, 4, '保护')), (4700, (598, 1, '保护'))]))
        self.assertEqual(page([], known, False, 594), (0, []))


if __name__ == '__main__':
    unittest.main()
