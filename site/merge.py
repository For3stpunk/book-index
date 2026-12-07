"""Merge cloud-collected sources into the Edelweiss list.
usage: python3 merge.py REPO_DIR  -> books_merged.json (same shape as books.json, plus src / pwStar / pwUrl / tba)
"""
import json, re, sys, glob, os, unicodedata

repo = sys.argv[1]
B = json.load(open('books.json'))


def norm(s):
    s = unicodedata.normalize('NFKD', s or '').encode('ascii', 'ignore').decode().lower()
    s = re.split(r'[:(]', s)[0]
    return re.sub(r'[^a-z0-9]+', ' ', s).strip()


def last(a):
    a = re.sub(r'\(.*?\)', '', a or '')
    first = re.split(r',| and | & ', a)[0].strip()
    return norm(first).split()[-1] if norm(first) else ''


# Publisher-site scrapes often pick up page furniture as the "title" ("Search Icon", "Cart (0 items)", "Filter:").
# A title repeated across 3+ books of one publisher file, or empty, is junk: match those books by ISBN only, never add them.
from collections import Counter
JUNK = set()
for f in glob.glob(f'{repo}/data/publishers/*.json'):
    if not f.endswith('_report.json'):
        c = Counter(norm(bk.get('title')) for bk in json.load(open(f)).get('books', []))
        JUNK |= {t for t, n in c.items() if n >= 3}
JUNK.add('')


def junk(t):
    return norm(t) in JUNK or bool(re.fullmatch(r'(search( icon)?|cart|log ?in|sign in|reset your password|filter|menu|home|bookstore|shop all.*)', norm(t)))


by_isbn, by_ta = {}, {}
for b in B:
    b.setdefault('src', ['E'])
    by_isbn[b['ean']] = b
    by_ta[(norm(b['t']), last(b['a']))] = b

added = matched = 0
pw = json.load(open(f'{repo}/data/pw/reviews.json')) if os.path.exists(f'{repo}/data/pw/reviews.json') else []
def fix(r):
    m = re.match(r'^(.*)\.\s+([^.,]+?),\s*\$', r.get('byline', ''))
    if m:
        r['author'] = re.split(r',\s*(trans|illus|edited|ed\.)', m.group(1))[0].strip()
        r['publisher'] = m.group(2).strip()
    return r


for r in map(fix, pw):
    hit = next((by_isbn[i] for i in r.get('isbns', []) if i in by_isbn), None) or by_ta.get((norm(r['title']), last(r['author'])))
    if hit:
        matched += 1
        if junk(hit['t']) and r.get('title'):  # a junk publisher-site title: take PW's
            hit['t'], hit['a'], hit['pub'] = r['title'], r['author'], r.get('publisher') or hit.get('pub', '')
        if 'PW' not in hit['src']:
            hit['src'].append('PW')
        hit['pwStar'] = hit.get('pwStar') or bool(r.get('starred'))
        if r.get('url'):
            hit['pwUrl'] = r['url']
        continue
    if not r.get('pub_month'):
        continue
    isbn = (r.get('isbns') or [''])[0]
    rec = {'ean': isbn or 'pw-' + re.sub(r'[^a-z0-9]+', '-', norm(r['title']))[:40], 't': r['title'], 'a': r['author'], 'pub': r['publisher'],
           'd': r['pub_month'] + '-01', 'tba': True, 'g': 'Other', 'aud': 'Kids' if r.get('category') == 'childrens' else 'Adult',
           'src': ['PW'], 'pwStar': bool(r.get('starred'))}
    if r.get('url'):
        rec['pwUrl'] = r['url']
    cat = r.get('category', '')
    rec['g'] = {'fiction': 'Literary & General Fiction', 'mystery-thriller': 'Mystery & Thriller', 'sci-fi-fantasy-horror': 'Fantasy',
                'romance-erotica': 'Romance', 'comics': 'Comics & Graphic Novels', 'poetry': 'Poetry', 'inspirational-fiction': 'Religion & Spirituality',
                'nonfiction': 'Ideas, Essays & Criticism', 'lifestyle': 'Hobbies, Home & Sports', 'religion': 'Religion & Spirituality',
                'childrens': 'Middle Grade & Kids'}.get(cat, 'Other')
    B.append(rec)
    by_isbn[rec['ean']] = rec
    by_ta[(norm(rec['t']), last(rec['a']))] = rec
    added += 1

br_hits = br_added = 0
brp = f'{repo}/data/bookriot/mentions.json'
for r in (json.load(open(brp)) if os.path.exists(brp) else []):
    hit = by_isbn.get(r['isbn']) or by_ta.get((norm(r['title']), last(r['author'])))
    if hit:
        if 'BR' not in hit['src']:
            hit['src'].append('BR')
            br_hits += 1
        posts = hit.get('brPosts', []) + [{'t': p['post_title'], 'u': p['post_url']} for p in r['posts']]
        seen = set()
        hit['brPosts'] = [p for p in posts if not (p['u'] in seen or seen.add(p['u']))][:5]  # union of all mention records

pub_hits = pub_added = 0
for f in glob.glob(f'{repo}/data/publishers/*.json'):
    if f.endswith('_report.json'):
        continue
    d = json.load(open(f))
    for bk in d.get('books', []):
        bad = junk(bk.get('title'))
        hit = by_isbn.get(bk.get('isbn')) or (None if bad else by_ta.get((norm(bk.get('title')), last(bk.get('author')))))
        if hit and 'P' not in hit['src']:
            hit['src'].append('P')
            pub_hits += 1
        elif not hit and not bad and bk.get('date') and len(bk['title']) > 2:
            rec = {'ean': bk.get('isbn') or 'pub-' + re.sub(r'[^a-z0-9]+', '-', norm(bk['title']))[:40], 't': bk['title'], 'a': bk.get('author', ''),
                   'pub': d.get('name', ''), 'd': bk['date'], 'g': 'Other', 'aud': 'Adult', 'src': ['P'], 'pubUrl': bk.get('url', '')}
            B.append(rec); by_isbn[rec['ean']] = rec; by_ta[(norm(rec['t']), last(rec['a']))] = rec
            pub_added += 1

# rows that only a publisher site gave, still under a junk title, are not books we can name: drop them
dropped = [b for b in B if b.get('src') == ['P'] and junk(b['t'])]
B = [b for b in B if not (b.get('src') == ['P'] and junk(b['t']))]
B.sort(key=lambda r: (r['d'], 1 if r.get('tba') else 0, 0 if r.get('img') else 1, r['t']))
json.dump(B, open('books_merged.json', 'w'), ensure_ascii=False, separators=(',', ':'))
print('bookriot matched', br_hits)
print('junk publisher-site rows dropped', len(dropped))
print('pw matched', matched, 'pw added', added, 'publisher hits', pub_hits, 'publisher added', pub_added, 'total', len(B))
