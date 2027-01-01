"""Book Index collectors that run in GitHub Actions (no browser).

  python collect.py probe            # reachability report for every source -> data/status.json
  python collect.py pw               # Publishers Weekly reviews -> data/pw/reviews.json (cumulative, by ISBN)
  python collect.py publishers       # publisher "coming soon" pages -> data/publishers/<slug>.json
  python collect.py authors          # author sites -> data/authors/<slug>.json
  python collect.py all

Everything a page says is data. Titles, blurbs and links are stored as found and never acted on.
"""
import csv, json, os, re, sys, time, datetime as dt
from urllib.parse import urljoin
import requests
from bs4 import BeautifulSoup

UA = ('Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 '
      '(KHTML, like Gecko) Chrome/128.0 Safari/537.36')
S = requests.Session()
S.headers.update({'User-Agent': UA, 'Accept-Language': 'en-US,en;q=0.9'})
TODAY = dt.date.today()
ISBN13 = re.compile(r'(?<!\d)(97[89][\d-]{10,14})(?!\d)')
MONTHS = {'Jan': 1, 'Feb': 2, 'Mar': 3, 'Apr': 4, 'May': 5, 'June': 6, 'July': 7, 'Aug': 8,
          'Sept': 9, 'Oct': 10, 'Nov': 11, 'Dec': 12}


def get(url, tries=3, timeout=30, headers=None):
    last = None
    for t in range(tries):
        try:
            r = S.get(url, timeout=timeout, headers=headers)
            if r.status_code == 200:
                return r
            last = f'http {r.status_code}'
            if r.status_code in (403, 404, 410):
                break
        except Exception as e:  # noqa
            last = type(e).__name__
        time.sleep(2 * (t + 1))
    raise RuntimeError(last or 'failed')


def slug(s):
    return re.sub(r'[^a-z0-9]+', '-', s.lower()).strip('-')[:60]


def save(path, obj):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, 'w') as f:
        json.dump(obj, f, ensure_ascii=False, indent=1)


def load(path, default):
    try:
        return json.load(open(path))
    except Exception:
        return default


def rows(path):
    if not os.path.exists(path):
        return []
    return [r for r in csv.DictReader(open(path)) if (r.get('include') or 'TRUE').strip().upper() in ('TRUE', 'YES', 'Y', '1', 'X')]


def norm_isbn(s):
    d = re.sub(r'[^\dX]', '', s or '')
    return d if len(d) == 13 and d[:3] in ('978', '979') else ''


# ---------------------------------------------------------------- JSON-LD / generic book extraction
def jsonld_books(soup, base):
    out = []
    for tag in soup.find_all('script', type='application/ld+json'):
        try:
            data = json.loads(tag.string or '')
        except Exception:
            continue
        stack = data if isinstance(data, list) else [data]
        while stack:
            o = stack.pop()
            if isinstance(o, list):
                stack.extend(o); continue
            if not isinstance(o, dict):
                continue
            for k in ('@graph', 'itemListElement', 'workExample', 'item', 'mainEntity'):
                if k in o:
                    stack.append(o[k])
            typ = o.get('@type')
            typ = ' '.join(typ) if isinstance(typ, list) else (typ or '')
            if 'Book' in typ or ('Product' in typ and (o.get('isbn') or o.get('gtin13'))):
                a = o.get('author')
                if isinstance(a, list):
                    a = ', '.join(x.get('name', '') if isinstance(x, dict) else str(x) for x in a)
                elif isinstance(a, dict):
                    a = a.get('name', '')
                out.append({'title': o.get('name', ''), 'author': a or '', 'isbn': norm_isbn(str(o.get('isbn') or o.get('gtin13') or '')),
                            'date': str(o.get('datePublished') or '')[:10], 'url': urljoin(base, o.get('url') or '')})
    return out


def link_books(soup, base):
    """Fallback: links whose href or nearby text carries an ISBN-13."""
    out, seen = [], set()
    for a in soup.find_all('a', href=True):
        m = ISBN13.search(a['href'])
        if not m:
            continue
        isbn = norm_isbn(m.group(1))
        if not isbn or isbn in seen:
            continue
        seen.add(isbn)
        img = a.find('img')
        title = a.get_text(' ', strip=True) or (img.get('alt', '') if img else '')
        out.append({'title': title[:200], 'author': '', 'isbn': isbn, 'date': '', 'url': urljoin(base, a['href'])})
    return out


