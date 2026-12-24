#!/usr/bin/env python3
"""Hired mercenaries: the class ids, prices and menus that three files must agree on."""
import importlib.util
import re
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
SCRIPT = (ROOT / 'npc/custom/cz/cz_companions.txt').read_text(encoding='utf-8')
RULES = (ROOT / 'src/map/cz_mercenary.hpp').read_text(encoding='utf-8')
CORE = (ROOT / 'src/map/cz_mercenary.inc').read_text(encoding='utf-8')

spec = importlib.util.spec_from_file_location('make_imports', ROOT / 'tools/cz-qol/make_imports.py')
imports = importlib.util.module_from_spec(spec)
spec.loader.exec_module(imports)


def body(name):
    return re.search(r'^function\tscript\t' + name + r'\t\{(.*?)^\}', SCRIPT, re.M | re.S)[1]


def words(source, var):
    return re.findall(r'"([^"]*)"', re.search(r'setarray \.@' + var + r'\$\[1\],(.*?);', source, re.S)[1])


class Mercenary(unittest.TestCase):
    def test_names_match_the_database(self):
        self.assertIn('30000 + role * 10 + grade', RULES)
        names = body('F_CzMercName')
        self.assertEqual(words(names, 'role'), [label for label, _ in imports.CITY_ROLES.values()])
        self.assertEqual(words(names, 'grade'), list(imports.CITY_GRADES.values()))
        for label, _ in imports.CITY_ROLES.values():
            for grade in imports.CITY_GRADES.values():
                self.assertLess(len((grade + label).encode('gbk')), 24)

    def test_prices(self):
        rates = [int(n) for n in re.search(r'setarray \.@rate\[1\], ([^;]+);', body('F_CzMercPrice'))[1].split(',')]
        self.assertIn('max(200, BaseLevel * .@rate[getarg(0)]) * (getarg(1) == 60 ? 9 : 5) / 50 * 10', body('F_CzMercPrice'))
        price = lambda level, grade, minutes: max(200, level * rates[grade - 1]) * (9 if minutes == 60 else 5) // 50 * 10
        for level in (1, 60, 99, 200, 275):
            for grade in (1, 2, 3):
                half, full = price(level, grade, 30), price(level, grade, 60)
                self.assertGreater(half, 0)
                self.assertGreater(full, half)
                self.assertLessEqual(full, half * 2)
        self.assertLess(price(275, 3, 60), 100000)

    def test_what_the_menu_promises(self):
        notes = words(SCRIPT, 'note')
        self.assertEqual(len(notes), 9)
        for grade in (1, 2, 3):
            self.assertIn(f'{3 + 3 * grade}%', notes[grade - 1])
            self.assertIn(f'{15 + 10 * grade}%', notes[2 + grade])
            self.assertIn(f'{8 if grade == 3 else 1 + 2 * grade} 只', notes[2 + grade])
        self.assertIn('max_hp * (3 + 3 * grade) / 100', RULES)
        self.assertIn('damage / 100 * (15 + 10 * grade)', RULES)
        self.assertIn('(n == 3 ? 8 : 1 + 2 * n)', CORE)

    def test_every_notice_has_a_label(self):
        labels = set(re.findall(r'"(On[A-Z]\w+)"', CORE))
        self.assertEqual(len(labels), 5)
        for label in labels:
            self.assertRegex(SCRIPT, r'(?m)^' + label + ':$')

    def test_power_curve_only_rises(self):
        steps = [tuple(map(int, s)) for s in re.findall(r'\{(\d+), (\d+)\}', RULES)]
        self.assertGreater(len(steps), 10)
        for low, high in zip(steps, steps[1:]):
            self.assertLess(low[0], high[0])
            self.assertLess(low[1], high[1])


if __name__ == '__main__':
    unittest.main()
