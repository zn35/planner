"""Open every fly-shop report page in a real (headless) browser and save its visible text.

Runs on GitHub Actions before each fly-report refresh. For each unique URL in fly-reports.json it writes
shop-pages/<slug>.txt (the page text as a reader sees it) and records the outcome in shop-pages/status.json:
  {url: {"ok": bool, "fetched": ISO time, "file": name, "chars": n, "dates": [...], "error": str|null, "last_ok": ISO}}
The refresher reads these files instead of fetching pages itself, so pages that need JavaScript or show a
"verifying your browser" screen are handled here, the same way every time.
"""
import json, re, time, datetime as dt
from pathlib import Path
from playwright.sync_api import sync_playwright

ROOT = Path(__file__).resolve().parent.parent
OUT = ROOT / 'shop-pages'
OUT.mkdir(exist_ok=True)
CHALLENGE = re.compile(r'(verif|one moment|just a moment|checking your browser|please wait)', re.I)
DATE_PATTERNS = [
    r'\b\d{1,2}[/-]\d{1,2}[/-]20\d\d\b',
    r'\b(?:Jan|Feb|Mar|Apr|May|Jun|Jul|Aug|Sep|Sept|Oct|Nov|Dec)[a-z]*\.?\s+\d{1,2}(?:st|nd|rd|th)?,?\s+20\d\d\b',
    r'\b20\d\d-\d\d-\d\d\b',
    r'\b\d{1,2}/\d{1,2}/\d\d\b',          # Orvis: "Last Updated: 12/7/26"
]

HTTP1_HOSTS = ('rockymtanglers.com',)

# Shops that post each report as a new page (the URL changes every time). The entry in fly-reports.json keeps a
# stable listing URL; before fetching, it is resolved to the newest matching post. Sources, tried in order:
# the WordPress API (gives publish and last-edited dates), the category RSS feed, then the listing pages' HTML.
LATEST = {
    'https://thedriftflyshop.com/category/pueblo-tailwater/': {
        'site': 'https://thedriftflyshop.com', 'category': 'pueblo-tailwater',
        'pages': ['https://thedriftflyshop.com/category/pueblo-tailwater/',
                  'https://thedriftflyshop.com/pueblo-tailwater-fishing-report/'],
        'want': re.compile(r'tailwater|pueblo', re.I),   # skip monthly roundups and other rivers
    },
}

def _wp_api(req, cfg):
    r = req.get(f"{cfg['site']}/wp-json/wp/v2/categories?slug={cfg['category']}&_fields=id", timeout=30000)
    if not r.ok: raise RuntimeError(f'categories {r.status}')
    cats = r.json()
    if not cats: raise RuntimeError('category not found')
    r = req.get(f"{cfg['site']}/wp-json/wp/v2/posts?categories={cats[0]['id']}&per_page=10&orderby=date&order=desc"
                f"&_fields=date,modified,link,title", timeout=30000)
    if not r.ok: raise RuntimeError(f'posts {r.status}')
    posts = [{'url': x['link'], 'title': re.sub(r'<[^>]+>', '', x['title']['rendered']),
              'published': x['date'], 'modified': x['modified']} for x in r.json()]
    return posts

def _wp_rss(req, cfg):
    import xml.etree.ElementTree as ET
    r = req.get(f"{cfg['site']}/category/{cfg['category']}/feed/", timeout=30000)
    if not r.ok: raise RuntimeError(f'feed {r.status}')
    root = ET.fromstring(r.body())
    out = []
    for it in root.iter('item'):
        d = it.findtext('pubDate') or ''
        try: d = dt.datetime.strptime(d, '%a, %d %b %Y %H:%M:%S %z').isoformat()
        except Exception: pass
        out.append({'url': it.findtext('link'), 'title': it.findtext('title') or '', 'published': d, 'modified': None})
    return out

def _html_lists(ctx, cfg):
    best = []
    for u in cfg['pages']:
        pg = ctx.new_page()
        try:
            pg.goto(u, wait_until='domcontentloaded', timeout=45000)
            links = pg.evaluate("""() => [...document.querySelectorAll('article a, h2 a, h3 a, .entry-title a, li a')]
                .map(a => ({url: a.href, title: (a.innerText||'').trim()}))""")
            seen, posts = set(), []
            for l in links:
                if l['url'] in seen or not l['url'].startswith(cfg['site']) or '/category/' in l['url'] or not l['title']: continue
                if not re.search(r'report', l['title'], re.I): continue
                seen.add(l['url']); posts.append({**l, 'published': None, 'modified': None})
            if posts and not best: best = posts
        except Exception: pass
        finally: pg.close()
    if not best: raise RuntimeError('no posts found on listing pages')
    return best