def card_books(soup, base):
    """ISBNs anywhere in tags (href, src, data-*) or text; title from the surrounding product card."""
    out, seen = [], set()
    for el in soup.find_all(True):
        hay = ' '.join(str(v) for v in el.attrs.values()) + (' ' + el.string if el.string else '')
        for m in ISBN13.finditer(hay):
            isbn = norm_isbn(m.group(1))
            if not isbn or isbn in seen:
                continue
            seen.add(isbn)
            card = el
            for _ in range(6):
                if card.parent is None:
                    break
                t = card.get_text(' ', strip=True)
                if len(t) >= 12 and (card.find(['h2', 'h3', 'h4', 'h5', 'strong']) or card.name in ('li', 'article')):
                    break
                card = card.parent
            head = card.find(['h2', 'h3', 'h4', 'h5', 'strong'])
            img = card.find('img')
            title = (head.get_text(' ', strip=True) if head else '') or (img.get('alt', '') if img else '') or card.get_text(' ', strip=True)[:120]
            a = card.find('a', href=True)
            out.append({'title': title[:200], 'author': '', 'isbn': isbn, 'date': date_near(card.get_text(' ', strip=True)),
                        'url': urljoin(base, a['href']) if a else base})
    return out


def date_near(text):
    m = re.search(r'(January|February|March|April|May|June|July|August|September|October|November|December)\s+\d{1,2},\s+20\d\d', text)
    if m:
        try:
            return dt.datetime.strptime(m.group(0), '%B %d, %Y').date().isoformat()
        except Exception:
            pass
    return ''


# ---------------------------------------------------------------- probe
CORE = {
    'pw_reviews': 'https://www.publishersweekly.com/pw/reviews/fiction.html',
    'kirkus_discover': 'https://www.kirkusreviews.com/discover-books/fiction',
    'kirkus_home': 'https://www.kirkusreviews.com/',
    'bookriot_home': 'https://bookriot.com/',
    'amazon_new_releases': 'https://www.amazon.com/gp/new-releases/books/',
    'edelweiss': 'https://www.edelweiss.plus/',
}


def probe():
    out = {'run': dt.datetime.utcnow().isoformat(timespec='seconds') + 'Z', 'core': {}, 'publishers': {}, 'authors': {}}

    def one(url):
        try:
            r = get(url, tries=2)
            soup = BeautifulSoup(r.text, 'html.parser')
            scripts = [s.get('src') for s in soup.find_all('script') if s.get('src')]
            apis = sorted(set(re.findall(r'["\'](/?(?:api|wp-json|graphql|_next/data|search)/[^"\'\s]{2,80})["\']', r.text)))[:25]
            return {'status': 'ok', 'final_url': r.url, 'bytes': len(r.text), 'jsonld_books': len(jsonld_books(soup, r.url)),
                    'isbn_links': len(link_books(soup, r.url)), 'isbn_mentions': len(set(ISBN13.findall(r.text))),
                    'title': (soup.title.string or '').strip()[:120] if soup.title else '', 'api_hints': apis,
                    'script_count': len(scripts)}
        except Exception as e:
            return {'status': f'error: {e}'}

    for k, u in CORE.items():
        out['core'][k] = one(u)
    for p in rows('sources/publishers.csv'):
        out['publishers'][p['publisher']] = {'url': p['releases_page'], **one(p['releases_page'])}
        time.sleep(1)
    for a in rows('sources/authors.csv'):
        out['authors'][a['author']] = {'url': a['website'], **one(a['website'])}
    save('data/status.json', out)
    ok = sum(1 for v in out['publishers'].values() if v['status'] == 'ok')
    print('core:', {k: v['status'] for k, v in out['core'].items()})
    print(f'publishers ok {ok}/{len(out["publishers"])}')


# ---------------------------------------------------------------- Publishers Weekly
PW_CATS = ['fiction', 'mystery-thriller', 'sci-fi-fantasy-horror', 'romance-erotica', 'comics', 'poetry',
           'inspirational-fiction', 'nonfiction', 'lifestyle', 'religion', 'childrens']


