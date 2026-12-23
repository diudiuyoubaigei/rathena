#!/usr/bin/env python3
"""Offline @cztrail source contracts and synthetic records; not a script VM or gameplay test."""
from pathlib import Path
import re
import unittest


CZ = Path(__file__).resolve().parents[2] / 'npc/custom/cz'
SOURCE = (CZ / 'cz_fieldbook.txt').read_text(encoding='utf-8')
INIT, REST = re.sub(r'//.*', '', SOURCE).split('OnInit:')[1].split('OnTrail:')
TRAIL, ORIGINAL = REST.split('OnObserve:')
MAP_FUNC = (CZ / 'cz_adventure.txt').read_text(encoding='utf-8').split('F_CzMapName\t{')[1].split('\n}')[0]
PLACES = dict(re.findall(r'if \(\.@m\$ == "([^"]+)"\) return "([^"]+)";', MAP_FUNC))
KINDS = re.findall(r'"([^"]+)"', TRAIL.split('setarray .@how$[1],')[1].split(';')[0])
MOBS = {1002: '波利', 1007: '绿绵虫'}


def function(name):
    return ORIGINAL.split('function\tscript\t' + name + '\t{')[1].split('\n}')[0]


PROGRESS = function('F_CzFBProgress')
PLACE = function('F_CzFBPlace')
TARGET = function('F_CzFBTarget')
BOOK = function('F_CzFieldBook')


def recent(slots):
    """Independent expected rows for sparse (order, key) fixtures, with a tiny fake mob DB."""
    rows, used = [], set()
    window = [slots.get(i, (0, '')) for i in range(12)]
    for order, key in sorted(window, key=lambda pair: -pair[0]):
        kind = order & 3
        if order < 4 or not kind or key in used:
            continue
        pair = re.fullmatch(r'([1-9][0-9]{0,4}):([a-zA-Z0-9_@#-]{1,11})', key)
        if not pair or int(pair[1]) not in MOBS:
            continue
        used.add(key)
        rows.append((MOBS[int(pair[1])], int(pair[1]), KINDS[kind - 1], PLACES.get(pair[2], pair[2])))
    return rows[:3]


def target_status(target, pages, slots):
    """Expected study state from the character's two bits, independent of local encounter kinds."""
    if target == 0:
        return 'none', None
    if target not in MOBS:
        return 'invalid', None
    page, index = divmod(target, 31)
    flags = pages.get(page, 0) >> (index * 2) & 3
    if not flags:
        return 'invalid', None
    matches = [(order, key) for i, (order, key) in slots.items()
               if 0 <= i < 12 and order >= 4 and order & 3
               and re.fullmatch(fr'{target}:[a-zA-Z0-9_@#-]{{1,11}}', key)]
    place = max(matches)[1].split(':')[1] if matches else None
    return ('', 'need_kill', 'need_observe', 'complete')[flags], place


