#!/usr/bin/env python3
"""cz-i18n: Chinese translation of the rAthena server for the cz server.

  i18n.py files                     list the NPC script files the map-server loads
  i18n.py extract OUT.jsonl         write every translation unit of those files
  i18n.py apply TM.jsonl OUTDIR     write translated copies of the files into OUTDIR, in GBK
                                    (TM may be gzipped: data/npc_tm.jsonl.gz)
  i18n.py pseudo TM.jsonl           write a fake translation memory, for testing the pipeline

Run from the rAthena root. Translation memory lines: {"key", "kind", "src", "zh"}.
"""
import gzip, json, os, re, shutil, sys
from collections import ChainMap
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import rascript  # noqa: E402

ROOT = Path.cwd()
MAIN = ['npc/re/scripts_main.conf']
INPUT_STR = re.compile(r"\binput\s*\(?\s*[.@$'#]*\w+\$")
# scripts written in Chinese: converted to GBK, never translated
NATIVE = ('npc/custom/cz/',)


def load_list(confs=MAIN):
    files, seen_conf = [], set()

    def walk(conf):
        if conf in seen_conf or not (ROOT / conf).exists():
            return
        seen_conf.add(conf)
        for line in (ROOT / conf).read_text(encoding='utf-8', errors='replace').splitlines():
            m = re.match(r'^(npc|import|delnpc):\s*(\S+)', line)
            if not m:
                continue
            kind, path = m.groups()
            if kind == 'import':
                walk(path)
            elif kind == 'npc' and path not in files:
                files.append(path)
            elif kind == 'delnpc' and path in files:
                files.remove(path)
    for c in confs:
        walk(c)
    # scripts that npc/custom/cz loads by date (holiday events) need translating too
    for f in sorted((ROOT / 'npc/custom/cz').glob('*.txt')):
        for path in re.findall(r'"(npc/[^"]+\.txt)"', f.read_text(encoding='utf-8')):
            if path not in files:
                files.append(path)
    return [f for f in files if (ROOT / f).exists()]


_scripts = None


# Texts that a script glues to other text to get the name of an NPC, by file
NAME_PARTS = {'npc/other/mercenary_rent.txt': {'Spear', 'Sword', 'Bow'}}


def all_scripts():
    """Parses every loaded file, then adds the data strings: texts that appear as array values,
    string assignments or function arguments, and never as a name the server looks up."""
    global _scripts
    if _scripts is None:
        _scripts = [rascript.Script(f, (ROOT / f).read_bytes()) for f in load_list()]
        for sc in _scripts:
            sc.native = sc.path.startswith(NATIVE)
            if sc.native:
                sc.units = []
        names = set()
        for sc in _scripts:
            for m in re.finditer(r'^[^\t\n/]*\t(?:script|shop|cashshop|itemshop|pointshop|marketshop|duplicate\([^)]*\)|warp\d?)\t([^\t\n]+)\t', sc.src, re.M):
                full = m.group(1)
                for part in [full] + full.split('::'):
                    names.add(part)
                    names.add(part.split('#')[0])
        cand, ident = set(), set()
        for sc in _scripts:
            for text, ctx in sc.literal_contexts():
                if ctx == 'ident':
                    ident.add(text)
                elif sc.native:
                    continue
                elif ctx == 'data' and rascript.looks_like_prose(text):
                    cand.add(text)
                elif ctx == 'data_strict' and rascript.looks_like_prose(text, strict=True):
                    cand.add(text)
            # event labels are often kept in a variable first: .@label$ = "OnOne"; donpcevent npc + .@label$
            ident.update(re.findall(r'^\s*(On\w+)\s*:', sc.src, re.M))
        ident.update(json.loads((Path(__file__).with_name('data') / 'instance_zh.json').read_text(encoding='utf-8')))
        data = {t for t in cand - ident - names if not t.endswith('#')}
        for sc in _scripts:
            # scripts that read typed text (passwords, riddle answers) compare it with these
            # strings: leave their data alone so the expected answers do not change
            sc.typed_input = bool(INPUT_STR.search(sc.src))
            if not sc.typed_input and not sc.native:
                sc.add_data_units(data - NAME_PARTS.get(sc.path, set()))
    return _scripts


def cmd_files():
    for f in load_list():
        print(f)


def cmd_extract(out):
    n = 0
    with open(out, 'w', encoding='utf-8') as fh:
        for sc in all_scripts():
            f = sc.path
            for u in sc.units:
                for x in ([u] if u.kind != 'shell' else []) + u.frags:
                    ph = [sc.src[s:e][:80] for s, e, _ in x.ph]
                    fh.write(json.dumps({'key': x.key, 'kind': x.kind, 'src': x.src, 'ph': ph, 'file': f,
                                         'line': x.line_no, 'npc': x.npc, 'stmt': x.extra.get('stmt', 'mes' if x.kind == 'mes' else ''),
                                         'typed': sc.typed_input}, ensure_ascii=False) + '\n')
                    n += 1
    print(n, 'units')


def load_tm(path):
    tm = {}
    if os.path.exists(path):
        opener = gzip.open if str(path).endswith('.gz') else open
        for line in opener(path, 'rt', encoding='utf-8'):
            if line.strip():
                r = json.loads(line)
                tm[r['key']] = r['zh']
    return tm


def apply_script(sc, tm):
    if sc.path == 'npc/custom/jobmaster.txt':
        # Only fill missing Job Master units, never mutate the shared translation memory.
        tm = ChainMap(tm, load_tm(Path(__file__).with_name('data') / 'jobmaster_zh.jsonl'))
    return sc.apply(tm)


def cmd_apply(tm_path, outdir):
    """OUTDIR gets a full copy of npc/, with the loaded scripts translated and in GBK."""
    tm = load_tm(tm_path)
    total_a = total_m = 0
    shutil.copytree(ROOT / 'npc', Path(outdir) / 'npc', dirs_exist_ok=True)
    for sc in all_scripts():
        f = sc.path
        segs, a, m = apply_script(sc, tm)
        total_a += a
        total_m += m
        dst = Path(outdir) / f
        dst.parent.mkdir(parents=True, exist_ok=True)
        dst.write_bytes(sc.encode(segs))
    print(f'applied {total_a}, untranslated {total_m}')


def cmd_pseudo(tm_path):
    """Every unit 'translated' to recognisable Chinese, keeping placeholders, for load tests."""
    seen = {}
    for sc in all_scripts():
        for u in sc.units:
            for x in ([u] if u.kind != 'shell' else []) + u.frags:
                if x.key in seen:
                    continue
                fake = lambda l: re.sub(r'(\^[0-9A-Fa-f]{6})|(<[^>]*>)|(\{\d+\})|[A-Za-z]+', lambda m: m.group(1) or m.group(2) or m.group(3) or '字', l)
                if x.kind == 'mes':
                    zh = ['汉' + fake(l) for l in x.src]
                    if len(zh) > 2:   # exercise a changed line count
                        zh = [zh[0], zh[1] + zh[2]] + zh[3:]
                else:
                    zh = [('汉' + fake(l)) if l else '' for l in x.src]
                seen[x.key] = {'key': x.key, 'kind': x.kind, 'src': x.src, 'zh': zh}
    with open(tm_path, 'w', encoding='utf-8') as fh:
        for r in seen.values():
            fh.write(json.dumps(r, ensure_ascii=False) + '\n')
    print(len(seen), 'pseudo translations')


if __name__ == '__main__':
    cmd, *args = sys.argv[1:]
    {'files': cmd_files, 'extract': cmd_extract, 'apply': cmd_apply, 'pseudo': cmd_pseudo}[cmd](*args)
