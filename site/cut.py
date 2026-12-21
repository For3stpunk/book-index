"""Cut a week page out of a published month master (weekly sweep, step 4).

usage: python3 cut.py MASTER.html[,MASTER2.html…] OUT.html START END "Title" "H1" "lede html" [blobmap.json]

A week that spans two months takes both masters, comma-separated, in order. Their `sprites` share one
global sheet numbering, so they merge by index (a sheet number both use, under different blob ids,
goes to a new index for the later master's rows). Desc shards would collide, so master k's rows get
ds + 20*k: copy master k's desc/NN.json to the week as desc/(NN+20k).json (the printed `shards` map says which).

Keeps the master's rows dated START..END (not month-only `tba` rows) with their cover cells (cv) and desc shard numbers (ds), so the
week artifact can reuse the master's desc/NN.json files and cover sheets. Sheets the rows don't use are nulled.
Prints the master's /_blob/ asset ids the week needs (copy those into the week artifact, 10 per call);
with blobmap.json ({"<old id>": "<new url>"}) `sprites` points at the copies instead.
"""
import json, os, re, sys, html as H

WRAP_RE = re.compile(r'^<!doctype html><html><head><meta charset=utf8>.*?<body>\n(.*?)\n?</body></html>\s*$', re.S)
DATA_RE = re.compile(r'(<script type="application/json" id="data">)(.*?)(</script>)', re.S)
CFG_RE = re.compile(r'(<script type="application/json" id="cfg">)(.*?)(</script>)', re.S)
TITLE_RE = re.compile(r'<title>.*?</title>', re.S)

masters, out, start, end, title, h1, lede = sys.argv[1:8]
bmap = json.load(open(sys.argv[8])) if len(sys.argv) > 8 else {}
rows, cfg, all_sprites, shard_map = [], None, [], {}
for k, master in enumerate(masters.split(',')):
    page_k = open(master).read()
    m = WRAP_RE.match(page_k)
    page_k = m.group(1) if m else page_k
    if cfg is None:
        page, cfg = page_k, json.loads(CFG_RE.search(page_k).group(2))
    sp = json.loads(CFG_RE.search(page_k).group(2))['sprites']
    remap = {}
    for i, s_ in enumerate(sp):
        while len(all_sprites) < len(sp):
            all_sprites.append(None)
        if s_:
            if all_sprites[i] and all_sprites[i][0] != s_[0]:  # same sheet number, but this master's own copy
                remap[i] = len(all_sprites)
                all_sprites.append(s_)
            else:
                all_sprites[i] = s_
    for b in json.loads(DATA_RE.search(page_k).group(2)):
        if start <= b['d'] <= end and not b.get('tba'):  # month-only rows sit on the 1st: not this week's books
            if 'cv' in b and b['cv'][0] in remap:
                b['cv'] = [remap[b['cv'][0]], b['cv'][1]]
            if k:
                b['ds'] = b.get('ds', 0) + 20 * k
            shard_map[b.get('ds', 0)] = [os.path.basename(master), b.get('ds', 0) - 20 * k]
            rows.append(b)
rows.sort(key=lambda b: (b['d'], b['t'].lower()))
used = sorted({b['cv'][0] for b in rows if 'cv' in b})
sprites = []
for i, s in enumerate(all_sprites):
    if i in used and s:
        old = s[0].rsplit('/', 1)[-1]
        sprites.append([bmap.get(old, s[0]), s[1]])
    else:
        sprites.append(None)
cfg.update(title=title, h1=h1, lede=lede, sprites=sprites)
d = json.dumps(rows, ensure_ascii=False, separators=(',', ':')).replace('<', '\\u003c')
c = json.dumps(cfg, ensure_ascii=False).replace('<', '\\u003c')
page = DATA_RE.sub(lambda m_: m_.group(1) + d + m_.group(3), page, count=1)
page = CFG_RE.sub(lambda m_: m_.group(1) + c + m_.group(3), page, count=1)
page = TITLE_RE.sub(lambda m_: f'<title>{H.escape(title)}</title>', page, count=1)
open(out, 'w').write(page)
need = [all_sprites[i][0].rsplit('/', 1)[-1] for i in used if all_sprites[i]]
print(json.dumps({'rows': len(rows), 'with_cover': sum('cv' in b for b in rows), 'sheets': used,
                  'blob_ids': need, 'shards': {f'{d:02d}': f'{m_}:desc/{n:02d}.json' for d, (m_, n) in sorted(shard_map.items())}}))