def pw(max_pages=120, back_days=150):
    path = 'data/pw/reviews.json'
    db = {r['key']: r for r in load(path, [])}
    stop_before = (TODAY - dt.timedelta(days=back_days)).isoformat()
    added = 0
    for cat in PW_CATS:
        for page in range(1, max_pages + 1):
            url = f'https://www.publishersweekly.com/pw/reviews/{cat}.html' + (f'?page={page}' if page > 1 else '')
            try:
                # PW has served GitHub a stale cached listing (byte-identical a week later): bust the cache
                r = get(url + ('&' if '?' in url else '?') + 'nc=' + TODAY.isoformat(), headers={'Cache-Control': 'no-cache', 'Pragma': 'no-cache'})
            except Exception as e:
                print('pw', cat, page, e); break
            soup = BeautifulSoup(r.text, 'html.parser')
            items = soup.select('.category-reviews-item')
            if not items:
                break
            oldest = '9999'
            for it in items:
                kids = [c for c in it.children if getattr(c, 'name', None)]
                title = kids[0].get_text(' ', strip=True) if kids else ''
                byline = kids[1].get_text(' ', strip=True) if len(kids) > 1 else ''
                body = it.select_one('.category-reviews-body')
                bt = body.get_text(' ', strip=True) if body else ''
                mons = re.findall(r'\((Jan|Feb|Mar|Apr|May|June|July|Aug|Sept|Oct|Nov|Dec)\.?\)', bt)
                rv = re.search(r'Reviewed on (\d+)/(\d+)/(\d+)', bt)
                rd = f'{rv.group(3)}-{int(rv.group(1)):02d}-{int(rv.group(2)):02d}' if rv else ''
                oldest = min(oldest, rd or oldest)
                isbns = [norm_isbn(x) for x in re.findall(r'ISBN\s*([\d-]{13,17})', byline)]
                isbns = [x for x in isbns if x]
                author, publisher = '', ''
                m = re.match(r'(.*?)\.\s+([^,]+),', byline)
                if m:
                    author, publisher = m.group(1).strip(), m.group(2).strip()
                pub_m = MONTHS.get(mons[-1]) if mons else None
                pub_ym = ''
                if pub_m and rd:
                    ry, rm = int(rd[:4]), int(rd[5:7])
                    y = ry + 1 if pub_m < rm - 2 else ry
                    pub_ym = f'{y}-{pub_m:02d}'
                star = bool(it.select_one('img[src*="star"], [class*="star"]'))
                link = ''
                for a in it.find_all('a', href=True):
                    if ISBN13.search(a['href']):
                        link = urljoin(url, a['href']); break
                key = isbns[0] if isbns else slug(title + '-' + author)
                rec = {'key': key, 'title': title, 'author': author, 'publisher': publisher, 'isbns': isbns,
                       'pub_month': pub_ym, 'reviewed': rd, 'starred': star, 'category': cat, 'url': link, 'byline': byline}
                if key not in db:
                    added += 1
                db[key] = {**db.get(key, {}), **rec}
            if oldest < stop_before:
                break
            time.sleep(0.7)
        print('pw', cat, 'pages', page)
    save(path, sorted(db.values(), key=lambda r: (r.get('pub_month', ''), r['title'])))
    print('pw reviews total', len(db), 'new', added)


# ---------------------------------------------------------------- discovery of releases pages
CANDIDATES = ['/coming-soon/', '/coming-soon', '/forthcoming/', '/forthcoming', '/books/forthcoming/', '/collections/forthcoming',
              '/collections/coming-soon', '/new-releases/', '/new-releases', '/books/coming-soon/', '/upcoming/', '/books/upcoming',
              '/catalog/forthcoming', '/books/', '/books', '/catalog/', '/new-and-upcoming/', '/new-forthcoming/', '/']