class FieldbookTrail(unittest.TestCase):
    def test_immediate_self_only_and_no_arguments(self):
        self.assertEqual(INIT.count('bindatcmd "cztrail", strnpcinfo(3) + "::OnTrail", 0, 100;'), 1)
        self.assertIn('bindatcmd "observe", strnpcinfo(3) + "::OnObserve", 0, 100;', INIT)
        self.assertRegex(TRAIL, r'^\s*if \(charat\(\.@atcmd_command\$, 0\) != "@"\) end;\s*'
                         r'if \(\.@atcmd_numparameters\) \{\s*dispbottom "[^"\n]*@cztrail。";\s*end;\s*\}\s*'
                         r'\.@seen = cz_fb_seen')
        self.assertNotIn('atcmd_parameters', TRAIL)
        self.assertTrue(TRAIL.rstrip().endswith('end;'))

    def test_read_only_local_work_and_private_output(self):
        code = re.sub(r'"[^"]*"', '""', TRAIL)
        writes = re.findall(r'([.@#$]*\w+\$?)(?:\[[^\]]+\])?\s*(?:[-+*/|&]?=(?!=)|\+\+|--)', code)
        self.assertTrue(writes and all(name.startswith('.@') for name in writes), writes)
        self.assertEqual(re.findall(r'(?:copyarray|setarray|explode)\s+([.@#$\w]+)', code),
                         ['.@how$', '.@order', '.@pair$'])
        self.assertEqual(re.findall(r'callfunc\("(\w+)"', TRAIL), ['F_CzMapName'])
        # Allow only these non-local names: no sampling, writes, rewards, targeting or dialog.
        names = re.findall(r'[a-zA-Z_@#$][\w$]*', re.sub(r'\.@\w+\$?', '', code))
        self.assertEqual(set(names), set('''if else end while for break continue dispbottom charat
            cz_fb_seen cz_fb_killed cz_fb_order cz_fb_key$ setarray copyarray getarraysize max inarray
            countstr explode getstrlen atoi getmonsterinfo MOB_ID MOB_NAME strpos callfunc'''.split()))
        for output in re.findall(r'dispbottom ([^;]+);', code):
            self.assertNotIn(',', re.sub(r'\([^()]*\)', '', output))  # no target argument

    def test_totals_empty_old_and_full_book_link(self):
        self.assertIn('.@seen = cz_fb_seen < 0 ? 0 : cz_fb_seen;', TRAIL)
        self.assertIn('.@killed = cz_fb_killed < 0 ? 0 : cz_fb_killed;', TRAIL)
        self.assertIn('本角色累计目击 " + .@seen + " 种，击杀 " + .@killed + " 种。', TRAIL)
        self.assertRegex(TRAIL, r'if \(!\.@shown\) \{\s*if \(\.@seen \|\| \.@killed\)\s*'
                         r'dispbottom "[^"\n]*按怪物编号[^"\n]+";\s*else\s*dispbottom "[^"\n]*@observe')
        last = TRAIL.rsplit('dispbottom ', 1)[1]
        for text in ('普隆德拉 166,189', '卡片图鉴管理员', '怪物图鉴', '最近 12 组', '反查掉落'):
            self.assertIn(text, last)
        album = (CZ / 'cz_services.txt').read_text(encoding='utf-8')
        self.assertIn('prontera,166,189,4\tscript\t卡片图鉴管理员::cz_album', album)
        self.assertIn('callfunc "F_CzFieldBook";', album)
        self.assertIn('最近记录与掉落:从近期记录反查掉落来源:按怪物编号翻旧记录', ORIGINAL)
        self.assertEqual(recent({}), [])
        self.assertEqual(recent({0: (0, '1002:old'), 1: (5, '')}), [])

    def test_bounded_selection_and_validation_order(self):
        self.assertIn('cz_fb_order[.@slot] = (.@seq << 2) | .@old | .@kind;', ORIGINAL)
        self.assertEqual(KINDS, ['目击', '击杀', '目击和击杀'])
        steps = [
            'copyarray .@order[0], cz_fb_order[0], 12;', 'while (.@shown < 3 && getarraysize(.@order))',
            '.@latest = max(.@order);', 'if (.@latest < 4) break;', '.@s = inarray(.@order, .@latest);',
            'if (.@s < 0) break;', '.@order[.@s] = 0;', '.@kind = .@latest & 3;', 'if (!.@kind) continue;',
            '.@key$ = cz_fb_key$[.@s];', 'if (countstr(.@key$, ":") != 1) continue;',
            'explode .@pair$, .@key$, ":";', 'if (getstrlen(.@pair$[0]) > 5) continue;',
            '.@id = atoi(.@pair$[0]);', 'if (.@id <= 0 || .@id > 65535 || .@pair$[0] != "" + .@id) continue;',
            'if (getmonsterinfo(.@id, MOB_ID) != .@id) continue;', '.@map$ = .@pair$[1];',
            '.@len = getstrlen(.@map$);', 'if (!.@len || .@len > 11) continue;',
            'charat(.@map$, .@j)) < 0) break;', 'if (.@j < .@len) continue;',
            'if (inarray(.@keys$, .@key$) >= 0) continue;', '.@keys$[.@shown] = .@key$;',
            'dispbottom "[足迹] " + getmonsterinfo(.@id, MOB_NAME) + " #" + .@id',
            '.@how$[.@kind] + "：" + callfunc("F_CzMapName", .@map$);', '.@shown++;',
        ]
        positions = [TRAIL.index(step) for step in steps]
        self.assertEqual(positions, sorted(positions))

    def test_newest_three_by_group_not_species_or_slot(self):
        slots = {0: (9, '1007:old'), 1: (18, '1002:prt_fild08'), 2: (21, '1002:00001#00002'),
                 5: (13, '1002:prt_fild08'), 11: (2**35 + 3, '1007:old_map'), 12: (2**36 + 3, '1002:outside')}
        self.assertEqual(recent(slots), [('绿绵虫', 1007, '目击和击杀', 'old_map'),
                                         ('波利', 1002, '目击', '00001#00002'),
                                         ('波利', 1002, '击杀', '普隆德拉郊外原野八')])
        self.assertEqual(recent({0: (5, '1002:test')}), [('波利', 1002, '目击', 'test')])

    def test_corrupt_slots_do_not_hide_older_valid_groups(self):
        for bad in ('', '1002', '1002:', ':map', '1002:map:x', '1002x:map', '-1:map', '01002:map',
                    '9999:map', '66538:map', '9' * 100 + ':map', '1002:' + 'x' * 12, '1002:a\nb'):
            slots = {0: (23, '1002:first'), 1: (18, bad), 2: (12, '1007:zero'), 3: (9, '1002:last'),
                     4: (-1, '1002:negative'), 5: (3, '1002:no_seq'), 6: (5, '1002:last')}
            self.assertEqual([row[-1] for row in recent(slots)], ['first', 'last'], bad)

    def test_target_reads_only_character_progress_and_history(self):
        self.assertEqual(TRAIL.count('callfunc "F_CzFBTarget";'), 1)
        helpers = TARGET + PROGRESS + PLACE
        self.assertEqual(re.findall(r'callfunc\("(\w+)"', helpers),
                         ['F_CzFBProgress', 'F_CzFBPlace', 'F_CzMapName'])
        code = re.sub(r'"[^"]*"', '""', helpers)
        writes = re.findall(r'([.@#$]*\w+\$?)(?:\[[^\]]+\])?\s*(?:[-+*/|&]?=(?!=)|\+\+|--)', code)
        self.assertTrue(writes and all(name.startswith('.@') for name in writes), writes)
        self.assertEqual(re.findall(r'explode\s+([.@#$\w]+)', code), ['.@pair$'])
        names = re.findall(r'[a-zA-Z_@#$][\w$]*', re.sub(r'\.@\w+\$?', '', code))
        self.assertEqual(set(names), set('''if else return for continue dispbottom callfunc getarg
            getmonsterinfo MOB_ID MOB_NAME countstr explode getstrlen strpos charat
            cz_fb_target cz_fb_bits cz_fb_order cz_fb_key$'''.split()))
        for output in re.findall(r'dispbottom ([^;]+);', code):
            self.assertNotIn(',', re.sub(r'\([^()]*\)', '', output))
        self.assertIn('if (.@id <= 0 || .@id > 65535) return "";', PROGRESS)
        self.assertIn('(.@id % 31) * 2', PROGRESS)
        self.assertIn('.@flags = (cz_fb_bits[.@id / 31] >> ((.@id % 31) * 2)) & 3;', PROGRESS)
        self.assertIn('if (!.@flags || getmonsterinfo(.@id, MOB_ID) != .@id) return "";', PROGRESS)
        self.assertIn('if (.@flags == 1) return "1/2，已目击，还需亲手击杀。";', PROGRESS)
        self.assertIn('if (.@flags == 2) return "1/2，已亲手击杀，还需靠近后输入 @observe 目击。";', PROGRESS)
        self.assertIn('2/2，已目击并亲手击杀，研究完成', PROGRESS)
        self.assertIn('尚未追踪', TARGET)
        self.assertIn('原目标资料已失效', TARGET)
        self.assertIn('最近 12 组没有保留地点，研究进度仍在', TARGET)
        self.assertIn('.@i < 12;', TARGET)
        self.assertIn('.@order < 4 || !(.@order & 3) || .@order <= .@latest', TARGET)
        self.assertIn('callfunc("F_CzFBPlace", cz_fb_key$[.@i], .@id)', TARGET)
        self.assertIn('if (.@pair$[0] != "" + getarg(1)) return "";', PLACE)
        self.assertIn('if (!.@len || .@len > 11) return "";', PLACE)
        self.assertIn('charat(.@map$, .@j)) < 0) return "";', PLACE)

    def test_all_three_detail_routes_and_explicit_target_actions(self):
        self.assertIn('最近记录与掉落:从近期记录反查掉落来源:按怪物编号翻旧记录:离开:我的研究目标', BOOK)
        self.assertIn('if (.@mode == 4)\n\t\t\treturn;', BOOK)
        self.assertIn('查看目标足迹与掉落:返回图鉴另选目标:取消追踪', BOOK)
        self.assertRegex(BOOK, r'if \(\.@action == 3\) \{\s*cz_fb_target = 0;')
        self.assertRegex(BOOK, r'if \(select\("返回图鉴:" \+ \.@choice\$\) == 2\) \{\s*cz_fb_target = \.@id;')
        self.assertEqual(re.findall(r'cz_fb_target\s*=(?!=)\s*([^;]+);', ORIGINAL), ['0', '.@id'])
        self.assertIn('更换研究目标为', BOOK)
        self.assertIn('设为研究目标：', BOOK)
        steps = ['if (.@mode == 5)', '.@id = cz_fb_target;', 'input(.@id, 0, 65535)',
                 'callsub(L_Drops, .@id, .@query$)', '.@id = .@ids[.@pick];',
                 '.@progress$ = callfunc("F_CzFBProgress", .@id);',
                 'if (.@progress$ == "") {', '足迹已翻页', '.@places$[.@i]',
                 'callsub(L_Drops, .@id, "")', 'if (.@id == cz_fb_target) continue;',
                 'cz_fb_target = .@id;']
        positions = [BOOK.index(step) for step in steps]
        self.assertEqual(positions, sorted(positions))
        self.assertNotRegex(BOOK, r'\b(?:getitem|delitem|Zeny|warp|killmonster|getareaunits|rand|bonus|attachrid)\b')

    def test_target_outside_top_three_and_after_eviction(self):
        page, index = divmod(1002, 31)
        slots = {0: (9, '1002:old'), 1: (18, '1002:prt_fild08'), 2: (25, '1007:first'),
                 3: (33, '1007:second'), 4: (37, '1007:third'), 5: (45, '1002:bad:map'),
                 6: (49, '01002:wrong'), 7: (52, '1002:no_kind'), 12: (57, '1002:outside')}
        self.assertNotIn(1002, [row[1] for row in recent(slots)])
        gone = {i: (4 * i + 5, f'1007:map{i}') for i in range(12)}
        for flags, status in [(1, 'need_kill'), (2, 'need_observe'), (3, 'complete')]:
            pages = {page: (flags << (index * 2)) | (3 << (index * 2 + 2))}
            self.assertEqual(target_status(1002, pages, slots), (status, 'prt_fild08'))
            self.assertEqual(target_status(1002, pages, gone), (status, None))
        self.assertEqual(target_status(0, {}, slots), ('none', None))
        for target in (-1, 1002, 9999, 65536):
            self.assertEqual(target_status(target, {}, slots), ('invalid', None))

    def test_gbk_and_chat_packet_budget(self):
        self.assertEqual(SOURCE.encode('gbk').decode('gbk'), SOURCE)
        self.assertIn('return .@m$;', MAP_FUNC)
        place = max(11, *(len(s.encode('gbk')) for s in PLACES.values()))
        kind = max(len(s.encode('gbk')) for s in KINDS)
        for line in re.findall(r'dispbottom ([^;]+);', TRAIL):
            fixed = ''.join(re.findall(r'"([^"]*)"', line))
            # Even budgeting both 64-bit totals, NAME_LENGTH, ID, kind and map on each line.
            self.assertLessEqual(len(fixed.encode('gbk')) + 2 * 20 + 24 + 5 + kind + place, 256 - 12 - 1)
        progress = max(len(s.encode('gbk')) for s in re.findall(r'return "([^"]+)";', PROGRESS))
        for line in re.findall(r'dispbottom ([^;]+);', TARGET):
            fixed = ''.join(re.findall(r'"([^"]*)"', line))
            self.assertLessEqual(len(fixed.encode('gbk')) + 24 + 5 + progress + place + 15, 256 - 12 - 1)


if __name__ == '__main__':
    unittest.main()
