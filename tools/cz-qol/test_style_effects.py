#!/usr/bin/env python3
"""Offline contract checks for the mirror's private, one-shot effects."""
import re
import unittest
from pathlib import Path


ROOT = Path(__file__).resolve().parents[2]
BUILD = '.ro-mobile-build/touch-src/src/DB/Effects'
# Next to the main checkout; a worktree sits a few directories deeper.
CLIENT = next((p / BUILD for p in ROOT.parents if (p / BUILD).is_dir()), ROOT.parent / BUILD)
SOURCE = (ROOT / 'npc/custom/cz/cz_style.txt').read_text(encoding='utf-8')
EFFECTS = (
    ('花叶', 'EF_FLOWERLEAF', 699, 'STR', 'flower_leaf'),
    ('飞翼爱心', 'EF_VALLENTINE', 363, 'SPR', 'vallentine'),
    ('礼花', 'EF_ITEMPOKJUK', 508, 'STR', 'itempokjuk'),
)


def uncomment(text):
    return re.sub(r'/\*.*?\*/|//[^\n]*', '', text, flags=re.S)


def server_ids():
    header = uncomment((ROOT / 'src/map/script.hpp').read_text(encoding='utf-8'))
    enum = header.split('enum e_special_effects {', 1)[1].split('};', 1)[0]
    ids = {}
    number = -1
    for entry in enum.split(','):
        name, assigned, value = entry.partition('=')
        number = int(value) if assigned else number + 1
        ids[name.strip()] = number
    return ids


class MirrorEffects(unittest.TestCase):
    def test_menu_cancel_recheck_and_private_dispatch(self):
        self.assertEqual(SOURCE.encode('gbk').decode('gbk'), SOURCE)
        npc = uncomment(SOURCE)
        before, rest = npc.split('if (.@pick == 5) {', 1)
        menu = before.split('.@pick = select("', 1)[1].split('");', 1)[0]
        self.assertEqual(menu.split(':'), [
            '记下当前穿戴', '试穿记下的款式', '试染发色', '试染衣色',
            '试放光效（仅自己可见）', '找正式造型师', '我的搭配', '离开',
        ])
        self.assertRegex(before, r'if \(!callsub\(S_Ready\)\) \{\s*mes "[^"]*";\s*close;\s*\}\s*$')
        branch = rest.split('}', 1)[0]
        self.assertIn('播放一次', branch)
        self.assertIn('仅自己可见', branch)
        labels = ':'.join(['取消'] + [row[0] for row in EFFECTS])
        # Allow only dialogue and this short control flow: no charges, state writes or extra sends.
        code = re.sub(r'mes "[^"\n]*";', '', branch)
        statements = [line.strip() for line in code.splitlines() if line.strip()]
        expected = [f'.@fx = select("{labels}");', f'if (.@fx < 2 || .@fx > {len(EFFECTS) + 1}) close;',
                    'close2;', 'if (!callsub(S_Ready)) end;']
        for index, (_, name, *_) in enumerate(EFFECTS, 2):
            prefix = '' if index == 2 else 'else '
            expected.append(f'{prefix}if (.@fx == {index}) specialeffect2 {name}, SELF;')
        self.assertEqual(statements, expected + ['end;'])
        self.assertEqual(npc.count('specialeffect2'), len(EFFECTS))
        self.assertNotRegex(npc, r'\b(?:hateffect|specialeffect|removespecialeffect2?)\b')

    def test_server_exports_and_target(self):
        exports = uncomment((ROOT / 'src/map/script_constants.hpp').read_text(encoding='utf-8'))
        for name in ['SELF'] + [row[1] for row in EFFECTS]:
            self.assertIn(f'export_constant({name});', exports)
        engine = (ROOT / 'src/map/script.cpp').read_text(encoding='utf-8')
        builtin = engine.split('BUILDIN_FUNC(specialeffect2)', 1)[1].split('\n}', 1)[0]
        self.assertIn('(send_target)script_getnum(st,3)', builtin)
        self.assertIn('clif_specialeffect(sd, type, target);', builtin)

    def test_client_playback_matches_server_ids(self):
        ids = server_ids()
        constants = uncomment((CLIENT / 'EffectConst.js').read_text(encoding='utf-8'))
        table = uncomment((CLIENT / 'EffectTable.js').read_text(encoding='utf-8'))
        for _, name, number, kind, filename in EFFECTS:
            with self.subTest(effect=name):
                self.assertEqual(ids[name], number)
                self.assertEqual(re.findall(rf'(?m)^\s*{name}:\s*(\d+),', constants), [str(number)])
                # These IDs each have one simple attached visual, optionally with sound, never a loop.
                rows = re.findall(rf'(?m)^\s*{number}:\s*\[\s*\{{([^{{}}]*)\}}\s*\]', table)
                self.assertEqual(len(rows), 1)
                props = dict(field.strip().split(':', 1) for field in rows[0].split(',') if field.strip())
                props.pop('wav', None)
                self.assertEqual({k: v.strip() for k, v in props.items()},
                                 {'type': repr(kind), 'file': repr(filename), 'attachedEntity': 'true'})


if __name__ == '__main__':
    unittest.main()
