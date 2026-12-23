#!/usr/bin/env python3
"""Offline jukebox source contracts and synthetic rounds; no server, client or script VM."""
from pathlib import Path
import re
import unittest


ROOT = Path(__file__).resolve().parents[2]
SOURCE = (ROOT / 'npc/custom/cz/cz_services.txt').read_text(encoding='utf-8').split('::cz_jukebox')[1].split('\n}')[0]
SCRIPT = re.sub(r'//.*', '', SOURCE)
FIELD, REST = SCRIPT.split('L_Stale:')
STALE, REST = REST.split('L_Restore:')
RESTORE, REST = REST.split('L_Play:')
PLAY, REST = REST.split('OnInit:')
INIT, REST = REST.split('OnRadio:')
RADIO, REST = REST.split('OnRadioOff:')
OFF, TIMER = REST.split('OnTimer180000:')
PAGE, CONFIRM = FIELD.split('mes "[主城队列]";')[1:]
ME = 2000001
QUEUE = ((101, 2000002, 10), (33, ME, 20), (150, 2000003, 30))  # song, account, queued_at


def snapshot(now=8, session=7, radio=7, elapsed=0, queue=QUEUE, after=320, clock=20):
    rows = [(song, owner == ME) for song, owner, _ in queue[:5]] if now else []
    mine = next(((i, song) for i, (song, own) in enumerate(rows, 1) if own), None)
    return ((now, max(0, 180 - elapsed // 1000)) if now else None, rows,
            bool(now and session > 0 and radio == session), mine, max(0, after - clock))


def page(queue=QUEUE, session=7, turn=2, now=8):
    mine = next(((i, song, stamp) for i, (song, owner, stamp) in enumerate(queue[:5]) if owner == ME), None)
    return session, turn, now, mine


def choose(shown, current, action, elapsed=0):
    if not current[2] or current[0] <= 0 or shown[:3] != current[:3] or elapsed >= 180000:
        return 'stale'
    if action == 'join':
        return 'join'
    if shown[3] != current[3]:
        return 'stale'
    return 'withdraw' if shown[3] else 'none'


def manual_off(command, parameters, location, radio):
    """Arguments visible to the bound event; queued calls have empty command locals."""
    if not command.startswith('@') or parameters:
        return radio, None
    return 0, '08' if location == 'prontera' else None


def follow(radio, session=7, now=33, city=True, busy=False):
    if busy or not city or session <= 0 or radio != session:
        return radio, None
    return (radio, f'{now:02d}') if now else (0, '08')


class Jukebox(unittest.TestCase):
    def test_immediate_self_only(self):
        # npc_do_atcmd_event queues only an event name, not the command's .@ locals.
        engine = (ROOT / 'src/map/npc.cpp').read_text(encoding='utf-8').split('int32 npc_do_atcmd_event(')[1].split('\n}')[0]
        queued, direct = engine.split('st = script_alloc_state(')
        self.assertIn('safestrncpy(sd->eventqueue[l],eventname,EVENT_NAME_LENGTH);', queued)
        self.assertNotIn('.@atcmd_', queued)
        self.assertIn('".@atcmd_command$", 0, command', direct)
        self.assertIn('".@atcmd_numparameters", 0, j', direct)
        for name, body in [('Radio', RADIO), ('RadioOff', OFF)]:
            cmd = 'cz' + name.lower()
            self.assertEqual(INIT.count(f'bindatcmd "{cmd}", strnpcinfo(3) + "::On{name}", 0, 100;'), 1)
            self.assertRegex(body, r'^\s*if \(charat\(\.@atcmd_command\$, 0\) != "@"\) end;\s*'
                             r'if \(\.@atcmd_numparameters\) \{\s*dispbottom "[^"]+@' + cmd + r'。";\s*end;\s*\}')
            self.assertNotIn('atcmd_parameters', body)
            self.assertTrue(body.rstrip().endswith('end;'))

    def test_status_private_local_work_only(self):
        code = re.sub(r'"[^"]*"', '', RADIO)
        writes = re.findall(r'([.@#$\w]+)\s*(?:[-+*/|&]?=(?!=)|\+\+|--)', code)
        self.assertTrue(writes and all(var.startswith('.@') for var in writes), writes)
        names = re.findall(r'[.@#$A-Za-z_]\w*', re.sub(r'\.@\w+\$?', '', code))
        self.assertEqual(set(names), set('''if else for end dispbottom charat min max getnpctimer
            getarraysize getcharid gettimetick .now .queue .owner .session @cz_bgm_radio #cz_bgm_after'''.split()))
        for line in re.findall(r'dispbottom ([^;]+);', code):
            self.assertNotIn(',', line.replace('max(0, 180 - getnpctimer(0) / 1000)', ''))
        self.assertEqual(RADIO.count('.owner'), 1)
        self.assertEqual(RADIO.count('getcharid'), 1)
        for token in ('if (.now) {', '当前未播', 'max(0, 180 - getnpctimer(0) / 1000)',
                      '.@size = min(5, getarraysize(.queue));', 'for (.@i = 0; .@i < .@size; .@i++)',
                      '.@order$ += (.@i ? "、" : "") + .queue[.@i]', 'if (.owner[.@i] == getcharid(3))',
                      '.@order$ += "（本账号）";', '.@mine$ = "第 " + (.@i + 1) + " 位，" + .queue[.@i]',
                      '.now && .session > 0 && @cz_bgm_radio == .session', '已登记', '未登记', '播放以客户端为准',
                      'max(0, #cz_bgm_after - gettimetick(2))', '.@order$ == "" ? "无"', '.@mine$ == "" ? "无"'):
            self.assertIn(token, RADIO)

    def test_empty_full_expired_and_different_account(self):
        self.assertEqual(snapshot(now=0), (None, [], False, None, 300))
        self.assertEqual(snapshot(session=0, radio=0, queue=(), clock=320), ((8, 180), [], False, None, 0))
        self.assertEqual(snapshot(elapsed=179999, clock=319),
                         ((8, 1), [(101, False), (33, True), (150, False)], True, (2, 33), 1))
        self.assertEqual(snapshot(elapsed=181000, radio=6, clock=321, queue=QUEUE[:1]),
                         ((8, 0), [(101, False)], False, None, 0))
        over = QUEUE + ((4, 2000004, 40), (5, 2000005, 50), (6, 2000006, 60))
        self.assertEqual([song for song, _ in snapshot(queue=over)[1]], [101, 33, 150, 4, 5])

    def test_exit_only_and_opt_in_timer(self):
        self.assertRegex(OFF.split('}', 1)[1], r'^\s*dispbottom callsub\(S_RadioOff\);\s*end;\s*$')
        self.assertRegex(RESTORE, r'^\s*mes callsub\(S_RadioOff\);\s*close;\s*S_RadioOff:\s*'
                         r'@cz_bgm_radio = 0;\s*if \(strcharinfo\(3\) != "prontera"\)\s*return "[^"]+未更改地图音乐。";'
                         r'\s*playBGM "08";\s*return "[^"]+已请求恢复[^"]+";\s*$')
        self.assertEqual(SCRIPT.count('@cz_bgm_radio = .session;'), 2)
        self.assertNotRegex(SCRIPT, r'playBGMall|attachrid|detachrid|doevent|donpcevent|addtimer|sleep|announce')
        self.assertIn('(getarg(0) < 10 ? "0" : "") + getarg(0);', PLAY)
        self.assertRegex(TIMER, r'addrid\(5, 1, "prontera"\);\s*if \(\.session <= 0 \|\| @cz_bgm_radio != \.session\)\s*end;'
                         r'\s*if \(\.now\) \{\s*callsub L_Play, \.now;\s*\} else \{\s*@cz_bgm_radio = 0;\s*playBGM "08";')
        for change in (dict(city=False), dict(busy=True), dict(session=8)):
            self.assertEqual(follow(7, **change), (7, None))
        self.assertEqual(follow(0, 0), (0, None))
        self.assertEqual(follow(0), (0, None))  # manually opted out
        self.assertEqual(follow(7, now=3), (7, '03'))
        self.assertEqual(follow(7, now=150), (7, '150'))
        self.assertEqual(follow(7, now=0), (0, '08'))
        self.assertEqual(follow(6, now=0), (6, None))

    def test_manual_exit_map_and_replay(self):
        for location in ('prontera', 'geffen'):
            for command, count in [('', 0), ('#czradiooff', 0), ('@czradiooff', 1), ('@czradiooff', 2)]:
                self.assertEqual(manual_off(command, count, location, 7), (7, None))
            for radio in (0, 6, 7):
                after, request = manual_off('@czradiooff', 0, location, radio)
                self.assertEqual((after, request), (0, '08' if location == 'prontera' else None))
                self.assertEqual(follow(after), (0, None))
                self.assertEqual(snapshot(radio=after)[2:], (False, (2, 33), 300))

    def test_confirm_only_displayed_targets(self):
        ordered = ['.@session = .session;', '.@turn = .turn;', '.@song = .now;', '.@pos = -1;',
                   'if (.owner[.@i] == getcharid(3))', '.@pos = .@i;', '.@queued = .queue[.@i];',
                   '.@queued_at = .queued_at[.@i];', 'next;', 'select("收听主城队列:撤回我的候播:离开")',
                   '!.now || .session <= 0 || .session != .@session || .turn != .@turn || .now != .@song || getnpctimer(0) >= 180000) goto L_Stale;',
                   'if (.@action == 1)', '@cz_bgm_radio = .session;', 'callsub L_Play, .now;',
                   'if (inarray(.owner, getcharid(3)) != .@pos) goto L_Stale;', 'if (.@pos < 0)',
                   'if (!.@queued || .queue[.@pos] != .@queued || .queued_at[.@pos] != .@queued_at) goto L_Stale;',
                   'deletearray .queue[.@pos], 1;']
        indices = [PAGE.index(step) for step in ordered]
        self.assertEqual(indices, sorted(indices))
        self.assertRegex(STALE, r'^\s*mes "[^"]+已过期[^"]+";\s*close;\s*$')
        self.assertIn('.turn++;', TIMER)
        self.assertIn('.session = gettimetick(0) + 1;', CONFIRM)
        self.assertRegex(CONFIRM, r'\.@session = \.session;\s*\.@turn = \.turn;[\s\S]+next;\s*if \(select\("取消:免费点歌并收听本轮"\) != 2\)'
                         r'\s*close;\s*if \(\.session != \.@session \|\| \.turn != \.@turn [^;]+goto L_Stale;')
        for arr in ('queue', 'owner', 'queued_at'):
            self.assertEqual(PAGE.count(f'deletearray .{arr}[.@pos], 1;'), 1)
            self.assertEqual(TIMER.count(f'deletearray .{arr}[0], 1;'), 1)
            self.assertIn(f'.{arr}[.@size] = ', CONFIRM)

    def test_stale_pages_never_join_or_remove_a_replacement(self):
        shown = page()
        for action in ('join', 'withdraw'):
            for changed in (page(session=8), page(now=0), page(now=33), page(turn=4)):
                self.assertEqual(choose(shown, changed, action), 'stale')
            self.assertEqual(choose(shown, shown, action, 180000), 'stale')
            self.assertEqual(choose(shown, shown, action, 179999), action)
        self.assertEqual(choose(page(()), page(()), 'withdraw'), 'none')
        self.assertEqual(choose(page(()), shown, 'withdraw'), 'stale')
        for changed in ((), QUEUE[1:], QUEUE[:1] + ((34, ME, 20),), QUEUE[:1] + ((33, ME, 321),),
                        QUEUE[:1] + ((33, 2000099, 20),)):
            self.assertEqual(choose(shown, page(changed), 'withdraw'), 'stale')

    def test_original_free_rules(self):
        for token in ('按编号试听:随机试听:我的收藏（试听）:主城队列:退出收听并恢复地图音乐:离开',
                      'input(.@n, 0, 150) != 0 || .@n < 1', 'rand(1, 150)', 'getarraysize(cz_bgm_fav) >= 10',
                      'deletearray cz_bgm_fav[.@pos], 1;', 'cz_bgm_fav[getarraysize(cz_bgm_fav)] = .@n;',
                      '#cz_bgm_after > .@time', '.@size >= 5 || inarray(.owner, getcharid(3)) >= 0',
                      '.now == .@n || inarray(.queue, .@n) >= 0', '.@time = gettimetick(2);'):
            self.assertIn(token, FIELD)
        self.assertEqual(SCRIPT.count('#cz_bgm_after = .@time + 300;'), 1)
        self.assertNotRegex(SCRIPT, r'Zeny|getitem|delitem|query_sql|cashpoints|kafrapoints')

    def test_gbk_and_private_chat_budget(self):
        self.assertEqual(SOURCE.encode('gbk').decode('gbk'), SOURCE)
        # Include both alternatives, five max-size entries and even a marker on every row.
        def fixed(expr):
            return ''.join(re.findall(r'"([^"]*)"', expr))
        order = (fixed(''.join(re.findall(r'\.@order\$ \+= ([^;]+);', RADIO))) + '150') * 5
        mine = fixed(re.search(r'\.@mine\$ = ([^;]+);', RADIO)[1]) + '5150'
        for line in re.findall(r'(?:dispbottom|return) ([^;]+);', RADIO + OFF + RESTORE):
            text = fixed(line) + (order if '.@order$' in line else '') + (mine if '.@mine$' in line else '')
            text += '9' * 20 if '.@wait' in line else '150180'
            for encoding in ('gbk', 'utf-8'):
                self.assertLessEqual(len(text.encode(encoding)), 256 - 12 - 1)  # CHAT_SIZE_MAX, header, NUL


if __name__ == '__main__':
    unittest.main()
