#!/usr/bin/env python3
"""Single-word glossary terms that mislead the translator, and the translations they spoiled.

  terms.py judge UNITS.jsonl NAME_UNITS.jsonl GLOSSARY_DIR   write GLOSSARY_DIR/drop_terms.json
  terms.py prune GLOSSARY_DIR TM.jsonl [TM.jsonl ...]        drop spoiled lines from the memories

Many item, monster and skill names are ordinary words: Guard is a shield (铁盾), Monster and Drops
are monsters, event is a lottery ticket. Given as glossary terms, they push the model to write
"[铁盾]" for a guard. `judge` asks the model which single-word terms are wrong in ordinary dialogue;
translate.py then leaves them out. `prune` removes memory lines whose source has such a word and
whose translation has its table name, so that the next translate.py run does them again.
Stop translate.py before pruning a memory it is writing to.
"""
import json, os, re, sys
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import translate  # noqa: E402

PROMPT = '''下面是《仙境传说》术语表里的一些条目，每条是一个英文单词和它在物品/怪物/技能/职业表里的中文名。这些单词在 NPC 对话里也常作为普通英文单词或人名出现。
请判断：当这个英文单词出现在普通 NPC 对话里（不是专指那个物品/怪物/技能）时，用这个中文名去翻译是否正确？
例如 Guard 的中文名“铁盾”（一面盾牌）在对话里多半指“守卫”，不正确；Bow“弓”、Book“书”、Poring“波利”、Merchant“商人”正确；Monster“巴库暴龙的意志”不正确；Alice“爱丽丝女仆”作为人名不正确。
你没有任何工具可用，也不需要查看任何文件：所需信息都在下面。直接输出结果：只输出一个 JSON 对象：{"英文": true 或 false, ...}，true 表示正确可以保留，false 表示会误导。不要输出别的内容。

'''


def table_terms(gdir):
    terms = {}
    for name in ('items', 'mobs', 'skills', 'jobs'):
        f = Path(gdir) / f'{name}.json'
        if f.exists():
            for v in json.loads(f.read_text(encoding='utf-8')).values():
                en = v['en'].strip()
                if len(en) >= 3 and not re.search(r'[\[\]()_]', en):
                    terms.setdefault(en, (name, v['zh']))
    return terms


def cmd_judge(units, name_units, gdir):
    lower, caps = Counter(), Counter()
    for line in open(units, encoding='utf-8'):
        s = ' '.join(json.loads(line)['src'])
        lower.update(re.findall(r"[a-z][a-z'\-]*", s))
        caps.update(re.findall(r"\b[A-Z][a-z'\-]+", s))
    names = {json.loads(l)['src'][0] for l in open(name_units, encoding='utf-8')}
    core = {l.split('\t')[0] for l in open(HERE / 'glossary_core.tsv', encoding='utf-8') if l.strip() and not l.startswith('#')}
    cand = {}
    for en, (src, zh) in table_terms(gdir).items():
        if en in core or ' ' in en or caps[en] + lower[en.lower()] == 0:
            continue
        if lower[en.lower()] >= 2 or en in names or src == 'jobs':
            cand[en] = (src, zh)
    print(len(cand), 'candidates')
    items = sorted(cand.items())

    def run(batch):
        body = '\n'.join(f'{en} = {zh}（来自{src}）' for en, (src, zh) in batch)
        for _ in range(4):
            try:
                return translate.ask(PROMPT + body, 'cz-i18n judge terms')
            except Exception as e:  # bad JSON or a tool call: ask again
                print('retry:', str(e)[:80])
        return {}
    answers = {}
    with ThreadPoolExecutor(6) as ex:
        for ans in ex.map(run, [items[i:i + 60] for i in range(0, len(items), 60)]):
            answers.update(ans)
    drop = {en: cand[en][1] for en, ok in answers.items() if ok is False and en in cand}
    print(len(drop), 'dropped,', len([en for en in cand if en not in answers]), 'unanswered')
    (Path(gdir) / 'drop_terms.json').write_text(json.dumps(drop, ensure_ascii=False, indent=0) + '\n', encoding='utf-8')


def cmd_prune(gdir, *tms):
    drop = json.loads((Path(gdir) / 'drop_terms.json').read_text(encoding='utf-8'))
    pats = [(re.compile(r'\b' + re.escape(en) + r'\b', re.I), zh) for en, zh in drop.items()]
    for tm in tms:
        keep, gone = [], Counter()
        for line in open(tm, encoding='utf-8'):
            r = json.loads(line)
            s, z = '\n'.join(r['src']), '\n'.join(r['zh'])
            hit = next((p.pattern for p, zh in pats if zh in z and p.search(s)), None)
            if hit:
                gone[hit] += 1
            else:
                keep.append(line)
        os.replace(tm, tm + '.before-prune')
        with open(tm, 'w', encoding='utf-8') as fh:
            fh.writelines(keep)
        print(f'{tm}: kept {len(keep)}, dropped {sum(gone.values())}', gone.most_common(8))


if __name__ == '__main__':
    cmd, *args = sys.argv[1:]
    {'judge': cmd_judge, 'prune': cmd_prune}[cmd](*args)
