#!/usr/bin/env python3
"""Chinese names of the instances (memorial dungeons).

  instances.py write ROOT    ROOT holds the translated scripts and db/, both in GBK

The scripts find an instance by the name in db/re/instance_db.yml, so the database and every script
must change together. i18n.py leaves these names alone; this step renames both from
data/instance_zh.json. A name without a translation stays English on both sides.
"""
import json, re, sys
from pathlib import Path

NAMES = json.loads((Path(__file__).with_name('data') / 'instance_zh.json').read_text(encoding='utf-8'))


def main(root):
    zh = {k.encode(): v.encode('gbk') for k, v in NAMES.items()}
    literal = re.compile(b'"(' + b'|'.join(re.escape(k) for k in sorted(zh, key=len, reverse=True)) + b')"')
    hits = 0
    for path in sorted(Path(root, 'npc').rglob('*.txt')):
        raw = path.read_bytes()
        new, n = literal.subn(lambda m: b'"' + zh[m[1]] + b'"', raw)
        if n:
            path.write_bytes(new)
            hits += n
    db = Path(root, 'db/re/instance_db.yml')
    raw = db.read_bytes()
    entry = re.compile(rb'^(    Name: )"?(.+?)"?(\r?)$', re.M)
    missing = [m[2].decode() for m in entry.finditer(raw) if m[2] not in zh]
    db.write_bytes(entry.sub(lambda m: m[1] + b'"' + zh[m[2]] + b'"' + m[3] if m[2] in zh else m[0], raw))
    print(f'instances: {hits} uses renamed' + (f', no Chinese name for {missing}' if missing else ''))


if __name__ == '__main__':
    if len(sys.argv) != 3 or sys.argv[1] != 'write':
        sys.exit(__doc__)
    main(sys.argv[2])