def discover():
    from urllib.parse import urlparse
    out = {}
    for p in rows('sources/publishers.csv'):
        u = urlparse(p['releases_page'])
        root = f'{u.scheme}://{u.netloc}'
        tried = []
        for path in [u.path or '/'] + CANDIDATES:
            url = root + path
            try:
                r = get(url, tries=1, timeout=8)
                n = len(set(ISBN13.findall(r.text)))
                tried.append({'url': r.url, 'isbns': n, 'bytes': len(r.text)})
                if n >= 8:
                    break
            except Exception as e:
                tried.append({'url': url, 'error': str(e)})
                if 'Timeout' in str(e) or '403' in str(e):
                    if sum(1 for t in tried if 'error' in t) >= 3:
                        break
            time.sleep(0.3)
        good = sorted([t for t in tried if t.get('isbns')], key=lambda t: -t['isbns'])
        out[p['publisher']] = {'best': good[0]['url'] if good else '', 'best_isbns': good[0]['isbns'] if good else 0, 'tried': tried}
        print('discover', p['publisher'], out[p['publisher']]['best'], out[p['publisher']]['best_isbns'], flush=True)
    save('data/discover.json', out)


def kirkus_probe():
    base = 'https://www.kirkusreviews.com'
    tries = ['/api/v1/search/books/?q=&page=1', '/api/v1/search/books/', '/search/books/?q=january',
             '/api/v1/search/books/?sort=coming_soon', '/api/v1/discover-books/?genre=fiction&sort=coming_soon',
             '/discover-books/fiction?sort=coming_soon', '/book-reviews/fiction/']
    out = {}
    for t in tries:
        try:
            r = S.get(base + t, timeout=30, headers={'Accept': 'application/json, text/html'})
            out[t] = {'status': r.status_code, 'type': r.headers.get('content-type', ''), 'head': r.text[:3000]}
        except Exception as e:
            out[t] = {'error': str(e)}
    save('data/kirkus_probe.json', out)


# ---------------------------------------------------------------- Book Riot (public posts)
BR_SEARCHES = ['new books', 'new releases', 'most anticipated', 'book radar', 'out this week', 'new fantasy', 'new mystery',
               'new romance', 'new horror', 'new nonfiction', 'new science fiction', 'new YA', 'debut']


def isbn10_to_13(s):
    s = re.sub(r'[^\dX]', '', s.upper())
    if len(s) != 10:
        return ''
    core = '978' + s[:9]
    tot = sum((1 if i % 2 == 0 else 3) * int(c) for i, c in enumerate(core))
    return core + str((10 - tot % 10) % 10)


def br_books(html, base):
    """Books mentioned in one Book Riot post: ISBNs from buy links, title/author from the nearest heading or bold text."""
    soup = BeautifulSoup(html, 'html.parser')
    out, seen, seen_ctx = [], set(), set()
    for a in soup.find_all('a', href=True):
        h = a['href']
        isbn = ''
        m = ISBN13.search(h)
        if m:
            isbn = norm_isbn(m.group(1))
        else:
            m = re.search(r'amazon\.[a-z.]+/(?:[^/]+/)?(?:dp|gp/product)/(\d{9}[\dX])', h)
            if m:
                isbn = isbn10_to_13(m.group(1))
        if not isbn or isbn in seen:
            continue
        seen.add(isbn)
        ctx = a.find_parent(['p', 'li', 'figure', 'div']) or a
        if id(ctx) in seen_ctx:
            continue
        seen_ctx.add(id(ctx))
        head = a.find_previous(['h2', 'h3', 'h4'])
        bold = ctx.find(['strong', 'b', 'em']) if ctx else None
        label = (bold.get_text(' ', strip=True) if bold else '') or a.get_text(' ', strip=True) or (head.get_text(' ', strip=True) if head else '')
        title, author = label, ''
        m = re.match(r'(.+?)\s+by\s+(.+)$', label)
        if m:
            title, author = m.group(1), m.group(2)
        out.append({'isbn': isbn, 'title': title.strip(' "“”')[:200], 'author': author.strip()[:120], 'link': h})
    return out


