"""Keep an add-only history of every fly-shop report the planner has shown: fly-history.jsonl.

One JSON object per line, one line per report version, oldest first:
  {"river", "shop", "date" (the shop's report date), "first_seen" (when the planner first had it, ISO time),
   "url", "report_url" (the exact post, when the shop posts each report as a new page), "water", "conditions",
   "hatches", "flies", "revision" (1 for the first version of a report; 2+ if the shop edited it later)}
From Dec 23, 2026 on, each new line also carries "text": the full text of the shop's page as the fetcher saved it
for that refresh (shop-pages/<file>, including the site's menus and footer), and "text_fetched" (when it was saved).
"text" is null if the fetcher couldn't open the page that time.
Rows added by hand from a shop's own archive (reports from before the planner tracked that shop) carry
"archived": true, "first_seen": null and, when the shop shows it, "edited" (the shop's last-updated date).

Lines are never changed or removed. A new line is added when a shop has a report with a new date, or when a report
with the same date changes its flies, hatches, water or conditions (the shop edited it): then revision goes up.

  python scripts/fly_history.py            add whatever the current fly-reports.json has that the history lacks
  python scripts/fly_history.py --backfill rebuild the history from every saved version of fly-reports.json in git
"""
import json, subprocess, sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
HIST = ROOT / 'fly-history.jsonl'
FIELDS = ('water', 'conditions', 'hatches', 'flies')

def git(*a):
    return subprocess.run(['git', *a], cwd=ROOT, capture_output=True, text=True, check=True).stdout

def content(e):
    return {k: e.get(k) for k in FIELDS}

def same(old, new):
    # Fields added to the format later (hatches) don't count as an edit when the old version lacked them.
    return all(old.get(k) == new.get(k) for k in FIELDS if old.get(k) is not None or k != 'hatches')

def page_text(status, url):
    rec = (status or {}).get(url) or {}
    f = ROOT / 'shop-pages' / rec.get('file', '')
    if not rec.get('ok') or not rec.get('file') or not f.exists(): return None, None
    return f.read_text(), rec.get('fetched')

def report_urls(status):
    return {u: r.get('resolved') for u, r in (status or {}).items() if r.get('resolved')}

def add(rows, reports, seen, resolved, backfill=False):
    """Append new report versions from one fly-reports.json snapshot; returns how many were added."""
    last = {}
    for i, r in enumerate(rows): last[(r['river'], r['shop'], r['date'])] = i
    n = 0
    for river, shops in reports.get('rivers', {}).items():
        for e in shops:
            if not e.get('date'): continue
            key = (river, e['shop'], e['date'])
            if key in last:
                old = rows[last[key]]
                if same(old, e):
                    if backfill and old.get('hatches') is None and e.get('hatches') is not None:
                        old['hatches'] = e['hatches']   # filled in from the same report, not an edit
                    if backfill and not old.get('report_url') and resolved.get(e.get('url')):
                        old['report_url'] = resolved[e['url']]
                    continue
                rev = old.get('revision', 1) + 1
            else:
                rev = 1
            row = {'river': river, 'shop': e['shop'], 'date': e['date'], 'first_seen': seen, 'url': e.get('url'),
                   'report_url': resolved.get(e.get('url')), **content(e), 'revision': rev}
            rows.append(row); last[key] = len(rows) - 1; n += 1
    return n

def load():
    if not HIST.exists(): return []
    return [json.loads(l) for l in HIST.read_text().splitlines() if l.strip()]

def save(rows):
    HIST.write_text(''.join(json.dumps(r, ensure_ascii=False) + '\n' for r in rows))

def backfill():
    rows = []
    for line in git('log', '--reverse', '--format=%H %cI', '--', 'fly-reports.json').splitlines():
        sha, when = line.split(' ', 1)
        try: snap = json.loads(git('show', f'{sha}:fly-reports.json'))
        except Exception: continue
        try: status = json.loads(git('show', f'{sha}:shop-pages/status.json'))
        except Exception: status = {}
        add(rows, snap, when, report_urls(status), backfill=True)
    save(rows)
    print(f'backfilled {len(rows)} report versions')

def update():
    rows = load()
    snap = json.loads((ROOT / 'fly-reports.json').read_text())
    try: status = json.loads((ROOT / 'shop-pages' / 'status.json').read_text())
    except Exception: status = {}
    when = git('log', '-1', '--format=%cI', '--', 'fly-reports.json').strip()
    n = add(rows, snap, when, report_urls(status))
    for r in rows[len(rows)-n:]:
        r['text'], r['text_fetched'] = page_text(status, r['url'])
    if n:
        # Append only: write the existing lines back unchanged and add the new ones at the end.
        with HIST.open('a') as f:
            for r in rows[-n:]: f.write(json.dumps(r, ensure_ascii=False) + '\n')
    print(f'added {n} new report versions ({len(rows)} total)')

if __name__ == '__main__':
    backfill() if '--backfill' in sys.argv else update()
