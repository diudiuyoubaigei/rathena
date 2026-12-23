#!/usr/bin/env python3
"""Call the currency 金币 everywhere: replaces "Zeny" in the shown text of the translated (GBK) NPC
scripts under npc/. Variable names, comments and texts that are still English stay as they are."""
import re, sys
from pathlib import Path

STRING = re.compile(r'"((?:[^"\\\n]|\\.)*)"')
HAN = re.compile('[\u4e00-\u9fff]')
WORD = re.compile(r'(?:(?<=[\u4e00-\u9fff]) )?(?<![A-Za-z_$@#.])zeny(?![A-Za-z_])(?: (?=[\u4e00-\u9fff]))?', re.I)
MARK = r'(?:\^[0-9a-f]{6}|[\s\d,.:~!?()：，。！？、…-])'
# A piece glued to a number or to Chinese text, such as " Zeny" or "^000000 zeny."
PIECE = re.compile(f'{MARK}+zeny{MARK}*|zeny{MARK}+', re.I)


def fix(line):
    if line.lstrip().startswith('//'):
        return line
    return STRING.sub(lambda m: '"' + WORD.sub('金币', m[1]) + '"' if HAN.search(m[1]) or PIECE.fullmatch(m[1]) else m[0], line)


def main(root):
    files = 0
    for path in sorted(Path(root, 'npc').rglob('*.txt')):
        raw = path.read_bytes()
        if b'eny' not in raw:
            continue
        try:
            new = ''.join(map(fix, raw.decode('gbk').splitlines(True))).encode('gbk')
        except UnicodeError:
            continue   # an unused script in another charset
        if new != raw:
            path.write_bytes(new)
            files += 1
    print(f'zeny: {files} scripts')


if __name__ == '__main__':
    main(sys.argv[1] if len(sys.argv) > 1 else '.')