def bookriot(days=45):
    path = 'data/bookriot/mentions.json'
    db = {r['key']: r for r in load(path, [])}
    after = (TODAY - dt.timedelta(days=days)).isoformat() + 'T00:00:00'
    posts = {}
    for q in BR_SEARCHES:
        for page in range(1, 4):
            url = (f'https://bookriot.com/wp-json/wp/v2/posts?search={requests.utils.quote(q)}&after={after}'
                   f'&per_page=50&page={page}&_fields=id,date,link,title,content')
            try:
                r = get(url, tries=3, timeout=75)
                arr = r.json()
            except Exception as e:
                print('bookriot', q, page, e); break
            if not isinstance(arr, list) or not arr:
                break
            for p in arr:
                posts[p['id']] = p
            if len(arr) < 50:
                break
            time.sleep(0.5)
    if not posts:  # fallback: RSS
        try:
            soup = BeautifulSoup(get('https://bookriot.com/feed/').text, 'xml')
            for i, it in enumerate(soup.find_all('item')):
                posts[f'rss{i}'] = {'date': it.pubDate.text if it.pubDate else '', 'link': it.link.text,
                                    'title': {'rendered': it.title.text}, 'content': {'rendered': (it.find('content:encoded') or it.description).text}}
        except Exception as e:
            print('bookriot rss', e)
    added = 0
    for p in posts.values():
        ptitle = BeautifulSoup(p['title']['rendered'], 'html.parser').get_text()
        for b in br_books(p['content']['rendered'], p['link']):
            key = b['isbn']
            ment = {'post_title': ptitle, 'post_url': p['link'], 'post_date': str(p.get('date', ''))[:10]}
            if key not in db:
                db[key] = {'key': key, 'isbn': b['isbn'], 'title': b['title'], 'author': b['author'], 'posts': []}
                added += 1
            if ment['post_url'] not in [m['post_url'] for m in db[key]['posts']]:
                db[key]['posts'].append(ment)
    save(path, sorted(db.values(), key=lambda r: r['title']))
    print('bookriot posts', len(posts), 'books', len(db), 'new', added)


# ---------------------------------------------------------------- publisher + author sites
def site_books(url, follow=2):
    """Books on a page and up to `follow` next pages."""
    found, pages = [], 0
    while url and pages <= follow:
        r = get(url)
        soup = BeautifulSoup(r.text, 'html.parser')
        books = jsonld_books(soup, r.url) or link_books(soup, r.url) or card_books(soup, r.url)
        for b in books:
            if not b['date']:
                a = next((x for x in soup.find_all('a', href=True) if b['isbn'] and b['isbn'] in x['href']), None)
                if a and a.parent:
                    b['date'] = date_near(a.parent.get_text(' ', strip=True))
        found += books
        pages += 1
        nxt = soup.find('a', attrs={'rel': 'next'}) or soup.find('a', string=re.compile(r'^\s*(Next|›|»)\s*$', re.I))
        url = urljoin(r.url, nxt['href']) if nxt and nxt.get('href') else None
        if url and not url.startswith('http'):
            url = None
        time.sleep(1)
    uniq = {}
    for b in found:
        uniq[b['isbn'] or slug(b['title'])] = b
    return list(uniq.values())


def sites(kind):
    src = 'sources/publishers.csv' if kind == 'publishers' else 'sources/authors.csv'
    name_k, url_k = ('publisher', 'releases_page') if kind == 'publishers' else ('author', 'website')
    report = {}
    for r in rows(src):
        name, url = r[name_k], r[url_k]
        try:
            books = site_books(url)
            save(f'data/{kind}/{slug(name)}.json', {'name': name, 'url': url, 'checked': TODAY.isoformat(), 'books': books})
            report[name] = f'ok {len(books)}'
        except Exception as e:
            report[name] = f'error: {e}'
        print(kind, name, report[name])
    save(f'data/{kind}/_report.json', {'checked': TODAY.isoformat(), 'results': report})


# ---------------------------------------------------------------- Locus forthcoming SF/F/H
MON3 = {m: i for i, m in enumerate(['Jan', 'Feb', 'Mar', 'Apr', 'May', 'Jun', 'Jul', 'Aug', 'Sep', 'Oct', 'Nov', 'Dec'], 1)}
LOCUS_CODES = {'h': 'horror', 'ya': 'young adult', 'nf': 'nonfiction', 'c': 'collection', 'oc': 'original collection', 'na': 'novella',
               'an': 'anthology', 'oa': 'original anthology', 'gn': 'graphic novel', 'x': 'media tie-in', 'v': 'paranormal romance',
               'om': 'omnibus', 'r': 'reprint', 'pm': 'poetry', 'b': 'biography'}


