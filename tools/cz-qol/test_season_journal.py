#!/usr/bin/env python3
"""Offline board source contracts and synthetic calendar, character and account snapshots."""
from datetime import date
from pathlib import Path
import re
import unittest


NPC = Path(__file__).resolve().parents[2] / 'npc'
CZ = NPC / 'custom/cz'
SOURCE = (CZ / 'cz_board.txt').read_text(encoding='utf-8')
BOARD = re.sub(r'//.*', '', SOURCE)
HOLIDAY = (CZ / 'cz_adventure.txt').read_text(encoding='utf-8').split('\tscript\tcz_holiday\t')[1]
WEEK_START = BOARD.split('F_CzWeekStart\t{')[1].split('\n}')[0]
WEEK, REST = BOARD.split('L_Week:')[1].split('L_Season:')
PREVIEW, CLAIM = WEEK.split('if (select("盖章:稍后") != 1) close;')
MENU, REST = REST.split('OnInit:')
INIT, REST = REST.split('OnCheck:')
ORDERS, REST = REST.split('OnSeason:')
COMMAND, REST = REST.split('S_Plan:')
PLAN, REST = REST.split('S_Week:')
WEEK_QUERY, JOURNAL = REST.split('S_Season:')
ENTRY, REST = BOARD.split('冒险委托板::cz_board')[1].split('mes "[每日三选一]";', 1)
DAILY, TRAIL = REST.split('L_Week:')[0].split('L_Trail:')


def values(source, key):
    items = source.split('setarray ' + key + '[0],')[1].split(';')[0]
    return [item.strip().strip('"') for item in items.split(',')]


NAMES = values(INIT, '.festival$')
INDEX = list(map(int, values(INIT, '.index')))
START = list(map(int, values(HOLIDAY, '.@from')))
STOP = list(map(int, values(HOLIDAY, '.@to')))


def flags(md):
    """Server holiday flags, not a second calendar in the board script."""
    return {i for i, (a, b) in enumerate(zip(START, STOP))
            if (a <= md <= b if a <= b else md >= a or md <= b)}


def message(script, target, conditions):
    """Apply ordered NPC branches to known synthetic conditions; never eval script text."""
    for guard, text in re.findall(r'(?:if \((.*?)\) )?' + re.escape(target) + r' "(.*?)"', script):
        if not guard or conditions[guard]:
            return text
    raise AssertionError('No matching message')


def week_status(day, saved, mask, seal=0, hp=1):
    monday = day.toordinal() - 1 - day.weekday()  # DT_DAYOFYEAR is zero-based
    if saved != monday:
        mask = 0
    return message(WEEK_QUERY, '.@text$ +=', {
        'cz_board_seal >= .@week': seal >= monday, '!.@mask': not mask,
        '!(.@mask & 2)': not mask & 2, '!(.@mask & 5)': not mask & 5, 'Hp <= 0': hp <= 0,
    })


def snapshot(day, paid, stamps, enabled, view=0):
    active, missing, earn, rows = [], [], [], []
    for i, name in enumerate(NAMES):
        on, stamp = INDEX[i] in enabled, stamps.get(i, 0)
        if on:
            active.append(name)
        if not stamp:
            missing.append(name)
            if on:
                earn.append(name)
        if view and not (view == 1 and stamp or view == 2 and not on):
            rows.append((name, stamp))
    today = message(JOURNAL, '.@today$ =', {
        '#cz_board_paid >= gettime(DT_YYYYMMDD)': paid >= day,
        '.@active$ == ""': not active, '.@earn$ == ""': not earn,
    })
    return active, missing, rows, today + '、'.join(earn if today.endswith('可得：') else [])


