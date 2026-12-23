#!/usr/bin/env python3
"""Offline rally source contracts and synthetic snapshots; not a rAthena VM."""
from pathlib import Path
import re
import unittest


ROOT = Path(__file__).resolve().parents[2]
SOURCE = (ROOT / 'npc/custom/cz/cz_guild.txt').read_text(encoding='utf-8')
SCRIPT = re.sub(r'//.*', '', SOURCE)
SHARED, FIELD = SCRIPT.split('F_CzRally\t{', 1)[1].split('setarray .@x[1]')
ACTIONS, REST = FIELD.split('L_Error:')
ERROR, ENTRIES = REST.split('\n}', 1)
INIT, REST = ENTRIES.split('OnInit:')[1].split('OnRally:')
COMMAND = REST.split('\n}', 1)[0]
LABELS = re.findall(r'"([^"]+)"', SHARED.split('setarray .@label$[1],')[1].split(';')[0])


def snapshot(flag=1, same_leader=True, same_day=True, ttl=1800, second=0,
             book_today=True, count=0, account_day=0, today=20261231):
    valid = flag and same_leader and same_day and ttl > 0
    rally = (LABELS[flag - 1], min(ttl, 86400 - second)) if valid else None
    signed = count if book_today else 0
    return rally, account_day >= today, signed, max(0, 2 - signed)


