#!/usr/bin/env python3
"""Offline board calendar contracts and synthetic picks; no script VM or accounts."""
from calendar import monthrange
import re
import unittest

if __package__:
    from . import test_season_journal as journal
else:
    import test_season_journal as journal


ENTRY, REST = journal.MENU.split('L_Calendar:')
CALENDAR = REST.split('L_Refresh:')[0]
PICK, RESULT = CALENDAR.split('.@md = .@month * 100 + .@dom;')
DATES = journal.values(journal.INIT, '.date$')


def lookup(md, stamps):
    rows, missing = [], []
    for i, label in enumerate(DATES):
        start, stop = map(int, label.replace('.', '').split('-'))
        if (start <= md <= stop if start <= stop else md >= start or md <= stop):
            rows.append(journal.NAMES[i])
            if not stamps.get(i, 0):
                missing.append(journal.NAMES[i])
    return rows, missing


class FestivalCalendar(unittest.TestCase):
    def test_existing_filters_and_exit_then_optional_calendar(self):
        self.assertIn('select("只看仍缺:只看当季:查看全部:离开"); if (.@view == 4) close;',
                      ' '.join(ENTRY.split()))
        self.assertTrue(' '.join(ENTRY.split()).endswith(
            'callsub S_Season, .@view; if (select("离开:节庆日历（免费）") != 2) close;'))
        self.assertIn('固定节期仅供参考，实际开放以服务器当日为准', PICK)
        self.assertIn('if (!.@count) mes "这天没有固定节庆。";', RESULT)
        self.assertNotIn('close;', RESULT.split('if (select(')[0])
        self.assertTrue(' '.join(RESULT.split()).endswith(
            'if (select("换日期:离开") == 1) goto L_Calendar; close;'))

    def test_month_length_leap_day_and_cancel(self):
        months = re.search(r'\.@month = select\("([^"]+)"\) - 1;', PICK)[1]
        self.assertEqual(months.split(':'), ['取消'] + [f'{m}月' for m in range(1, 13)])
        for token in ('.@year = gettime(DT_YEAR);', 'if (.@month < 1 || .@month > 12) close;',
                      '.@days = 31;', 'if (.@month == 2)',
                      '.@days = 28 + (.@year % 400 == 0 || (.@year % 4 == 0 && .@year % 100 != 0));',
                      '.@days = 30;', '.@menu$ = "取消:换月份";',
                      'for (.@i = 1; .@i <= .@days; .@i++) .@menu$ += ":" + .@i + "日";',
                      '.@dom = select(.@menu$) - 2;', 'if (.@dom == 0) goto L_Calendar;',
                      'if (.@dom < 1 || .@dom > .@days) close;',
                      'if (.@year != gettime(DT_YEAR)) goto L_Refresh;'):
            self.assertIn(token, PICK)
        short = [int(m) for m in re.findall(r'\.@month == (\d+)', PICK.split('else if')[1])]
        for year in (2000, 2026, 2028, 2100):
            leap = year % 400 == 0 or year % 4 == 0 and year % 100 != 0
            for m in range(1, 13):
                days = 28 + leap if m == 2 else 30 if m in short else 31
                self.assertEqual(days, monthrange(year, m)[1])
                menu = '取消:换月份' + ''.join(f':{d}日' for d in range(1, days + 1))
                for enc in ('gbk', 'utf-8'):
                    self.assertLess(len(menu.encode(enc)), 255)

    def test_every_date_against_mapped_holiday_switches(self):
        for token in ('getarraysize(.festival$)', 'explode .@range$, replacestr(.date$[.@i], ".", ""), "-";',
                      '.@from = atoi(.@range$[0]);', '.@to = atoi(.@range$[1]);',
                      'if (.@from <= .@to) .@match = (.@md >= .@from && .@md <= .@to); '
                      'else .@match = (.@md >= .@from || .@md <= .@to);',
                      'if (!.@match) continue; .@count++;'):
            self.assertIn(token, ' '.join(RESULT.split()))
        self.assertEqual(len(DATES), len(journal.NAMES))
        for month in range(1, 13):
            for day in range(1, monthrange(2028, month)[1] + 1):
                md = month * 100 + day
                enabled = journal.flags(md)
                expected = [journal.NAMES[i] for i, switch in enumerate(journal.INDEX) if switch in enabled]
                self.assertEqual(lookup(md, {}), (expected, expected), md)
        for md in (1210, 1231, 101, 105):
            self.assertEqual(lookup(md, {})[0], ['圣诞节'])
        for md in (1209, 106, 229):
            self.assertEqual(lookup(md, {}), ([], []))

    def test_overlap_and_personal_missing_reset_per_pick(self):
        for token in ('.@count = 0;', '.@missing = 0;', '.@stamp = cz_season_stamp[.@i];',
                      'if (!.@stamp) .@missing++;', 'mes .festival$[.@i] + "  " + .date$[.@i]',
                      '.@stamp ? "  已收集" : "  仍缺印记"', '.@count > 1 ? "节期重叠',
                      '" 场，本角色仍缺 " + .@missing'):
            self.assertIn(token, RESULT)
        for first, last, i, names in [(207, 220, 0, ['新春', '情人节']), (601, 607, 4, ['儿童周', '端午'])]:
            for md in (first, last):
                self.assertEqual(lookup(md, {i: 20250101}), (names, names[1:]))
                self.assertEqual(lookup(md, {i + 1: 20250101}), (names, names[:1]))
                self.assertEqual(lookup(md, {i: 20250101, i + 1: 20250101}), (names, []))

    def test_local_only_no_live_flag_or_reward_path(self):
        self.assertEqual(journal.SOURCE.encode('gbk').decode('gbk'), journal.SOURCE)
        self.assertNotRegex(CALENDAR, r'cz_holiday|#|\b(?:getd|callsub|callfunc|input|attachrid|set\w*|'
                            r'getexp\w*|getitem\w*|delitem\w*|percentheal|Zeny|doevent|atcommand)\b')
        self.assertEqual(set(re.findall(r'\bcz_\w+', CALENDAR)), {'cz_season_stamp'})
        self.assertEqual(set(re.findall(r'goto (\w+);', CALENDAR)), {'L_Calendar', 'L_Refresh'})
        writes = re.findall(r'([.@#$]*\w+\$?)(?:\[[^\]]+\])?\s*(?:[-+*/|&]?=(?!=)|\+\+|--)', CALENDAR)
        self.assertTrue(writes and all(name.startswith('.@') for name in writes), writes)


if __name__ == '__main__':
    unittest.main()
