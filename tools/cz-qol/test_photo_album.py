#!/usr/bin/env python3
"""Offline script contracts and all 64 photo collections, not an NPC VM."""
import re
import unittest
from itertools import product
from pathlib import Path


ROOT = Path(__file__).resolve().parents[2]
SOURCE = (ROOT / 'npc/custom/cz/cz_neighbours.txt').read_text(encoding='utf-8')
PHOTO = SOURCE.split('F_CzNbPhoto\t{', 1)[1].split('S_PhotoCheck:', 1)[0]
STORY, ALBUM = (' '.join(part.split()) for part in PHOTO.split('L_PhotoAlbum:'))
GUARD = 'callsub S_PhotoCheck, .@aid, .@cid, 0, 0, 0;'


def labels(field):
    return re.findall(r'"([^"]+)"', STORY.split(f'setarray .@{field}$[1],', 1)[1].split(';', 1)[0])


class PhotoAlbum(unittest.TestCase):
    def test_only_append_at_idle_ahe(self):
        idle = STORY.split('if (.@who == 0) {', 1)[1].split('if (!.@guest && !.@step) {', 1)[1]
        idle = idle.split('.@ready =', 1)[0]
        self.assertIn('.@menu$ = "稍后再来"; for (.@i = 1; .@i <= 3; .@i++) '
                      '.@menu$ += ":" + .@name$[.@i] + ((cz_nb_photo_end[.@i] & 3) ? "（可重温）" : ""); '
                      '.@pick = select(.@menu$ + ":合照册") - 1; if (.@pick == 4) goto L_PhotoAlbum; '
                      'if (.@pick < 1 || .@pick > 3) close;', idle)
        self.assertEqual(SOURCE.count('goto L_PhotoAlbum;'), 1)
        self.assertIn('"取消:邀约" + .@name$[.@pick] + (.@known ? ":重温已收录的结局" : "")', idle)

    def test_read_only_single_replay_with_fresh_bit(self):
        self.assertTrue(ALBUM.startswith(GUARD))
        listing, replay = ALBUM.split('.@page = select(.@album$) - 1;')
        self.assertIn('.@album$ = "合上册子"; for (.@i = 1; .@i <= 3; .@i++) { .@count = 0; '
                      'for (.@bit = 1; .@bit <= 2; .@bit++) { if (!(cz_nb_photo_end[.@i] & .@bit)) continue; '
                      '.@at = (.@i - 1) * 2 + .@bit; .@count++; .@total++; .@entry[.@total] = .@at; '
                      '.@album$ += ":" + .@name$[.@i] + "：" + .@pose$[.@at]; } '
                      'mes .@name$[.@i] + "：" + .@count + "/2 种"; } mes "共收录 " + .@total + "/6 种动作。";', listing)
        self.assertRegex(listing, r'if \(!\.@total\) \{ [^}]*close; \}')
        self.assertNotRegex(listing, r'\.@(?:invite|scene|last)\$')
        self.assertTrue(replay.strip().startswith('if (.@page < 1 || .@page > .@total) close; ' + GUARD +
                        ' .@at = .@entry[.@page]; .@pick = (.@at - 1) / 2 + 1; .@bit = (.@at - 1) % 2 + 1; '
                        'if (!(cz_nb_photo_end[.@pick] & .@bit)) close;'))
        self.assertTrue(replay.endswith('mes .@invite$[.@pick]; mes .@pose$[.@at] + "：" + .@scene$[.@at]; '
                                        'mes "阿禾：" + .@last$[.@at]; close;'))
        self.assertEqual(replay.count('.@last$'), 1)
        body = re.sub(r'"[^"]*"|\.@\w+\$?|cz_nb_photo_end\[\.@\w+\]', '', ALBUM)
        self.assertFalse(set(re.findall(r'\w+', body)) - set('callsub S_PhotoCheck clear mes for if continue '
                                                            'close select 0 1 2 3'.split()))

    def test_sparse_slots_and_menu_budget(self):
        self.assertEqual(SOURCE.encode('gbk').decode('gbk'), SOURCE)
        names, poses = labels('name'), labels('pose')
        self.assertEqual((len(names), len(poses)), (3, 6))
        for masks in product(range(4), repeat=3):
            slots = [2 * i + bit for i, mask in enumerate(masks) for bit in (1, 2) if mask & bit]
            self.assertEqual(len(slots), sum(mask.bit_count() for mask in masks))
            menu = '合上册子'
            for slot in slots:
                i, pose = divmod(slot - 1, 2)
                self.assertTrue(masks[i] & (pose + 1))
                menu += f':{names[i]}：{poses[slot - 1]}'
            self.assertEqual(len(menu.split(':')), len(slots) + 1)
            entry = '稍后再来' + ''.join(':' + n + ('（可重温）' if m else '') for n, m in zip(names, masks)) + ':合照册'
            for encoding in ('gbk', 'utf-8'):
                self.assertLess(len(menu.encode(encoding)), 255)
                self.assertLess(len(entry.encode(encoding)), 255)


if __name__ == '__main__':
    unittest.main()