def resolve_latest(ctx, cfg):
    """Newest matching post as {url, title, published, modified, source}."""
    errs = []
    for name, fn in (('api', lambda: _wp_api(ctx.request, cfg)), ('rss', lambda: _wp_rss(ctx.request, cfg)),
                     ('html', lambda: _html_lists(ctx, cfg))):
        try:
            posts = [x for x in fn() if x.get('url') and cfg['want'].search(x.get('title') or '')]
            if posts: return {**posts[0], 'source': name}
            errs.append(f'{name}: no matching posts')
        except Exception as e:
            errs.append(f'{name}: {str(e)[:80]}')
    raise RuntimeError('could not find the latest post (' + '; '.join(errs) + ')')

def slug(url):
    s = re.sub(r'^https?://(www\.)?', '', url).rstrip('/')
    return re.sub(r'[^A-Za-z0-9]+', '-', s).strip('-')[:120]

def title(page):
    # A page that redirects while loading makes title() fail mid-navigation; let it settle and ask again.
    for _ in range(5):
        try: return page.title() or ''
        except Exception:
            try: page.wait_for_load_state('domcontentloaded', timeout=15000)
            except Exception: pass
            page.wait_for_timeout(1500)
    return ''

def now():
    return dt.datetime.now(dt.timezone.utc).isoformat(timespec='seconds')

def main():
    reports = json.loads((ROOT / 'fly-reports.json').read_text())
    urls = sorted({e['url'] for shops in reports['rivers'].values() for e in shops})
    status_path = OUT / 'status.json'
    old = json.loads(status_path.read_text()) if status_path.exists() else {}
    status = {}
    with sync_playwright() as p:
        # Most sites: a normal browser. Sites listed in HTTP1_HOSTS drop HTTP/2 connections from headless
        # Chrome, so they get a second browser limited to HTTP/1.1.
        browser = p.chromium.launch()
        browser1 = p.chromium.launch(args=['--disable-http2'])
        mk = lambda b: b.new_context(
            user_agent='Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0 Safari/537.36',
            viewport={'width': 1280, 'height': 1600}, locale='en-US', timezone_id='America/Denver')
        ctx, ctx1 = mk(browser), mk(browser1)
        for url in urls:
            rec = {'ok': False, 'fetched': now(), 'file': f'{slug(url)}.txt', 'chars': 0, 'dates': [], 'error': None}
            page = (ctx1 if any(h in url for h in HTTP1_HOSTS) else ctx).new_page()
            target, header = url, ''
            try:
                if url in LATEST:
                    post = resolve_latest(ctx, LATEST[url])
                    target = post['url']
                    rec.update(resolved=post['url'], post_title=post['title'], published=post['published'],
                               modified=post['modified'], source=post['source'])
                    header = (f"LATEST POST: {post['url']}\nPOST TITLE: {post['title']}\nPUBLISHED: {post['published']}\n"
                              f"LAST EDITED: {post['modified']}\nFOUND VIA: {post['source']}\n")
                for attempt in range(2):
                    try:
                        page.goto(target, wait_until='domcontentloaded', timeout=45000); break
                    except Exception:
                        if attempt: raise
                        time.sleep(5)
                for _ in range(20):   # wait out "verifying your browser" screens (up to ~40 s)
                    if not CHALLENGE.search(title(page)): break
                    page.wait_for_timeout(2000)
                try: page.wait_for_load_state('networkidle', timeout=15000)
                except Exception: pass
                page.wait_for_timeout(2000)
                text = page.evaluate('document.body ? document.body.innerText : ""') or ''
                text = re.sub(r'\n{3,}', '\n\n', text).strip()
                if CHALLENGE.search(title(page)) or len(text) < 400:
                    raise RuntimeError(f'page did not load (title: {title(page)!r}, {len(text)} chars)')
                (OUT / rec['file']).write_text(f'URL: {url}\n{header}FETCHED: {rec["fetched"]}\nTITLE: {title(page)}\n\n{text}\n')
                found = []
                for pat in DATE_PATTERNS:
                    found += [m.group(0) for m in re.finditer(pat, text[:8000], re.I)]
                rec.update(ok=True, chars=len(text), dates=found[:8], last_ok=rec['fetched'])
            except Exception as e:
                rec['error'] = str(e)[:300]
                prev = old.get(url, {})
                if prev.get('last_ok'): rec['last_ok'] = prev['last_ok']
            finally:
                page.close()
            status[url] = rec
            print('OK  ' if rec['ok'] else 'FAIL', url, rec['dates'][:3] if rec['ok'] else rec['error'])
        browser.close(); browser1.close()
    status_path.write_text(json.dumps(status, indent=1) + '\n')

if __name__ == '__main__':
    main()
