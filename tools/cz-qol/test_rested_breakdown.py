#!/usr/bin/env python3
"""Rested EXP source contracts and synthetic boundary cases, without a server or DB."""
from pathlib import Path
import re
import unittest


ROOT = Path(__file__).resolve().parents[2]
SOURCE = (ROOT / 'npc/custom/cz/cz_adventure.txt').read_text(encoding='utf-8')
NPC = re.sub(r'//.*', '', SOURCE.split('script\tcz_rested\t', 1)[1].split('\n}', 1)[0])
INIT, REST = NPC.split('OnRestStatus:')
COMMAND, EVENTS = REST.split('OnPCLogoutEvent:')
HISTORY, PREVIEW = COMMAND.split('if (.@atcmd_numparameters != 1')
LOGOUT, REST = EVENTS.split('OnPCLoginEvent:')
LOGIN, LINE = REST.split('S_RestLine:')
BEFORE, AFTER = LOGIN.split('getexp2 .@base, .@job;')


class RestedBreakdown(unittest.TestCase):
    def test_only_immediate_self_command_and_canonical_hours(self):
        self.assertIn('bindatcmd "rested", strnpcinfo(3) + "::OnRestStatus", 0, 100;', INIT)
        self.assertTrue(COMMAND.strip().startswith('if (!playerattached() || charat(.@atcmd_command$, 0) != "@") end;'))
        self.assertIn('if (!.@atcmd_numparameters) {', HISTORY)
        self.assertRegex(HISTORY, r'end;\s*}\s*$')
        self.assertIn('if (.@atcmd_numparameters != 1 || getstrlen(.@atcmd_parameters$[0]) > 2) goto L_RestUsage;', COMMAND)
        self.assertRegex(PREVIEW, r'goto L_RestUsage;\s*\.@h = atoi\(\.@atcmd_parameters\$\[0\]\);\s*'
                         r'if \(\.@h < 1 \|\| \.@h > 48 \|\| \.@atcmd_parameters\$\[0\] != "" \+ \.@h\) '
                         r'goto L_RestUsage;\s*\.@route = cz_exp_routes\(\);')
        self.assertRegex(PREVIEW, r'end;\s*L_RestUsage:\s*dispbottom "[^"\n]+";\s*end;\s*$')
        # atoi would accept a sign or a numeric prefix. Require an exact decimal round trip.
        for text in [str(h) for h in range(50)] + ['', '01', '+1', '-1', '1x', '2.5', '1e1', '４', '9'*100, '别名']:
            prefix = re.match(r'[+-]?[0-9]+', text) if len(text) <= 2 else None
            h = int(prefix[0]) if prefix else 0
            self.assertEqual(1 <= h <= 48 and text == str(h), text in map(str, range(1, 49)), text)

    def test_replay_only_reads_character_text_and_preview_is_local(self):
        for item in ('没有可查询的离线记录', 'dispbottom @cz_rest$[1];', 'dispbottom @cz_rest$[2];', '@rested 8'):
            self.assertIn(item, HISTORY)
        self.assertNotRegex(HISTORY, r'cz_logout|cz_exp_routes|Next\w+Exp|callsub|@cz_rest\$(?:\[\d\])?\s*=(?!=)')
        self.assertNotIn('@cz_rest', PREVIEW + LINE)
        self.assertIn('不发放、不改记录', PREVIEW)
        # Only local assignments, display, arithmetic, and the known read-only helpers.
        code = re.sub(r'"[^"]*"|\.@\w+\$?|@cz_rest\$', '', COMMAND + LINE)
        self.assertFalse(set(re.findall(r'[A-Za-z_@#$][\w$]*', code)) - {
            'if', 'end', 'playerattached', 'charat', 'dispbottom', 'getstrlen', 'goto', 'L_RestUsage',
            'atoi', 'cz_exp_routes', 'NextBaseExp', 'NextJobExp', 'callsub', 'S_RestLine',
            'return', 'getarg', 'callfunc'})
        self.assertEqual(set(re.findall(r'callfunc\("(\w+)"', COMMAND + LINE)), {'F_InsertComma'})

    def test_consume_once_then_snapshot_both_before_one_conditional_grant(self):
        self.assertEqual(LOGOUT.strip(), 'cz_logout = gettimetick(2);\n\tend;')
        self.assertEqual(NPC.count('cz_logout = 0;'), 1)
        self.assertEqual(NPC.count('getexp2'), 1)
        self.assertEqual(LOGIN.count('gettimetick(2)'), 1)
        self.assertNotRegex(LOGIN, r'\b(?:sleep2?|next|select|input|attachrid|query_sql|getexp)\b')
        ordered = ['if (cz_petexp_end)', 'F_CzPetStatus', 'if (!cz_logout)\n\t\tend;',
                   '.@seconds = gettimetick(2) - cz_logout;', '.@h = .@seconds / 3600;', 'cz_logout = 0;',
                   '实际离线', '(.@seconds % 3600 / 60)', '(.@seconds % 60)', 'if (.@h < 1)',
                   'deletearray @cz_rest$[0];', 'if (.@seconds < 0)', '离线时间异常', '不足 1 小时，计入 0 小时',
                   'end;', 'if (.@h > 48)\n\t\t.@h = 48;', '.@route = cz_exp_routes();',
                   '.@need_base = NextBaseExp;', '.@need_job = NextJobExp;',
                   'if (.@base > 0 || .@job > 0)']
        start = 0
        for token in ordered:
            start = BEFORE.index(token, start) + len(token)
        self.assertTrue(BEFORE.rstrip().endswith('if (.@base > 0 || .@job > 0)'))
        self.assertNotRegex(AFTER + LINE, r'Next\w+Exp|cz_exp_routes|cz_logout|基础经验 \+|职业经验 \+')
        self.assertIn('@cz_rest$ = .@time$ + "，" + .@credit$', AFTER)
        self.assertIn('已达上限', AFTER)
        self.assertEqual(AFTER.count('不代表最终实得'), 2)

    def test_each_track_capped_independently_and_floored_per_hour(self):
        self.assertIn('0.5% 向下取整', HISTORY)
        self.assertIn('最多 48 小时', HISTORY)
        states = ['if (!getarg(1))', '等级上限', 'if (.@need <= 0)', '无有效升级需求',
                  '.@per = .@need / 200;', 'if (!.@per)', '每小时不足 1 点', '.@h = getarg(3);',
                  '.@total = getarg(4, .@per * .@h);', 'callfunc("F_InsertComma", .@total)']
        self.assertEqual(states, sorted(states, key=LINE.index))
        for bit, name, kind, param in [(1, '基础', 'base', 'NextBaseExp'), (2, '职业', 'job', 'NextJobExp')]:
            self.assertIn(f'.@{kind} = (.@route & {bit}) ? .@need_{kind} / 200 * .@h : 0;', BEFORE)
            self.assertIn(f'@cz_rest$[{bit}] = callsub(S_RestLine, "{name}", .@route & {bit}, '
                          f'.@need_{kind}, .@h, .@{kind});', AFTER)
            self.assertIn(f'dispbottom callsub(S_RestLine, "{name}", .@route & {bit}, {param}, .@h);', PREVIEW)
        # Use the script operands for elapsed time, cap, masks and both hourly rates.
        span = int(re.search(r'\.@h = \.@seconds / (\d+);', BEFORE)[1])
        cap = int(re.search(r'\.@h = (\d+);', BEFORE)[1])
        rates = re.findall(r'\(\.@route & (\d+)\) \? \.@need_\w+ / (\d+) \* \.@h : 0;', BEFORE)
        for seconds, credited in [(-1, 0), (0, 0), (3599, 0), (3600, 1), (7199, 1), (7200, 2),
                                  (172799, 47), (172800, 48), (172801, 48), (360000, 48)]:
            hours = min(max(seconds, 0) // span, cap)
            self.assertEqual(hours, credited)
            for route in range(8):  # trait-job bit must not gate either track
                for needs, hourly in [((199, 399), (0, 1)), ((200, 0), (1, 0)), ((99999, 401), (499, 2))]:
                    amounts = [need // int(divisor) * hours if route & int(bit) else 0
                               for need, (bit, divisor) in zip(needs, rates)]
                    self.assertEqual(amounts, [hourly[0] * credited if route & 1 else 0,
                                               hourly[1] * credited if route & 2 else 0])

    def test_gbk_and_private_chat_budget(self):
        self.assertEqual(SOURCE.encode('gbk').decode('gbk'), SOURCE)
        # clif_messagecolor_target reserves 12 bytes and a trailing zero. Bound even int64 text.
        number = len(f'{2**63 - 1:,}')
        for encoding in ('gbk', 'utf-8'):
            def fixed(body):
                return sum(len(s.encode(encoding)) for s in re.findall(r'"([^"]*)"', body) if s != 'F_InsertComma')

            for row in (COMMAND + AFTER).splitlines():
                if 'dispbottom ' in row or '.@rule$ =' in row:
                    self.assertLessEqual(fixed(row) + 2 * number, 243)
            recap = ''.join(row for row in LOGIN.splitlines() if '.@time$ =' in row or '.@credit$ =' in row)
            for row in LOGIN.splitlines():
                if '@cz_rest$ =' in row:
                    self.assertLessEqual(fixed(recap + row + '"[本次登录] "') + 20 + 6, 243)
            self.assertLessEqual(fixed(LINE.split('if (!getarg(1))')[0] + LINE.split('.@label$ +=')[1])
                                 + len('基础'.encode(encoding)) + 3 * number + 2, 243)


if __name__ == '__main__':
    unittest.main()
