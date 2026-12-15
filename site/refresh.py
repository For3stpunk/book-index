"""Weekly sweep: re-merge the cloud sources into an already-published finder page.

usage: python3 refresh.py REPO_DIR PAGE.html:OUT.html:START:END [PAGE2.html:OUT2.html:START:END ...]

Takes the rows embedded in the published pages (Edelweiss data, covers, desc shard numbers),
pools them (so a PW or publisher title matches an Edelweiss record on any of the pages), runs
merge.py over the pool with the current data/ (PW, Book Riot, publisher sites), and for each page
keeps the rows dated START..END and writes OUT.html with the same template, sprites and desc shards.
New rows get no cover and no description (they come from non-Edelweiss sources), so the
page's desc/*.json files and cover sheets stay valid and need no republish.
Prints a JSON summary: rows before/after, books added and new source matches by source.
"""
import json, os, re, subprocess, sys, tempfile, datetime, html as H

repo = os.path.abspath(sys.argv[1])
DATA_RE = re.compile(r'(<script type="application/json" id="data">)(.*?)(</script>)', re.S)
CFG_RE = re.compile(r'(<script type="application/json" id="cfg">)(.*?)(</script>)', re.S)
WRAP_RE = re.compile(r'^<!doctype html><html><head><meta charset=utf8>.*?<body>\n(.*?)\n?</body></html>\s*$', re.S)


def unwrap(html):
    """Artifact read saves the page inside the viewer's document skeleton; publish adds it again, so strip it."""
    m = WRAP_RE.match(html)
    return m.group(1) if m else html


jobs, pool = [], {}
for spec in sys.argv[2:]:
    page, out, start, end = spec.rsplit(':', 3)
    html = unwrap(open(page).read())
    rows = json.loads(DATA_RE.search(html).group(2))
    jobs.append((page, out, start, end, html, rows))
    for b in rows:
        pool.setdefault(b['ean'], b)
pool_rows = list(pool.values())
before = {b['ean']: (set(b.get('src', [])), bool(b.get('pwStar'))) for b in pool_rows}

with tempfile.TemporaryDirectory() as tmp:
    json.dump(pool_rows, open(os.path.join(tmp, 'books.json'), 'w'), ensure_ascii=False)
    r = subprocess.run([sys.executable, os.path.join(os.path.dirname(os.path.abspath(__file__)), 'merge.py'), repo],
                       cwd=tmp, capture_output=True, text=True, check=True)
    merged = json.load(open(os.path.join(tmp, 'books_merged.json')))

today = os.environ.get('TODAY') or datetime.date.today().isoformat()
nice = datetime.date.fromisoformat(today).strftime('%b %-d, %Y')
report = {'merge': r.stdout.strip().splitlines(), 'pages': []}
for page, out, start, end, html, rows in jobs:
    mine = {b['ean']: b for b in rows}
    new_rows, added, matched = [], {}, {}
    for m in merged:
        if not (start <= m['d'] <= end):
            continue
        b = dict(m)
        if b['ean'] in mine:  # keep this page's own cover cell and desc shard
            for k in ('cv', 'ds'):
                b.pop(k, None)
                if k in mine[b['ean']]:
                    b[k] = mine[b['ean']][k]
        else:
            b.pop('cv', None)
            b['ds'] = 0
        if b['ean'] not in before:
            for s_ in b['src']:
                added.setdefault(s_ + ('*' if s_ == 'PW' and b.get('pwStar') else ''), []).append(
                    f"{b['t']} — {b['a']} ({b['d']}{', month only' if b.get('tba') else ''})")
        else:
            old_src, old_star = before[b['ean']]
            for s_ in set(b['src']) - old_src:
                matched.setdefault(s_ + ('*' if s_ == 'PW' and b.get('pwStar') else ''), []).append(f"{b['t']} — {b['a']}")
            if b.get('pwStar') and not old_star and 'PW' in old_src:
                matched.setdefault('PW*', []).append(f"{b['t']} — {b['a']} (now starred)")
        new_rows.append(b)
    cfg = json.loads(CFG_RE.search(html).group(2))
    cfg['today'] = today
    cfg['foot'] = re.sub(r'Updated [A-Z][a-z]{2} \d{1,2}, \d{4}\.', f'Updated {nice}.', cfg['foot'])
    d = json.dumps(new_rows, ensure_ascii=False, separators=(',', ':')).replace('<', '\\u003c')
    c = json.dumps(cfg, ensure_ascii=False).replace('<', '\\u003c')
    html = DATA_RE.sub(lambda m_: m_.group(1) + d + m_.group(3), html, count=1)
    html = CFG_RE.sub(lambda m_: m_.group(1) + c + m_.group(3), html, count=1)
    if cfg.get('title'):  # the <title> names the artifact; older month pages still had the template's generic one
        html = re.sub(r'<title>.*?</title>', lambda m_: '<title>' + H.escape(cfg['title']) + '</title>', html, count=1, flags=re.S)
    # pages published before a source was added carry an older source-name list: give them the current one
    html = re.sub(r"const SRCN=\{[^}]*\};", lambda m_: """const SRCN={E:'Edelweiss',PW:'Publishers Weekly',K:'Kirkus',LJ:'Library Journal',LO:'Locus',BR:'Book Riot',AZ:'Amazon',P:'Publisher site',A:'Author site'};""", html, count=1)
    open(out, 'w').write(html)
    report['pages'].append({'page': os.path.basename(page), 'before': len(rows), 'after': len(new_rows),
                            'added': {k: len(v) for k, v in added.items()}, 'matched': {k: len(v) for k, v in matched.items()},
                            'added_titles': added, 'matched_titles': matched})
print(json.dumps(report, ensure_ascii=False, indent=1))