class SeasonJournal(unittest.TestCase):
    def test_entry_self_only_and_four_private_lines(self):
        self.assertEqual(SOURCE.encode('gbk').decode('gbk'), SOURCE)
        self.assertIn('\nnpc: npc/custom/cz/cz_board.txt\n', (NPC / 'scripts_custom.conf').read_text(encoding='utf-8'))
        self.assertIn('prontera,172,185,4\tscript\t冒险委托板::cz_board', BOARD)
        for token in ('select("每日三选一:短程巡猎:本周足迹:节庆印册:离开:今日行程")',
                      'if (.@op == 3) goto L_Week;', 'if (.@op == 4) goto L_Season;'):
            self.assertIn(token, BOARD)
        self.assertIn('bindatcmd "czorders", strnpcinfo(3) + "::OnCheck", 0, 100;', INIT)
        self.assertEqual(INIT.count('bindatcmd "czseason", strnpcinfo(3) + "::OnSeason", 0, 100;'), 1)
        self.assertRegex(COMMAND, r'^\s*if \(charat\(\.@atcmd_command\$, 0\) != "@"\) end;\s*'
                         r'if \(\.@atcmd_numparameters\) \{\s*dispbottom "[^"]+";\s*end;\s*\}\s*'
                         r'callsub S_Week, callfunc\("F_CzWeekStart"\), 0;\s*callsub S_Season, 0;\s*end;\s*$')
        self.assertIn('if (getarg(1)) mes .@text$;\n\telse dispbottom .@text$;', WEEK_QUERY)
        self.assertEqual(WEEK_QUERY.count('dispbottom '), 1)
        loop, summary = JOURNAL.split('.@summary$ =')
        self.assertNotIn('dispbottom', loop)
        self.assertEqual(summary.count('dispbottom '), 3)
        self.assertRegex(summary, r'if \(!\.@view\) \{(?:\s*dispbottom [^;]+;){3}\s*return;')
        self.assertIn('本角色印记 " + .@owned + "/" + .@total', summary)
        self.assertIn('仍缺：" + (.@missing$ == "" ? "无" : .@missing$)', summary)

    def test_today_plan_routes_through_original_confirmations(self):
        first, plan = ENTRY.split('if (.@op == 6) {')
        self.assertIn('if (.@day != gettime(DT_YYYYMMDD)) goto L_Refresh;', first)
        self.assertIn('jobname(Class) + "  基础 " + BaseLevel', plan)
        self.assertIn('.@paid >= .@day ? "每日记录" : (.@kind ? "每日进度与交付" : "每日接单")', plan)
        preview, check = plan.split('.@op = select(.@daily$ + ":短程巡猎:本周足迹与盖章:节庆印册:离开");')
        self.assertIn('callsub S_Plan, 1;', preview)
        self.assertEqual(plan.count('select('), 1)
        self.assertEqual(' '.join(check.split()),
                         'if (.@day != gettime(DT_YYYYMMDD) || .@week != callfunc("F_CzWeekStart") || Class != .@class || '
                         'cz_trail_job != .@trail || #cz_board_paid != .@paid || .@kind != callfunc("F_CzDayKind", .@day)) '
                         'goto L_Refresh; } if (.@op == 5) close; if (.@op == 4) goto L_Season; '
                         'if (.@op == 3) goto L_Week; if (.@op == 2) goto L_Trail;')
        for token in ('if (#cz_board_paid >= .@day)', 'select("普通狩猎:生活手艺:副本通关:先不接")',
                      'if (select("接下这一单:取消") != 1) close;',
                      'if (.@day != gettime(DT_YYYYMMDD) || #cz_board_paid >= .@day || callfunc("F_CzDayKind", .@day)) goto L_Refresh;',
                      'select("保留任务:放弃并清空本单进度:交付")',
                      'if (.@day != gettime(DT_YYYYMMDD) || #cz_board_paid >= .@day || .@kind != callfunc("F_CzDayKind", .@day)) goto L_Refresh;',
                      'if (cz_day_hits < .@need[.@kind])'):
            self.assertIn(token, DAILY)
        for token in ('select("保留:撤下并清空本单进度:交付")',
                      'if (cz_trail_job != Class + 1 || cz_trail_hits != 12 || Hp <= 0) goto L_Refresh;',
                      'if (select("接下巡猎:取消") != 1) close;',
                      'if (!cz_can_train() || Class != .@class || cz_trail_job) goto L_Refresh;'):
            self.assertIn(token, TRAIL)

    def test_orders_self_only_keeps_status_and_one_hint(self):
        self.assertRegex(ORDERS, r'^\s*if \(charat\(\.@atcmd_command\$, 0\) != "@"\) end;\s*'
                         r'if \(\.@atcmd_numparameters\) \{\s*dispbottom "只查本人，请直接输入 @czorders。";\s*end;\s*\}\s*'
                         r'dispbottom "\[每日\] " \+ callfunc\("F_CzOrderStatus"\);\s*'
                         r'dispbottom "\[巡猎\] " \+ callfunc\("F_CzTrailStatus"\) \+ "  委托板：普隆德拉 172,185";\s*'
                         r'callsub S_Plan, 0;\s*end;\s*$')
        self.assertEqual(PLAN.count('dispbottom '), 1)
        self.assertIn('dispbottom "[建议] " + .@tip$;', PLAN)
        self.assertIn('.@ready = callsub(S_Week, .@week, .@full ? 1 : -1);', PLAN)
        self.assertIn('if (getarg(1) == -1) return .@ready;', WEEK_QUERY)
        self.assertIn('.@earn$ = callsub(S_Season, -1);', PLAN)
        self.assertIn('if (.@view == -1) return .@earn$;', JOURNAL)
        self.assertIn('(.@paid ? "当季仍缺：" : "活动期内本人交付每日可补：") + .@earn$', PLAN)
        self.assertIn('else if (!.@paid) .@tip$ = .@daily$ + (.@earn$ == "" ? "" :', PLAN)

    def test_daily_advice_paid_remaining_and_missing_weekly_entries(self):
        for token in ('.@paid = #cz_board_paid >= .@day;', '.@kind = callfunc("F_CzDayKind", .@day);',
                      '.@left = (.@kind == 1 ? 12 : (.@kind == 2 ? 3 : 1)) - cz_day_hits;',
                      '.@mask = (cz_board_week == .@week) ? cz_board_mask : 0;',
                      'max(1, BaseLevel - 15) + "-" + (BaseLevel + 15)', '@czinstance 查门槛'):
            self.assertIn(token, PLAN)
        self.assertEqual(PLAN.count('还差 " + .@left +'), 3)

        def daily(kind, hits=0, mask=0, paid=False, sealed=False):
            return message(PLAN, '.@daily$ =', {
                '.@paid': paid, '.@kind && .@left <= 0': kind and hits >= (0, 12, 3, 1)[kind],
                '.@kind == 1': kind == 1, '.@kind == 2': kind == 2, '.@kind == 3': kind == 3,
                'cz_board_seal < .@week && !(.@mask & 2)': not sealed and not mask & 2,
                'cz_board_seal < .@week && !(.@mask & 5)': not sealed and not mask & 5,
            })
        for kind, goal, name in ((1, 12, '狩猎'), (2, 3, '生活'), (3, 1, '副本')):
            self.assertEqual(daily(kind, goal - 1), name + '还差 ')
            self.assertEqual(daily(kind, goal), '每日')
            self.assertIn('已交付', daily(kind, goal, paid=True))
        self.assertIn('生活', daily(0, mask=5))
        self.assertIn('狩猎', daily(0, mask=2))
        self.assertIn('自选', daily(0, mask=3))
        self.assertIn('自选', daily(0, sealed=True))

    def test_trail_advice_locked_job_exact_count_and_eligibility(self):
        for token in ('.@train = cz_can_train();', '.@route = cz_exp_routes();',
                      '.@offer = .@train && (((.@route & 1) && NextBaseExp > 0) || ((.@route & 2) && NextJobExp > 0));',
                      '(12 - cz_trail_hits)', '.@train ? "找 " + .@hunt$ : "当前职业或等级不适训'):
            self.assertIn(token, PLAN)

        def trail(job, hits, hp=1, offer=True):
            return message(PLAN, '.@trail$ =', {
                'cz_trail_job && cz_trail_job != Class + 1': job and job != 2,
                'cz_trail_job && cz_trail_hits == 12 && Hp <= 0': job and hits == 12 and hp <= 0,
                'cz_trail_job && cz_trail_hits == 12': job and hits == 12,
                'cz_trail_job && (cz_trail_hits < 0 || cz_trail_hits > 12)': job and not 0 <= hits <= 12,
                'cz_trail_job': job, '.@offer': offer,
            })
        self.assertIn('旧单', trail(1, 12))
        self.assertIn('复活', trail(2, 12, hp=0))
        self.assertIn('确认交付', trail(2, 12))
        self.assertIn('异常', trail(2, 13))
        self.assertIn('还差', trail(2, 9))
        self.assertIn('查看本职定额', trail(0, 0))
        self.assertIn('暂不能接', trail(0, 0, offer=False))

    def test_no_query_writes_or_cross_character_access(self):
        query = WEEK_START + PREVIEW + MENU + COMMAND + WEEK_QUERY + JOURNAL
        code = re.sub(r'"[^"]*"', '', query)
        self.assertEqual(re.findall(r'callfunc\("(\w+)"', query), ['F_CzWeekStart'])
        self.assertEqual(set(re.findall(r'callsub[ (](\w+)', query)), {'S_Week', 'S_Season'})
        self.assertEqual(re.findall(r'[#@]\w*cz_\w+', code), ['#cz_board_paid'])
        self.assertEqual(re.findall(r'getd\(([^)]*)\)', query), ['"$@cz_holiday_" + .index[.@i]'])
        new = ENTRY + ORDERS + PLAN
        self.assertEqual(set(re.findall(r'callfunc\("(\w+)"', new)),
                         {'F_CzWeekStart', 'F_CzDayKind', 'F_CzOrderStatus', 'F_CzTrailStatus'})
        self.assertEqual(set(re.findall(r'callsub[ (](\w+)', new)), {'S_Plan', 'S_Week', 'S_Season'})
        self.assertNotRegex(ORDERS + PLAN, r'\b(?:select|next|menu|prompt|goto|getd)\b')
        self.assertNotIn('getd(', new)
        self.assertEqual(re.findall(r'[#@]\w*cz_\w+', re.sub(r'"[^"]*"', '', new)), ['#cz_board_paid'] * 3)
        query += new
        code = re.sub(r'"[^"]*"', '', query)
        writes = re.findall(r'([.@#$]*\w+\$?)(?:\[[^\]]+\])?\s*(?:[-+*/|&]?=(?!=)|\+\+|--)', code)
        self.assertTrue(writes)
        self.assertTrue(all(name.startswith('.@') for name in writes), writes)
        self.assertNotRegex(code, r'\b(?:set\w*|copyarray|deletearray|attachrid|detachrid|getvariableofnpc|query_sql|'
                            r'atcommand|useatcmd|doevent|donpcevent|announce|mapannounce|areaannounce|getexp2?|'
                            r'getitem\w*|delitem\w*|percentheal|input|bindatcmd|sleep2?)\b|atcmd_parameters')
        self.assertIn('.@stamp = cz_season_stamp[.@i];', JOURNAL)
        self.assertEqual(BOARD.count('cz_season_stamp[.@i] = '), 1)
        self.assertIn('if (getd("$@cz_holiday_" + .index[.@i]) && !cz_season_stamp[.@i]) {\n'
                      '\t\t\tcz_season_stamp[.@i] = .@day;', BOARD)
        self.assertEqual(BOARD.count('#cz_board_paid = .@day;'), 1)

    def test_weekly_requirements_and_explicit_claim(self):
        self.assertIn('.@mask = (cz_board_week == .@week) ? cz_board_mask : 0;', WEEK_QUERY)
        for bit, name in [(1, '狩猎'), (2, '生活'), (4, '副本')]:
            self.assertIn(f'((.@mask & {bit}) ? "{name} " : "")', WEEK_QUERY)
        self.assertIn('.@ready = callsub(S_Week, .@week, 1);\n\tif (!.@ready) close;', PREVIEW)
        self.assertRegex(WEEK_QUERY, r'else \{\s*\.@text\$ \+= "已集齐，可到委托板盖章。";\s*\.@ready = 1;')
        self.assertEqual(WEEK_QUERY.count('.@ready ='), 1)
        self.assertIn('return .@ready;', WEEK_QUERY)
        self.assertIn('cz_board_week != .@week || cz_board_seal >= .@week || Hp <= 0) goto L_Refresh;', CLAIM)
        self.assertIn('cz_board_seal = .@week;\n\tcz_board_weeks++;', CLAIM)
        day = date(2026, 12, 28)
        monday = day.toordinal() - 1
        for mask, hint in enumerate(['还缺生活和', '还缺生活。', '还缺狩猎或副本', '可到委托板盖章',
                                     '还缺生活。', '还缺生活。', '可到委托板盖章', '可到委托板盖章']):
            self.assertIn(hint, week_status(day, monday, mask))
        self.assertIn('复活后', week_status(day, monday, 3, hp=0))
        self.assertIn('已盖章', week_status(day, monday, 7, seal=monday))

    def test_new_year_keeps_week_until_monday(self):
        self.assertIn('.@y = gettime(DT_YEAR) - 1;', WEEK_START)
        self.assertIn('.@y * 365 + .@y / 4 - .@y / 100 + .@y / 400 + gettime(DT_DAYOFYEAR)'
                      ' - (gettime(DT_DAYOFWEEK) + 6) % 7', WEEK_START)
        saved = date(2026, 12, 28).toordinal() - 1
        for day in [date(2026, 12, 31), date(2027, 1, 1), date(2027, 1, 3)]:
            self.assertIn('可到委托板盖章', week_status(day, saved, 6))
        self.assertIn('还缺生活和', week_status(date(2027, 1, 4), saved, 6, seal=saved))

    def test_eight_dates_cross_year_and_overlap(self):
        self.assertEqual(NAMES, ['新春', '情人节', '白色情人节', '复活节', '儿童周', '端午', '万圣节', '圣诞节'])
        self.assertEqual(INDEX, [0, 1, 3, 4, 5, 6, 7, 10])
        def label(md):
            return f'{md // 100}.{md % 100:02}'
        self.assertEqual(values(INIT, '.date$'), [label(START[i]) + '-' + label(STOP[i]) for i in INDEX])
        for md, names in [(1209, []), (1210, ['圣诞节']), (1231, ['圣诞节']), (101, ['圣诞节']),
                          (105, ['圣诞节']), (106, []), (207, ['新春', '情人节']), (220, ['新春', '情人节']),
                          (221, ['情人节']), (601, ['儿童周', '端午']), (607, ['儿童周', '端午']), (608, ['端午'])]:
            self.assertEqual(snapshot(20260000 + md, 0, {}, flags(md))[0], names)
        self.assertIn('.@total = getarraysize(.festival$);', JOURNAL)
        self.assertIn('if (.@on) .@active$ +=', JOURNAL)
        self.assertRegex(JOURNAL, r'if \(\.@stamp\) \.@owned\+\+;\s*else \{\s*\.@missing\$ \+= [^;]+;\s*if \(\.@on\) \.@earn\$ \+=')
        self.assertIn('可得：" + .@earn$ + "。"', JOURNAL)
        self.assertNotIn('DT_MONTH', JOURNAL)
        self.assertIn('今天没有节庆', snapshot(20260601, 0, {}, set())[3])  # server flags override dates

    def test_filters_first_date_and_shared_paid_day(self):
        self.assertIn('select("只看仍缺:只看当季:查看全部:离开")', MENU)
        self.assertIn('if (.@day != gettime(DT_YYYYMMDD)) goto L_Refresh;', MENU)
        self.assertIn('callsub S_Season, .@view;', MENU)
        for token in ('if (.@view == 1 && .@stamp) continue;', 'if (.@view == 2 && !.@on) continue;',
                      '.date$[.@i]', '"  首次 " + .@stamp', 'if (!.@shown)', 'mes .@row$[.@i];'):
            self.assertIn(token, JOURNAL)
        day, enabled = 20260601, flags(601)
        alice, bob = {4: 20250530}, {5: 20240610}
        self.assertEqual(snapshot(day, 0, {}, enabled)[3], '本角色今天交付每日委托可得：儿童周、端午')
        self.assertEqual(snapshot(day, 20260531, alice, enabled, 2)[2:],
                         ([('儿童周', 20250530), ('端午', 0)], '本角色今天交付每日委托可得：端午'))
        self.assertEqual(snapshot(day, 0, bob, enabled)[3], '本角色今天交付每日委托可得：儿童周')
        for stamps in (alice, bob):
            active, missing, rows, hint = snapshot(day, day, stamps, enabled, 1)
            self.assertEqual(len(missing), 7)
            self.assertEqual(rows, [(name, 0) for name in missing])
            self.assertEqual(len(set(active) & set(missing)), 1)
            self.assertEqual(hint, '本账号今天已交付，不能再领印记。')
            self.assertEqual(len(snapshot(day, 0, stamps, enabled, 3)[2]), 8)
        full = dict.fromkeys(range(8), 20250101)
        self.assertEqual(snapshot(day, 0, full, enabled, 1)[1:3], ([], []))
        self.assertIn('已集齐', snapshot(day, 0, full, enabled)[3])
        self.assertIn('不能再领', snapshot(day, day + 1, {}, set())[3])


if __name__ == '__main__':
    unittest.main()