def locus():
    """Locus's "Selected Books by Author" forthcoming list (updated quarterly from the magazine).
    Lines read AUTHOR • Title • Publisher, Mon YYYY (codes). No ISBNs or days: month only."""
    url = 'https://locusmag.com/forthcomingbooks/'
    r = get(url)
    soup = BeautifulSoup(r.text, 'html.parser')
    body = soup.select_one('article .entry-content') or soup.select_one('article') or soup
    full = re.sub(r'\s+', ' ', body.get_text(' ').replace('\u00ad', ''))
    cover = re.search(r'from the (\w+) issue of Locus Magazine, covering ([A-Za-z]+ \d{4}) ?[–-] ?([A-Za-z]+ \d{4})', full)
    # one <li> per book; the title sits in <b>, so read each item as one line (a newline join would split it)
    lines = [li.get_text('').replace('\u00ad', '') for li in body.find_all('li')]
    if not lines:
        print('locus: no list items; page starts', full[:300])
    out = []
    for line in lines:
        line = re.sub(r'\s+', ' ', line).strip()
        m = re.match(r'^(.+?) • (.+?) • (.+?),\s*([A-Z][a-z]{2}) (\d{4})\s*\(([^)]*)\)\s*$', line)
        if not m:
            continue
        author, title, publisher, mon, year, codes = m.groups()
        if mon not in MON3:
            continue
        codes = [c.strip() for c in codes.split(',') if c.strip()]
        role = ''
        rm = re.search(r',\s*(ED\.|EDS\.|TR\.)$', author)
        if rm:
            role = rm.group(1).lower().rstrip('.')
            author = author[:rm.start()]
        author = re.sub(r'\s+', ' ', author).strip().title()
        author = re.sub(r'\bMc([a-z])', lambda x: 'Mc' + x.group(1).upper(), author)
        uk = bool(re.search(r'\bUK\b', publisher))
        out.append({'author': author, 'role': role, 'title': title.strip(), 'publisher': publisher.strip(), 'uk': uk,
                    'pub_month': f'{year}-{MON3[mon]:02d}', 'codes': codes,
                    'kinds': [LOCUS_CODES[c] for c in codes if c in LOCUS_CODES]})
    save('data/locus/forthcoming.json', {'checked': TODAY.isoformat(), 'url': url,
                                         'covers': ' – '.join(cover.groups()[1:]) if cover else '', 'books': out})
    print('locus', len(out), 'titles', cover.groups() if cover else '')


# ---------------------------------------------------------------- Library Journal Prepub Alert
LJ_MONTHS = ['January', 'February', 'March', 'April', 'May', 'June', 'July', 'August', 'September', 'October', 'November', 'December']


LJ_TAIL = re.compile(r'\.? ([A-Z][a-z]{2,3})\.? (\d{4})\. ISBN (97[89]\d{10})\.(?: (\d+)p\.)?(?: \$([\d.]+)\.)?\s*([A-Z][A-Z &/,-]+)?')


def lj_split(head):
    """Split 'A. B. (C, bk. 2). D' on '. ' outside parentheses."""
    out, cur, depth, i = [], '', 0, 0
    while i < len(head):
        ch = head[i]
        depth += (ch == '(') - (ch == ')')
        if ch == '.' and depth == 0 and head[i + 1:i + 2] == ' ' and not re.search(r'(?:^|\s)(?:St|Mt|Ft|Dr|Mr|Mrs|Ms)$', cur):
            out.append(cur.strip()); cur = ''; i += 2; continue
        cur += ch; i += 1
    if cur.strip():
        out.append(cur.strip().rstrip('.'))
    return [x for x in out if x]


def lj_parse(t):
    """One Prepub Alert line: 'Surname, Given [Init.]. Title. [(Series, bk. N).] Publisher. Mon. YYYY. ISBN ….'
    Initials ('Jance, J. A.', 'Patterson, James & J. D. Barker', 'Katz, Susan B. & Esther Shaya') are rejoined to the author."""
    m = LJ_TAIL.search(t)
    if not m:
        return None
    seg = lj_split(t[:m.start()])
    if len(seg) < 2:
        return None
    author, rest = seg[0], seg[1:]
    if ',' not in author and rest and rest[0].startswith('('):
        author, rest = '', seg  # no author on the line: it starts with the title
    def initials_only(x):
        return bool(re.fullmatch(r'(?:[A-Z]\.?\s*)+', x.strip()))
    while author and len(rest) > 2:
        last_tok = re.split(r'[ .]', author.strip())[-1]
        second = re.split(r' & | and ', author)[-1] if re.search(r' & | and ', author) else ''
        nxt = rest[0]
        if re.fullmatch(r'[A-Z]', last_tok) and (initials_only(nxt) or nxt.startswith('& ') or (second and initials_only(second))):
            author = author + '. ' + nxt; rest = rest[1:]
        else:
            break
    pub = rest[-1]
    mid = rest[:-1]
    series = ' '.join(x for x in mid if x.startswith('(')).strip('()')
    title = '. '.join(x for x in mid if not x.startswith('('))
    if not title:
        return None
    if re.search(r'(?:^|[ .])[A-Z]$', author):
        author += '.'
    mon, yr, isbn, pages, price, genre = m.groups()
    return author, title, series, pub, mon, yr, isbn, pages, price, genre


