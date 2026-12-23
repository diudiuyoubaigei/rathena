"""副本名在数据库和脚本里必须一起改：每个副本都要有唯一的中文名，长度放得进数据包。"""
import json
import re
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
NAMES = json.loads((ROOT / 'tools/cz-i18n/data/instance_zh.json').read_text(encoding='utf-8'))


class InstanceNames(unittest.TestCase):
    def test_every_instance_has_one_chinese_name(self):
        db = (ROOT / 'db/re/instance_db.yml').read_text(encoding='utf-8')
        names = re.findall(r'^    Name: "?(.+?)"?$', db, re.M)
        self.assertGreater(len(names), 70)
        self.assertEqual([n for n in names if n not in NAMES], [])
        self.assertEqual(len(set(NAMES.values())), len(NAMES))
        self.assertEqual([z for z in NAMES.values() if len(z.encode('gbk')) > 60], [])

    def test_names_are_renamed_after_translation(self):
        steps = (ROOT / 'tools/cz-i18n/apply_all.sh').read_text(encoding='utf-8')
        self.assertLess(steps.index('i18n.py apply'), steps.index('instances.py write'))


if __name__ == '__main__':
    unittest.main()
