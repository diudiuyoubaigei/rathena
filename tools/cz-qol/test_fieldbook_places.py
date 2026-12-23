#!/usr/bin/env python3
"""Offline fieldbook map picker contracts and synthetic history; not a script VM."""
from pathlib import Path
import re
import unittest


SOURCE = (Path(__file__).resolve().parents[2] / 'npc/custom/cz/cz_fieldbook.txt').read_text(encoding='utf-8')
BOOK = re.sub(r'//.*', '', SOURCE).split('function\tscript\tF_CzFieldBook\t{')[1].split('L_Drops:')[0]
SNAPSHOT, DIALOG = BOOK.split('while (1) {')
PICKER, DETAIL = DIALOG.split('L_Maps:')[1].split('.@id = .@ids[.@pick];')
TAIL = re.search(r'\.@tail\$ = \.@mode == 6 \? "([^"]+)" : "([^"]+)";', PICKER).groups()


def grouped(slots, progress):
    """Newest local encounters per map, with a tiny fake set of existing species."""
    places = {}
    window = (slots.get(i, (0, '')) for i in range(12))
    for order, key in sorted(window, key=lambda row: -row[0]):
        pair = re.fullmatch(r'([1-9][0-9]{0,4}):([a-zA-Z0-9_@#-]{1,11})', key)
        if order < 4 or not order & 3 or not pair:
            continue
        mob = int(pair[1])
        if mob not in (1002, 1007, 1010, 65535) or not progress.get(mob):
            continue
        places.setdefault(pair[2], {}).setdefault(mob, order & 3)
    return [(place, list(mobs.items())) for place, mobs in places.items()]


