#!/usr/bin/env python3
"""Makes speaker names ([Name] on the first line of a page) the same everywhere.

  speakers.py UNITS.jsonl TM.jsonl [TM.jsonl ...]

Batches translated at the same time cannot learn from each other, so one NPC can end up with
two or three spellings, or keep its English name on some pages. For each English speaker the
translation used most often wins (one with Chinese in it, if there is one):
- within each script file, for every speaker;
- across all files, for names that are not ordinary English words (Agnes, Maram). Ordinary
  words (King, Wolf, Guard) can be different characters in different files, so they are only
  made the same within a file.
The memories are rewritten in place; the old file is kept as TM.jsonl.before-speakers.
"""
import json, os, re, sys
from collections import Counter, defaultdict

SPEAKER = re.compile(r'\[([^\[\]{}^]+)\]')
CJK = re.compile(r'[㐀-鿿]')


def best(counter):
    with_cjk = [(n, zh) for zh, n in counter.items() if CJK.search(zh)]
    if with_cjk:
        return max(with_cjk)[1]
    return counter.most_common(1)[0][0]


def main(units, *tms):
    file_of, lower = {}, Counter()
    for line in open(units, encoding='utf-8'):
        u = json.loads(line)
        file_of.setdefault(u['key'], u['file'])
        lower.update(re.findall(r"[a-z][a-z'\-]*", ' '.join(u['src'])))
    rows = {tm: [json.loads(l) for l in open(tm, encoding='utf-8') if l.strip()] for tm in tms}

    def speaker(r):
        if r.get('kind') != 'mes' or not r['src'] or not r['zh']:
            return None
        a, b = SPEAKER.fullmatch(r['src'][0].strip()), SPEAKER.fullmatch(r['zh'][0].strip())
        return (a.group(1).strip(), b.group(1).strip()) if a and b else None

    per_file, overall = defaultdict(Counter), defaultdict(Counter)
    for rs in rows.values():
        for r in rs:
            sp = speaker(r)
            if sp:
                per_file[(file_of.get(r['key']), sp[0])][sp[1]] += 1
                overall[sp[0]][sp[1]] += 1

    def common_word(name):
        return all(lower[w.lower()] >= 2 for w in re.findall(r"[A-Za-z]+", name))
    chosen_global = {en: best(c) for en, c in overall.items() if not common_word(en)}
    chosen_file = {k: best(c) for k, c in per_file.items()}

    for tm, rs in rows.items():
        changed = 0
        for r in rs:
            sp = speaker(r)
            if not sp:
                continue
            en, zh = sp
            want = chosen_global.get(en) or chosen_file[(file_of.get(r['key']), en)]
            if want != zh:
                r['zh'][0] = f'[{want}]'
                changed += 1
        os.replace(tm, tm + '.before-speakers')
        with open(tm, 'w', encoding='utf-8') as fh:
            for r in rs:
                fh.write(json.dumps(r, ensure_ascii=False) + '\n')
        print(f'{tm}: {changed} speaker lines changed')
    left = sum(1 for en, c in overall.items() if en not in chosen_global and len(c) > 1)
    print(f'{len(chosen_global)} names made the same everywhere; {left} ordinary-word names only per file')


if __name__ == '__main__':
    main(*sys.argv[1:])