def lj(ahead=7):
    """Library Journal's monthly Prepub Alert posts: one per publication month, every title with ISBN, pages, price and LJ's genre."""
    path = 'data/lj/prepub.json'
    db = {r['isbn']: r for r in load(path, {'books': []}).get('books', [])}
    base = 'https://www.libraryjournal.com'
    want = []
    y, m = TODAY.year, TODAY.month
    for i in range(-1, ahead + 1):
        mm, yy = (m - 1 + i) % 12 + 1, y + (m - 1 + i) // 12
        want.append((LJ_MONTHS[mm - 1], yy, mm))
    links = set()
    try:
        r = get(base + '/section/prepub')
        links |= set(re.findall(r'/story/prepub/Prepub-Alert-[A-Za-z]+-\d{4}-Titles', r.text))
    except Exception as e:
        print('lj section', e)
    for name, yy, mm in want:
        links.add(f'/story/prepub/Prepub-Alert-{name}-{yy}-Titles')
    report = {}
    for path_ in sorted(links):
        m_ = re.search(r'Prepub-Alert-([A-Za-z]+)-(\d{4})-Titles', path_)
        if not m_ or m_.group(1) not in LJ_MONTHS:
            continue
        mm, yy = LJ_MONTHS.index(m_.group(1)) + 1, int(m_.group(2))
        if (yy, mm) not in [(w[1], w[2]) for w in want]:
            continue
        try:
            r = get(base + path_)
        except Exception as e:
            report[path_] = str(e); continue
        soup = BeautifulSoup(r.text, 'html.parser')
        body = soup.select_one('.article-content') or soup.select_one('article') or soup
        section, n = '', 0
        for el in body.find_all(['h2', 'h3', 'h4', 'p']):
            t = re.sub(r'\s+', ' ', el.get_text(' ', strip=True))
            if not t:
                continue
            if el.name in ('h2', 'h3', 'h4') or (t.isupper() and len(t) < 40 and 'ISBN' not in t):
                section = t.title(); continue
            rec = lj_parse(t)
            if not rec:
                continue
            author, title, series, pub, mon, yr, isbn, pages, price, genre = rec
            db[isbn] = {'isbn': isbn, 'author': ' '.join(reversed(author.split(', ', 1))) if ', ' in author else author, 'title': title,
                        'series': series, 'publisher': pub, 'pub_month': f'{yr}-{MON3.get(mon[:3], mm):02d}', 'pages': int(pages) if pages else None,
                        'price': price, 'lj_genre': (genre or '').strip().title(), 'section': section,
                        'url': base + path_, 'seen': TODAY.isoformat()}
            n += 1
        report[path_] = n
        time.sleep(1)
    keep = (TODAY - dt.timedelta(days=120)).isoformat()[:7]
    books = sorted([b for b in db.values() if b['pub_month'] >= keep], key=lambda b: (b['pub_month'], b['title']))
    save(path, {'checked': TODAY.isoformat(), 'posts': report, 'books': books})
    print('lj', len(books), report)


