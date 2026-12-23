#!/usr/bin/env python3
"""Offline reroll pool checks; no script VM or live character."""
import re
import unittest

from test_reroll_preview import NORMAL, NPC, SETUP, SOURCE, pool


MODE = SETUP.split('L_Mode:')[1]
POOL = NPC.split('L_Pool:')[1].split('L_Price:')[0]
CHECK = 'if (callsub(L_Gear, .@slot, .@bit, .@item, .@uid$, .@type) != .@gear$) goto L_Changed;'


class RerollPool(unittest.TestCase):
    def test_append_and_checked_return(self):
        self.assertEqual(SOURCE.encode('gbk').decode('gbk'), SOURCE)
        self.assertIn('if (.@gear$ == "") goto L_Changed;', SETUP.split('L_Mode:')[0])
        self.assertIn('mes .@line$[.@i];', MODE)
        self.assertRegex(MODE, r'if \(\.@bad\) \{[^}]*close;\s*\}')
        self.assertRegex(MODE, r'if \(\.@last > 3\) \{[^}]*\.@normal\$ = "";\s*\}')
        self.assertTrue(' '.join(MODE.split()).endswith(
            '.@mode = select(.@normal$ + ":保留属性试算（免费）:离开:可出属性（免费）"); '
            'if (.@mode == 2) goto L_Preview; if (.@mode == 4) goto L_Pool;'))
        code = ' '.join(POOL.split())
        self.assertIn('L_PoolPage: clear; ' + CHECK, code)
        self.assertIn('if (.@turn == 1) { clear; ' + CHECK + ' goto L_Mode; }', code)
        self.assertEqual(set(re.findall(r'goto (\w+);', POOL)), {'L_Mode', 'L_PoolPage', 'L_Changed'})
        quote, draw = NORMAL.split('if (select("取消（不扣费）:确认普通洗练") != 2) close;')
        self.assertLess(quote.index(CHECK), quote.index('if (!callsub(L_Price, .@fee, .@stone)) close;'))
        self.assertLess(draw.index(CHECK), draw.index('rand(100)'))

    def test_read_only_rows_and_navigation(self):
        self.assertNotRegex(POOL, r'(?<!\.)@|\b(?:rand|F_CzPick|Zeny|delitem|getitem|setrandomoption|copyarray|setarray)\b')
        self.assertNotRegex(POOL, r'mes [^;]*(?:uid|gear)\$')
        self.assertEqual(re.findall(r'callfunc\("(\w+)"', POOL), ['F_CzOptName'])
        self.assertIn('按相对权重不放回抽取，权重不是单项概率', POOL)
        self.assertIn('.@base = .@i * 4;', POOL)
        self.assertIn('callfunc("F_CzOptName", .@opt[.@base])', POOL)
        self.assertIn('" 值 " + .@opt[.@base + 1] + "～" + .@opt[.@base + 2] + " 权重 " + .@opt[.@base + 3]', POOL)
        self.assertIn('.@pages = (.@n + .@size - 1) / .@size;', POOL)
        self.assertIn('.@page = 1;', POOL)
        self.assertIn('.@start = (.@page - 1) * .@size;', POOL)
        self.assertIn('for (.@i = .@start; .@i < min(.@start + .@size, .@n); .@i++)', POOL)
        self.assertIn('if (.@turn == 2 && .@page > 1) .@page--;', POOL)
        self.assertIn('else if (.@turn == 3 && .@page < .@pages) .@page++; else close; goto L_PoolPage;',
                      ' '.join(POOL.split()))
        size = int(re.search(r'\.@size = (\d+);', POOL)[1])
        sections = SETUP.split('if (.@weapon) {')[1].split('} else {')
        for section, count in zip(sections, (15, 21), strict=True):
            rows = pool(section)
            self.assertEqual(len(rows), count)
            pages = (count + size - 1) // size
            self.assertGreater(pages, 1)
            indices = [i for page in range(1, pages + 1)
                       for i in range((page - 1) * size, min(page * size, count))]
            self.assertEqual([rows[i] for i in indices], rows)


if __name__ == '__main__':
    unittest.main()