class GuildRally(unittest.TestCase):
    def test_immediate_self_only(self):
        self.assertEqual(INIT.strip(), 'bindatcmd "czrally", strnpcinfo(3) + "::OnRally", 0, 100;\n\tend;')
        self.assertRegex(COMMAND, r'^\s*if \(charat\(\.@atcmd_command\$, 0\) != "@"\) end;\s*'
                         r'if \(\.@atcmd_numparameters\) \{\s*dispbottom "[^"]+@czrally。";\s*end;\s*\}\s*'
                         r'callfunc "F_CzRally", -1;\s*end;\s*$')
        self.assertIn('.@at = getarg(0);', SHARED)
        for part, n in [(SHARED, 3), (ERROR, 1)]:
            self.assertIn('if (.@at == -1) {', part)
            self.assertRegex(part, r'if \(\.@at == -1\) \{(?:\s*dispbottom [^;]+;){%d}\s*return;\s*\}' % n)
        query = SHARED + ERROR.split('mes ')[0]
        code = re.sub(r'"[^"]*"|\.@\w+\$?', '', query)
        self.assertFalse(set(re.findall(r'[#@\w]+', code)) - {
            'getarg', 'getcharid', 'getguildmasterid', 'gettime', 'DT_YYYYMMDD', 'gettimetick', 'getd',
            'setarray', 'min', 'if', 'else', 'goto', 'L_Error', 'dispbottom', 'return', '#cz_rally_day',
            'cz_rally_total', '0', '1', '2', '60', '86400'})
        self.assertNotRegex(code, r'(?:#cz_rally_day|cz_rally_total)\s*(?:=(?!=)|\+\+|--)')
        self.assertEqual(query.count('setarray '), 1)
        for guard in ('.@g <= 0', '.@master <= 0', '.@dest < 0 || .@dest > 2', '.@signed < 0'):
            self.assertIn(guard, SHARED.split('setarray')[0])
        for hint in ('请先加入公会', '无法确认会长', '集合服务状态异常'):
            self.assertIn(hint, SHARED)

    def test_validity_and_midnight(self):
        self.assertEqual(LABELS, ['南门 (156,35)', '东门 (278,203)'])
        for token in ('getcharid(2)', 'getguildmasterid(.@g)', '"$@cz_meet" + .@g + "_"',
                      '.@end = getd(.@key$ + "end")', '.@dest = getd(.@key$ + "flag")',
                      '.@now = gettimetick(2)', '.@seconds = gettimetick(1)', '.@date != gettime(DT_YYYYMMDD)',
                      'getd(.@key$ + "lead") != .@master || .@end <= .@now || getd(.@key$ + "day") != .@date) .@dest = 0;',
                      'min(.@end - .@now, 86400 - .@seconds)', '(.@left / 60)', '(.@left % 60)', '没有有效集合令'):
            self.assertIn(token, SHARED)
        self.assertEqual(snapshot()[0], ('南门 (156,35)', 1800))
        self.assertEqual(snapshot(flag=2, second=86399)[0], ('东门 (278,203)', 1))
        self.assertEqual(snapshot(second=86299, ttl=61)[0][1], 61)
        for change in (dict(flag=0), dict(same_leader=False), dict(same_day=False), dict(ttl=0), dict(ttl=-1)):
            self.assertIsNone(snapshot(**change)[0])

    def test_daily_book_independent_of_order_and_account(self):
        for token in ('"$cz_meet" + .@g + "_"', 'getd(.@book$ + "day") == .@date ? getd(.@book$ + "n") : 0',
                      '#cz_rally_day >= .@date ? "已报到" : "未报到"', '本角色累计报到 " + cz_rally_total',
                      '.@signed >= 2 ? "已解锁" : "还差 " + (2 - .@signed)'):
            self.assertIn(token, SHARED)
        for count, missing in enumerate([2, 1, 0, 0]):
            self.assertEqual(snapshot(flag=0, count=count, account_day=20261231), (None, True, count, missing))
        self.assertEqual(snapshot(same_day=False, book_today=False, count=3, account_day=20261231,
                                  today=20270101), (None, False, 0, 2))

    def test_private_flag_from_all_three_desks(self):
        for spot, place in enumerate(('176,185', '156,35', '278,203')):
            self.assertRegex(ENTRIES, fr'prontera,{place},4\tscript\t[^\n]+\n\s*callfunc "F_CzRally", {spot};')
        self.assertIn('setarray .@x[1], 156, 278;', SCRIPT)
        self.assertIn('setarray .@y[1], 35, 203;', SCRIPT)
        before, after = ACTIONS.split('if (.@action == 6) {')
        mark, rest = after.split('if (.@action == 1) {')
        self.assertTrue(before.rstrip().endswith('if (.@dest < 1 || .@dest > 2) goto L_Changed;'))
        self.assertRegex(mark, r'^\s*viewpoint 0, \.@x\[\.@dest\], \.@y\[\.@dest\], 220, 0x3399FF;'
                         r'\s*mes [^;]+;\s*mes [^;]+;\s*close;\s*\}\s*$')
        for hint in ('.@label$[.@dest]', '仅本人', '约 15 秒', '不是成员实时位置'):
            self.assertIn(hint, mark)
        self.assertEqual(SCRIPT.count('viewpoint'), 1)
        self.assertNotRegex(SCRIPT, r'\b(?:addtimer|deltimer|addtimercount|sleep2?|attachrid|detachrid|'
                            r'announce|mapannounce|areaannounce|getitem|delitem|getexp|Zeny|query_sql)\b')
        self.assertIn('navigateto "prontera", .@x[.@dest], .@y[.@dest], NAV_NONE, 0;', rest)
        self.assertLess(rest.index('if (.@action != 2) close;'), rest.index('#cz_rally_day = .@date;'))

    def test_marker_wire_id_and_self_only(self):
        def read(name):
            return (ROOT / name).read_text(encoding='utf-8')

        buildin = read('src/map/script.cpp').split('BUILDIN_FUNC(viewpoint)', 1)[1].split('\n}', 1)[0]
        self.assertIn('script_charid2sd(7, sd)', buildin)
        clif = read('src/map/clif.cpp').split('void clif_viewpoint(', 1)
        self.assertIn('0 = display mark for 15 seconds', clif[0])
        self.assertIn('&sd, SELF', clif[1].split('\n}', 1)[0])
        packet = read('src/map/packets.hpp').split('struct PACKET_ZC_COMPASS {', 1)[1].split('}', 1)[0]
        self.assertIn('uint8 id;', packet)
        # The race's 7022 is actually 110 on the wire. Compare the low byte, not script literals.
        for name in ('cz_adventure', 'cz_neighbours'):
            npc = read('npc/custom/cz/' + name + '.txt')
            ids = re.findall(r'\bviewpoint\s+[^,;]+,[^,;]+,[^,;]+,\s*(\d+)\s*,', npc)
            self.assertTrue(ids)
            self.assertNotIn(220, {int(n) & 255 for n in ids})

    def test_preview_cancel_and_same_order_even_on_same_second_reissue(self):
        setup, preview, publish = ACTIONS.split('if (.@action == 4) {')
        start, menu = setup.split('next;')
        for token in ('.@aid = playerattached();', '.@cid = getcharid(0);',
                      '.@aid <= 0 || .@cid <= 0 || strcharinfo(3) != "prontera"'):
            self.assertIn(token, start)
        self.assertIn('.@action = select(', menu)
        changes, check = preview.split('if (select("取消:确认修改") != 2) close;')
        for token in ('if (getcharid(0) != .@master)', 'if (.@pick < 1 || .@pick > 3) close;',
                      'if (.@pick == 3 && !.@dest)', '原令：', '.@label$[.@dest]', '无有效集合令',
                      '将撤回集合令', '覆盖为：', '发布到：', '.@label$[.@pick]', '30 分钟', '零点失效'):
            self.assertIn(token, changes)
        checks = check.split('if (playerattached() != .@aid) end;')[1]
        self.assertNotRegex(checks + publish, r'\b(?:select|prompt|next|sleep2?|progressbar)\b')
        self.assertIn('if (getcharid(0) != .@cid || getcharid(2) != .@g || getguildmasterid(.@g) != .@master '
                      '|| .@date != gettime(DT_YYYYMMDD) || strcharinfo(3) != "prontera") goto L_Changed;',
                      ' '.join(checks.split()))
        # Unlocked local travel doesn't require any live order. Every other action does a fresh comparison.
        travel, recheck = checks.split('warp "prontera", .@x[.@pick], .@y[.@pick] - 1;')
        self.assertIn('getd(.@book$ + "n") < 2 || Hp <= 0', travel)
        self.assertNotIn('getd(.@key$', travel)
        fields = ('rev', 'end', 'flag', 'lead', 'day')
        for key in fields:
            self.assertIn(f'.@{key} = getd(.@key$ + "{key}");', SHARED + start)
        mismatch = ' || '.join(f'getd(.@key$ + "{key}") != .@{key}' for key in fields)
        self.assertIn('if (' + mismatch + ') goto L_Changed;', ' '.join(recheck.split()))
        self.assertIn('if (.@dest && (.@flag != .@dest || .@lead != .@master || .@day != .@date '
                      '|| .@end <= gettimetick(2))) goto L_Changed;', recheck)
        self.assertTrue(publish.lstrip().startswith('if (getcharid(0) != .@master) goto L_Changed;'))
        writes = re.findall(r'setd \.@key\$ \+ "(\w+)", ([^;]+);', SCRIPT)
        self.assertEqual(writes, [('lead', '.@master'), ('day', '.@date'), ('flag', '.@pick == 3 ? 0 : .@pick'),
                                  ('end', '.@pick == 3 ? 0 : gettimetick(2) + 1800'), ('rev', '.@rev + 1')])
        self.assertEqual(publish.split('close;', 1)[0].count('setd .@key$'), len(writes))

    def test_field_actions_and_lengths(self):
        self.assertEqual(re.findall(r'select\("([^"]+)"\)', ACTIONS), [
            '查看路线:在此报到:城内双门直达:会长发布或撤回:离开:标出集合旗',
            '南门集合:东门集合:撤回集合:不修改', '取消:确认修改', '直达南门:直达东门:不去'])
        self.assertIn('if (.@action == 5) close;', ACTIONS)
        for name in ('rally', 'mine', 'gates'):
            self.assertIn('mes .@' + name + '$;', ACTIONS)
            self.assertIn('.@' + name + '$', SHARED.split('if (.@at == -1)')[1])
        for token in ('getcharid(0) != .@master', 'getd(.@key$ + "end") != .@end', 'gettimetick(2) + 1800',
                      'getd(.@book$ + "n") < 2 || Hp <= 0', 'warp "prontera", .@x[.@pick], .@y[.@pick] - 1;',
                      '.@at != .@dest || distance(', '> 4 || Hp <= 0', 'if (#cz_rally_day >= .@date)',
                      '#cz_rally_day = .@date;', 'cz_rally_total++;', 'setd .@book$ + "n", .@signed + 1;'):
            self.assertIn(token, ACTIONS)
        self.assertEqual(SOURCE.encode('gbk').decode('gbk'), SOURCE)
        # CHAT_SIZE_MAX (256) minus the color chat header and terminating NUL.
        for name, dynamic in [('rally', LABELS[1] + '30' + '59'), ('mine', '9' * 19), ('gates', '9' * 19 + '2'), ('error', '')]:
            bodies = re.findall(r'\.@' + name + r'\$ = ([^;]+);', SHARED)
            line = next(s for s in SCRIPT.splitlines() if 'dispbottom ' in s and '.@' + name + '$' in s)
            self.assertTrue(bodies)
            for body in bodies:
                text = ''.join(re.findall(r'"([^"]*)"', line + body)) + dynamic
                for encoding in ('gbk', 'utf-8'):
                    self.assertLessEqual(len(text.encode(encoding)), 256 - 12 - 1)


if __name__ == '__main__':
    unittest.main()
