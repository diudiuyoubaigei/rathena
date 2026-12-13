#!/usr/bin/env python3
"""Builds the English -> Chinese name tables used as a glossary by the translator.

Monster, item and skill names come from the Pandas emulator's release (its db is translated and stored
as UTF-8: items in Name, monsters in JapaneseName, skills in Description), matched to rAthena's English
names by id. Usage:
    build_glossary.py <path to an extracted Pandas *_RE_GBK release> <output dir>
Writes mobs.json, items.json, skills.json: {"<id>": {"en": ..., "zh": ...}}, and jobs.json from the
job names in Pandas' Simplified Chinese map messages.
"""
import json, re, sys
from pathlib import Path

RA = Path(__file__).resolve().parents[2]
pandas, out = Path(sys.argv[1]), Path(sys.argv[2])
out.mkdir(parents=True, exist_ok=True)
ENTRY = re.compile(r'^\s*- Id: (\d+)\r?\n((?:\s{4,}\S.*\r?\n)+)', re.M)


def names(files, field):
    res = {}
    for f in files:
        if not f.exists():
            continue
        for i, body in ENTRY.findall(f.read_bytes().decode('utf-8', 'replace')):
            m = re.search(r'^\s+' + field + r': (.+?)\r?$', body, re.M)
            if m:
                res.setdefault(i, m.group(1).strip().strip('"').strip("'"))
    return res


def table(kind, ra_files, pd_files, en_field='Name', zh_field='Name'):
    en = names([RA / f for f in ra_files], en_field)
    zh = names([pandas / f for f in pd_files], zh_field)
    t = {i: {'en': en[i], 'zh': zh[i]} for i in en if i in zh and zh[i] != en[i] and re.search(r'[一-鿿]', zh[i])}
    (out / f'{kind}.json').write_text(json.dumps(t, ensure_ascii=False, indent=0))
    print(f'{kind}: {len(en)} rAthena entries, {len(t)} with a Chinese name')


items = ['db/re/item_db_equip.yml', 'db/re/item_db_usable.yml', 'db/re/item_db_etc.yml']
table('items', items, items)
table('mobs', ['db/re/mob_db.yml'], ['db/re/mob_db.yml'], zh_field='JapaneseName')
table('skills', ['db/re/skill_db.yml'], ['db/re/skill_db.yml'], 'Description', 'Description')


def msgs(path, enc):
    return dict(re.findall(r'^(\d+): (.*?)\r?$', path.read_bytes().decode(enc, 'replace'), re.M))


ra_msg = msgs(RA / 'conf/msg_conf/map_msg.conf', 'utf-8')
pd_en = msgs(pandas / 'conf/msg_conf/map_msg.conf', 'utf-8')
pd_zh = msgs(pandas / 'conf/msg_conf/map_msg_chs.conf', 'gbk')
jobs = {k: {'en': ra_msg[k], 'zh': pd_zh[k]} for k in ra_msg
        if 550 <= int(k) <= 655 and pd_en.get(k) == ra_msg[k] and k in pd_zh}
(out / 'jobs.json').write_text(json.dumps(jobs, ensure_ascii=False, indent=0))
print(f'jobs: {len(jobs)}')