class FieldbookPlaces(unittest.TestCase):
    def ordered(self, text, *tokens):
        pos = 0
        for token in tokens:
            pos = text.index(token, pos) + len(token)

    def test_append_only_and_shared_detail(self):
        self.assertIn('.@mode = select("最近记录与掉落:从近期记录反查掉落来源:按怪物编号翻旧记录:离开:我的研究目标:按地图翻足迹:找未收录卡片");', DIALOG)
        self.ordered(DIALOG, 'if (.@mode == 4)', 'return;', 'if (.@mode == 5)', 'if (.@mode == 3)',
                     '.@query$ = "";', 'if (.@mode == 2)', 'input(.@query$', 'L_Maps:', 'if (.@mode == 6)')
        self.ordered(DETAIL, '.@progress$ = callfunc("F_CzFBProgress", .@id);', 'if (.@progress$ == "")',
                     'continue;', 'MOB_LV', '.@places$[.@i]', '普通掉落参考', 'callsub(L_Drops, .@id, "")',
                     'if (.@id == cz_fb_target) continue;', 'if (select("返回图鉴:" + .@choice$) == 2)',
                     'cz_fb_target = .@id;')
        self.assertEqual(BOOK.count('callsub(L_Drops,'), 2)

    def test_bounded_validated_snapshot(self):
        self.ordered(SNAPSHOT, 'copyarray .@order[0], cz_fb_order[0], 12;', '.@latest = max(.@order);',
                     'if (.@latest < 4) break;', '.@s = inarray(.@order, .@latest);', '.@order[.@s] = 0;',
                     'if (!(.@latest & 3)) continue;', '.@key$ = cz_fb_key$[.@s];',
                     'getstrlen(.@key$) > 17 || inarray(.@keys$, .@key$) >= 0', 'explode .@pair$, .@key$, ":";',
                     'getstrlen(.@pair$[0]) > 5', '.@id = atoi(.@pair$[0]);',
                     '.@place$ = callfunc("F_CzFBPlace", .@key$, .@id);',
                     'if (.@place$ == "" || callfunc("F_CzFBProgress", .@id) == "") continue;',
                     '.@keys$[.@n] = .@key$;', '.@area = inarray(.@maps$, .@pair$[1]);', 'if (.@area < 0)',
                     '.@area = .@areas;', '.@maps$[.@area] = .@pair$[1];', '.@titles$[.@area] = .@place$;',
                     '.@areas++;', '.@group[.@n] = .@area;', '.@count[.@area]++;', '.@mob[.@n] = .@id;',
                     '.@kind[.@n] = .@latest & 3;', '.@n++;')

    def test_stays_local_except_original_explicit_target_writes(self):
        code = re.sub(r'"[^"]*"', '""', BOOK)
        names = re.findall(r'[a-zA-Z_@#$][\w$]*', re.sub(r'\.@\w+\$?', '', code))
        self.assertEqual(set(names), set('''if else break while continue return for goto setarray copyarray
            getarraysize max inarray explode getstrlen atoi callfunc callsub mes next select input clear
            getmonsterinfo MOB_NAME MOB_LV MOB_MAXHP replacestr L_Maps L_Drops
            cz_fb_order cz_fb_key$ cz_fb_seen cz_fb_killed cz_fb_target'''.split()))
        self.assertEqual(set(re.findall(r'callfunc\("(\w+)"', BOOK)), {'F_CzFBPlace', 'F_CzFBProgress'})
        self.assertEqual(re.findall(r'(?:copyarray|setarray|explode)\s+([.@#$\w]+)', code),
                         ['.@how$', '.@order', '.@pair$'])
        self.assertEqual(re.findall(r'(cz_fb_\w+\$?)(?:\[[^\]]+\])?\s*([+|&-]?=(?!=)[^;]*|\+\+|--);', code),
                         [('cz_fb_target', '= 0'), ('cz_fb_target', '= .@id')])

    def test_back_reselect_and_local_not_global_species_filter(self):
        self.ordered(PICKER, 'if (!.@areas)', '还没有可翻看的地图', 'next;', 'continue;', '.@menu$ = "";',
                     '.@i < .@areas;', '.@titles$[.@i]', '.@count[.@i]',
                     '.@where = select(.@menu$ + "返回图鉴") - 1;',
                     'if (.@where < 0 || .@where >= .@areas) continue;', '.@titles$[.@where]',
                     '.@menu$ = "";', '.@brief$ = "";', '.@m = 0;', '.@i < .@n;', '.@id = .@mob[.@i];',
                     'if (.@mode == 6)', 'if (.@group[.@i] != .@where) continue;', '.@how$[.@kind[.@i]]',
                     '} else if (inarray(.@mob, .@id) != .@i)', 'if (.@query$ != "")',
                     '.@ids[.@m] = .@id;', '.@m++;', 'if (!.@m)', 'next;', 'continue;',
                     '.@pick = select(.@menu$ + .@tail$) - 1;', 'if (.@mode == 6 && .@pick == .@m) goto L_Maps;',
                     'if (.@pick < 0 || .@pick >= .@m)', 'continue;')
        self.assertEqual(TAIL, ('重选地图:返回图鉴', '返回'))

    def test_sparse_history_same_mob_multiple_places_and_duplicate(self):
        slots = {0: (5, '1002:prt_fild08'), 1: (10, '1007:prt_fild08'), 3: (17, '1002:old-map'),
                 4: (15, '1002:prt_fild08'), 11: (2**35 + 2, '65535:00001#00002'),
                 12: (2**36 + 3, '1002:outside')}
        self.assertEqual(grouped(slots, {1002: 3, 1007: 3, 65535: 2}),
                         [('00001#00002', [(65535, 2)]), ('old-map', [(1002, 1)]),
                          ('prt_fild08', [(1002, 3), (1007, 2)])])

    def test_invalid_or_empty_does_not_expose_unlearned_mobs(self):
        self.assertEqual(grouped({}, {}), [])
        for key in ('', '1002', '1002:', ':map', '1002:x:y', '01002:map', '1002x:map', '-1:map',
                    '65536:map', '9' * 100 + ':map', '1002:' + 'x' * 12, '1002:a b', '1002:a\nb',
                    '9999:removed', '1010:unknown'):
            slots = {0: (21, key), 1: (3, '1002:no_seq'), 2: (16, '1002:no_kind'), 3: (-1, '1002:neg')}
            self.assertEqual(grouped(slots, {1002: 1, 9999: 3}), [], key)
            slots[11] = (5, '1002:a_@-1')
            self.assertEqual(grouped(slots, {1002: 1, 9999: 3}), [('a_@-1', [(1002, 1)])], key)

    def test_menu_byte_budgets_and_stable_indices(self):
        self.assertEqual(SOURCE.encode('gbk').decode('gbk'), SOURCE)
        self.assertIn('.@menu$ += (.@i + 1) + ". " + .@maps$[.@i] + ":";', PICKER)
        self.ordered(PICKER, '.@menu$ += replacestr(getmonsterinfo(.@id, MOB_NAME), ":", "：") + " #" + .@id + ":";',
                     '.@brief$ += "#" + .@id + ":";', 'if (getstrlen(.@menu$ + .@tail$) >= 255)',
                     '.@menu$ = .@brief$;', 'select(.@menu$ + .@tail$)')
        self.ordered(DETAIL, 'replacestr(getmonsterinfo(.@id, MOB_NAME), ":", "：")',
                     'getstrlen("返回图鉴:" + .@choice$) >= 255', '.@choice$ = "追踪怪物 #" + .@id;')
        maps = ''.join(f'{i}. {i:011}:' for i in range(1, 13)) + '返回图鉴'
        for enc in ('gbk', 'utf-8'):
            for menu in [maps, *re.findall(r'select\("([^"]+)"\)', BOOK)]:
                self.assertLess(len(menu.encode(enc)), 255)
            for count in range(1, 13):
                ids = [str(65535 - i) for i in range(count)]
                brief = ''.join('#' + mob + ':' for mob in ids)
                for name in ('波:利', ':' * 24, '很长的怪物名' * 50):
                    full = ''.join(name.replace(':', '：') + ' #' + mob + ':' for mob in ids)
                    for tail in TAIL:
                        menu = (brief if len((full + tail).encode(enc)) >= 255 else full) + tail
                        self.assertLess(len(menu.encode(enc)), 255)
                        options = menu.split(':')
                        self.assertEqual([s.rsplit('#', 1)[-1] for s in options[:count]], ids)
                        self.assertEqual(options[count:], tail.split(':'))


if __name__ == '__main__':
    unittest.main()
