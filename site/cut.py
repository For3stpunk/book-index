"""Cut a week page out of a published month master (weekly sweep, step 4).

usage: python3 cut.py MASTER.html OUT.html START END "Title" "H1" "lede html" [blobmap.json]

Keeps the master's rows dated START..END with their cover cells (cv) and desc shard numbers (ds), so the
week artifact can reuse the master's desc/NN.json files and cover sheets. Sheets the rows don't use are nulled.
Prints the master's /_blob/ asset ids the week needs (copy those into the week artifact, 10 per call);
with blobmap.json ({"<old id>": "<new url>"}) `sprites` points at the copies instead.
"""
import json, re, sys, html as H

WRAP_RE = re.compile(r'^<!doctype html><html><head><meta charset=utf8>.*?<body>\n(.*?)\n?</body></html>\s*$', re.S)
DATA_RE = re.compile(r'(<script type="application/json" id="data">)(.*?)(</script>)', re.S)
CFG_RE = re.compile(r'(<script type="application/json" id="cfg">)(.*?)(</script>)', re.S)
TITLE_RE = re.compile(r'<title>.*?</title>', re.S)

master, out, start, end, title, h1, lede = sys.argv[1:8]
bmap = json.load(open(sys.argv[8])) if len(sys.argv) > 8 else {}
page = open(master).read()
m = WRAP_RE.match(page)
page = m.group(1) if m else page
rows = [b for b in json.loads(DATA_RE.search(page).group(2)) if start <= b['d'] <= end]
cfg = json.loads(CFG_RE.search(page).group(2))
used = sorted({b['cv'][0] for b in rows if 'cv' in b})
sprites = []
for i, s in enumerate(cfg['sprites']):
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
need = [cfg_s[0].rsplit('/', 1)[-1] for i, cfg_s in enumerate(json.loads(CFG_RE.search(open(master).read()).group(2))['sprites']) if i in used and cfg_s]
print(json.dumps({'rows': len(rows), 'with_cover': sum('cv' in b for b in rows), 'sheets': used,
                  'blob_ids': need, 'shards': sorted({b.get('ds', 0) for b in rows})}))
