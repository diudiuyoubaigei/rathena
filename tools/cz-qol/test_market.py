"""托管柜台：脚本与服务器程序对得上的几处约定。买卖过程用机器人在测试服上验收。"""

from pathlib import Path
import re
import unittest


ROOT = Path(__file__).resolve().parents[2]


def read(path):
    return (ROOT / path).read_text(encoding='utf-8')


DESK = read('npc/custom/cz/cz_market_desk.txt')
SERVICES = read('npc/custom/cz/cz_services.txt')
WIRE = read('src/common/cz_market_desk.hpp')
MAP = ''.join(read(f'src/map/cz_market_{part}.inc') for part in ('goods', 'desk', 'payout'))


class Market(unittest.TestCase):
    def test_text_fits_the_client(self):
        for text in re.findall(r'"((?:[^"\\]|\\.)*)"', DESK):
            self.assertLessEqual(len(text.encode('gbk')), 250, text)

    def test_page_rows_match_the_server(self):
        rows = int(re.search(r'\bpage_size = (\d+)', WIRE)[1])
        self.assertIn(f'for (.@i = 0; .@i < {rows}; .@i++) {{\n\t\tif (.@i < .@n) {{\n\t\t\t.@k = .@mk_kind', DESK)
        # 全部领取、各行、上一页、下一页、刷新、返回
        self.assertIn(f'if (.@c == {rows + 5}) {{', DESK)
        self.assertIn(f'setarray .@turn[{rows + 2}], 3, 1, 2;', DESK)

    def test_every_refusal_is_explained(self):
        codes = {int(n) for n in re.findall(r'(?:return|\? |: |= )(-\d+)\b', MAP)}
        said = {int(n) for n in re.findall(r'case (-\d+): mes|\bcase (-\d+):', DESK) for n in n if n}
        said |= {int(n) for n in re.findall(r'\.@n == (-\d+)', DESK)}
        self.assertEqual({n for n in codes if n <= -7} - said, set())

    def test_blocked_reasons_have_words(self):
        body = re.search(r'uint8 sell_block\(.*?\n}', MAP, re.S)[0]
        reasons = {int(n) for n in re.findall(r'(?:return|:) (\d+);', body)} - {0}
        words = re.search(r'setarray \.@why\$\[1\], (.*);', DESK)[1].count('", "') + 1
        self.assertEqual(reasons, set(range(1, words + 1)))

    def test_every_random_option_has_a_name(self):
        ids = {int(n) for n in re.findall(r'^  - Id: (\d+)', read('db/re/item_randomopt_db.yml'), re.M)}
        body = SERVICES[SERVICES.index('script\tF_CzOptName\t'):]
        body = body[:body.index('\n}')]
        named = {int(n) for n in re.findall(r'case (\d+): return "', body)}
        for low, high in re.findall(r'^\tif \(\.@id >= (\d+) && \.@id <= (\d+)\)', body, re.M):
            named |= set(range(int(low), int(high) + 1))
        self.assertEqual(ids - named, set())

    def test_menu_numbers_match_in_both_dialogues(self):
        # 柜台前和 @czmarket 用同一个菜单，藏起来的项也要占位
        menu = DESK[DESK.index('.@c = select((.@far ?'):]
        menu = menu[:menu.index(');\n')]
        near = re.sub(r'\(\.@far \? "[^"]*" : ("[^"]*")\)', r'\1', menu)
        far = re.sub(r'\(\.@far \? ("[^"]*") : "[^"]*"\)', r'\1', menu)
        self.assertEqual(near.count(':'), far.count(':'))
        self.assertNotIn('我要卖', far)

    def test_updates_can_run_again(self):
        update = re.sub(r'--.*', '', read('sql-files/cz_updates/20_market.sql'))
        for line in filter(str.strip, update.split(';')):
            self.assertRegex(line, r'ADD COLUMN IF NOT EXISTS|SET `amount`=`balance` WHERE `amount`=0')


if __name__ == '__main__':
    unittest.main()
