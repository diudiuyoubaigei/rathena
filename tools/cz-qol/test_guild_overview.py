#!/usr/bin/env python3
"""Offline contracts for the shared two-flag first page, not a script VM."""
import re
import unittest

if __package__:
    from .test_guild_rally import ACTIONS, ENTRIES, LABELS, SHARED, SOURCE, snapshot
else:
    from test_guild_rally import ACTIONS, ENTRIES, LABELS, SHARED, SOURCE, snapshot


START, MENU = ACTIONS.split('next;')
PANEL = START[START.index('mes '):]


class GuildOverview(unittest.TestCase):
    def test_first_page_is_local_and_read_only(self):
        for spot, place in enumerate(('176,185', '156,35', '278,203')):
            self.assertRegex(ENTRIES, fr'prontera,{place},4\tscript\t[^\n]+\n\s*callfunc "F_CzRally", {spot};')
        self.assertTrue(PANEL.startswith('mes "[公会集合处] 双旗进度";'))
        self.assertTrue(MENU.lstrip().startswith('.@action = select("查看路线:在此报到:城内双门直达:会长发布或撤回:离开:标出集合旗");'))
        self.assertEqual(SOURCE.encode('gbk').decode('gbk'), SOURCE)
        # Only display the validated summary, fixed labels and this account's status.
        code = re.sub(r'"[^"]*"', '', PANEL)
        self.assertFalse(set(re.findall(r'[.@#\w$]+', code)) - {
            'if', 'else', 'mes', '.@rally$', '.@mine$', '.@gates$', '.@label$', '.@at',
            '.@dest', '.@signed', '#cz_rally_day', '.@date', '1', '2'})
        self.assertNotRegex(code, r'(?<![!=<>])=(?!=)|\+\+|--')

    def test_one_order_and_one_shared_counter(self):
        self.assertIn('.@label$[.@dest]', SHARED)
        self.assertIn('min(.@end - .@now, 86400 - .@seconds)', SHARED)
        self.assertIn('两门共用进度，每天满 2 个不同账号即解锁', PANEL)
        self.assertEqual(re.findall(r'mes \.@(\w+)\$;', PANEL), ['rally', 'mine', 'gates'])
        inactive = re.findall(r'if \(\.@dest != (\d)\) mes \.@label\$\[(\d)\] \+ "：未指定。";', PANEL)
        self.assertEqual(inactive, [('1', '1'), ('2', '2')])
        for flag in (0, 1, 2):
            rally, mine, count, missing = snapshot(flag=flag, count=1, account_day=20261231, second=86399)
            labels = [LABELS[int(i) - 1] for gate, i in inactive if int(gate) != flag]
            if rally:
                labels.append(rally[0])
                self.assertEqual(rally[1], 1)
            self.assertCountEqual(labels, LABELS)
            self.assertEqual((mine, count, missing), (True, 1, 1))

    def test_only_suggest_check_in_with_a_live_order(self):
        self.assertRegex(PANEL, r'if \(\.@dest && #cz_rally_day < \.@date\)\s*'
                         r'mes \.@at == \.@dest \? "[^"]*「在此报到」[^"]*" : "[^"]*指定旗旁[^"]*「在此报到」[^"]*";\s*'
                         r'else if \(\.@dest && \.@signed < 2\)\s*mes "[^"]*其他今天未报到的会员[^"]*";\s*$')


if __name__ == '__main__':
    unittest.main()