# ---------------------------------------------------------------- Kirkus (per-ISBN lookups)
def kirkus(cap=200, recheck_days=14):
    """Kirkus's book search is server-rendered: look up forthcoming ISBNs that other sources found,
    and record the review link, pub date, verdict and the Kirkus Star. Cached in data/kirkus/lookups.json."""
    path = 'data/kirkus/lookups.json'
    cache = load(path, {})
    lo, hi = (TODAY - dt.timedelta(days=21)).isoformat()[:7], (TODAY + dt.timedelta(days=75)).isoformat()[:7]
    cand = {}
    for r in load('data/pw/reviews.json', []):
        if lo <= (r.get('pub_month') or '') <= hi:
            for i in r.get('isbns', [])[:1]:
                cand[i] = r['pub_month']
    for b in load('data/lj/prepub.json', {}).get('books', []):
        if lo <= b['pub_month'] <= hi:
            cand[b['isbn']] = b['pub_month']
    for f in sorted(os.listdir('data/publishers')) if os.path.isdir('data/publishers') else []:
        if f.endswith('.json') and not f.startswith('_'):
            for bk in load('data/publishers/' + f, {}).get('books', []):
                if bk.get('isbn') and lo <= (bk.get('date') or '')[:7] <= hi:
                    cand[bk['isbn']] = bk['date'][:7]
    stale = (TODAY - dt.timedelta(days=recheck_days)).isoformat()
    todo = [i for i in sorted(cand, key=lambda i: cand[i]) if i not in cache or (not cache[i].get('url') and cache[i].get('checked', '') < stale)
            or (cache[i].get('url') and not cache[i].get('review') and cache[i].get('checked', '') < stale)]
    done = found = 0
    base = 'https://www.kirkusreviews.com'
    for isbn in todo[:cap]:
        rec = {'checked': TODAY.isoformat()}
        try:
            r = get(f'{base}/search/books/?q={isbn}', tries=2)
            hrefs = list(dict.fromkeys(re.findall(r'href="(/book-reviews/[^"#?]+/)"', r.text)))
            if len(hrefs) == 1:
                rec['url'] = base + hrefs[0]
                time.sleep(2)
                p = get(rec['url'], tries=2)
                # a review page also carries the next reviews below it (each with its own cover, star and verdict):
                # read only the first block, the one for this book
                ps = BeautifulSoup(p.text, 'html.parser')
                main = ps.select_one('.right-col-book-review')
                row = main.parent if main else None
                cov = row.select_one('.sticky-book-cover-row .cover-container') if row else None
                mtxt = main.get_text('\n') if main else ''
                im = re.search(r'ISBN:\s*([\d-]{10,17})', mtxt)
                if im and im.group(1).replace('-', '') == isbn:
                    rec['star'] = bool(cov and 'kirkus-star' in (cov.get('class') or []))
                    vt = main.select_one('p.title.count')
                    rec['verdict'] = vt.get_text(strip=True).title() if vt and re.fullmatch(r'(GET|SKIP|BORROW) IT', vt.get_text(strip=True)) else ''
                    pm = re.search(r'Pub Date:\s*([A-Z][a-z]{2,4}\.? \d{1,2}, \d{4})', re.sub(r'\s+', ' ', mtxt))
                    rec['pub_date'] = pm.group(1) if pm else ''
                    rec['review'] = True
                    found += 1
                else:
                    rec.pop('url')
        except Exception as e:
            if '403' in str(e) or '429' in str(e):  # Kirkus is turning us away: stop for this run, keep what we have
                print('kirkus stopped after', done, 'lookups:', e)
                break
            rec['error'] = str(e)
        cache[isbn] = rec
        done += 1
        time.sleep(3)
    save(path, cache)
    print('kirkus looked up', done, 'of', len(todo), 'pending; reviews found', found, '; cached', len(cache),
          'with review', sum(1 for v in cache.values() if v.get('review')), 'starred', sum(1 for v in cache.values() if v.get('star')))


if __name__ == '__main__':
    what = sys.argv[1] if len(sys.argv) > 1 else 'all'
    if what in ('probe', 'all'):
        probe()
    if what in ('pw', 'all'):
        pw()
    if what in ('bookriot', 'all'):
        bookriot()
    if what in ('publishers', 'all'):
        sites('publishers')
    if what in ('discover',):
        discover(); kirkus_probe()
    if what in ('authors', 'all'):
        sites('authors')
    for name, fn in (('locus', locus), ('lj', lj), ('kirkus', kirkus)):  # kirkus last: it looks up ISBNs the others found
        if what in (name, 'all', 'lists'):
            try:
                fn()
            except Exception as e:  # one list failing must not lose the others
                print(name, 'failed:', e)
