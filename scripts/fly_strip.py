"""Build fly-strip.json: the small slice of fly-history.jsonl the planner's weekly food strip needs.

The page loads this file after the fly table is drawn, so it never delays the table. It keeps only recent reports
(enough for the weeks shown plus the 21 days a report can carry forward), and only the fields the strip uses:
  {"built": ISO time, "rivers": {river: [{"d": report date, "s": shop, "h": {food: role} or null, "f": [[fly type, pattern]]}]}}
"h" is null when the saved report has no hatch line (it was saved before hatch lines existed).

  python scripts/fly_strip.py
"""
import datetime as dt, json
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
WEEKS, CARRY = 8, 21          # weeks the page can show, days a report can carry forward

def main():
    rows = [json.loads(l) for l in (ROOT / 'fly-history.jsonl').read_text().splitlines() if l.strip()]
    cutoff = (dt.date.today() - dt.timedelta(days=WEEKS * 7 + CARRY + 7)).isoformat()
    latest = {}
    for r in rows:   # the newest version of each report (a shop's later edit replaces the first version)
        if r['date'] < cutoff: continue
        k = (r['river'], r['shop'], r['date'])
        if k not in latest or r.get('revision', 1) >= latest[k].get('revision', 1): latest[k] = r
    out = {}
    for (river, shop, date), r in sorted(latest.items(), key=lambda x: (x[0][0], x[0][2], x[0][1])):
        h = None if r.get('hatches') is None else {x['bug']: x['role'] for x in r['hatches']}
        out.setdefault(river, []).append({'d': date, 's': shop, 'h': h, 'f': [[f.get('type'), f['pattern']] for f in r.get('flies') or []]})
    (ROOT / 'fly-strip.json').write_text(json.dumps({'built': dt.datetime.now(dt.timezone.utc).isoformat(timespec='seconds'),
                                                    'rivers': out}, ensure_ascii=False, separators=(',', ':')) + '\n')
    print(f'fly-strip.json: {sum(len(v) for v in out.values())} reports, {len(out)} rivers')

if __name__ == '__main__':
    main()
