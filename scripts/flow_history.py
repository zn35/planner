"""Build flow-history.json: for each river, percentiles of daily mean flow by week of the year.

For week k (rows 0..52) the window is every daily value from the last 20 complete calendar years whose
day of year is within 7 days of the week's center (day 7k+3, counting Jan 1 as 0, wrapping at year end).
The page finds today's row with floor(day_of_year / 7) and interpolates between the stored percentiles.
Run by .github/workflows/flow-history.yml every week. Standard library only.
"""
import json, sys, time, urllib.request, urllib.parse, datetime

RIVERS = {  # id: (source, gauge) -- the same gauges the planner charts
    'deckers': ('usgs', '06701900'), 'blue': ('usgs', '09050700'), 'williamsfork': ('usgs', '09038500'),
    'pueblo': ('usgs', '07099970'), 'cheesman': ('dwr', 'PLACHECO'), 'elevenmile': ('dwr', 'PLAGEOCO'),
    'dreamstream': ('dwr', 'PLAHARCO'), 'sbc': ('dwr', 'BOCBGRCO'), 'bigt': ('dwr', 'BTBLESCO'),
}
P = list(range(0, 101, 5))
WIN = 7

def get(url, tries=4):
    for k in range(tries):
        try:
            req = urllib.request.Request(url, headers={'User-Agent': 'tailwater-planner (github.com/zn35/planner)'})
            with urllib.request.urlopen(req, timeout=120) as r:
                return json.load(r)
        except Exception as e:
            if k == tries - 1: raise
            print('  retry after', e, file=sys.stderr); time.sleep(5 * (k + 1))

def usgs_daily(site, y0, y1):
    q = urllib.parse.urlencode({'f': 'json', 'monitoring_location_id': 'USGS-' + site, 'parameter_code': '00060',
        'statistic_id': '00003', 'properties': 'time,value', 'skipGeometry': 'true', 'limit': '10000',
        'time': f'{y0}-01-01/{y1}-12-31'})
    url = 'https://api.waterdata.usgs.gov/ogcapi/v1/collections/daily/items?' + q
    out = {}
    while url:
        j = get(url)
        for f in j.get('features', []):
            p = f.get('properties', {})
            try: out[p['time'][:10]] = float(p['value'])
            except (TypeError, ValueError, KeyError): pass
        url = next((l['href'] for l in j.get('links', []) if l.get('rel') == 'next'), None)
    return out

def dwr_daily(abbrev, y0, y1):
    out, page = {}, 1
    while True:
        q = urllib.parse.urlencode({'format': 'json', 'abbrev': abbrev, 'min-measDate': f'01/01/{y0}',
            'max-measDate': f'12/31/{y1}', 'fields': 'measDate,value', 'pageSize': '50000', 'pageIndex': str(page)})
        j = get('https://dwr.state.co.us/Rest/GET/api/v2/surfacewater/surfacewatertsday/?' + q)
        for r in j.get('ResultList', []):
            if r.get('value') is not None: out[r['measDate'][:10]] = float(r['value'])
        if page >= int(j.get('PageCount') or 1): break
        page += 1
    return out

def quantiles(xs):
    xs = sorted(xs); n = len(xs); res = []
    for p in P:
        h = (n - 1) * p / 100; lo = int(h); hi = min(lo + 1, n - 1)
        res.append(round(xs[lo] + (xs[hi] - xs[lo]) * (h - lo), 1))
    return res

def main():
    this = datetime.date.today().year
    y0, y1 = this - 20, this - 1
    doc = {'updated': datetime.date.today().isoformat(), 'years': f'{y0}–{y1}', 'window_days': WIN, 'p': P, 'rivers': {}}
    for rid, (src, gid) in RIVERS.items():
        try:
            daily = usgs_daily(gid, y0, y1) if src == 'usgs' else dwr_daily(gid, y0, y1)
        except Exception as e:
            print(f'{rid}: FAILED {e}', file=sys.stderr); continue
        by_doy = [[] for _ in range(366)]
        for d, v in daily.items():
            if v < 0: continue
            t = datetime.date.fromisoformat(d)
            by_doy[min((t - datetime.date(t.year, 1, 1)).days, 364)].append(v)
        rows = []
        for k in range(53):
            c = 7 * k + 3
            vals = [v for off in range(-WIN, WIN + 1) for v in by_doy[(c + off) % 365]]
            rows.append(quantiles(vals) if len(vals) >= 30 else None)
        if sum(r is not None for r in rows) < 40:
            print(f'{rid}: too little data ({len(daily)} days)', file=sys.stderr); continue
        # fill any thin weeks from the nearest filled week
        for k in range(53):
            if rows[k] is None:
                rows[k] = next(rows[(k + o) % 53] for o in range(1, 27) for o in (o, -o) if rows[(k + o) % 53] is not None)
        doc['rivers'][rid] = {'source': f'{src.upper()} {gid}', 'days': len(daily), 'q': rows}
        print(f'{rid}: {len(daily)} days from {src.upper()} {gid}')
    if len(doc['rivers']) < 5:
        sys.exit('too many rivers failed; keeping the old file')
    try:  # keep the previous history for any river that failed this time
        old = json.load(open('flow-history.json'))
        for rid, v in old.get('rivers', {}).items(): doc['rivers'].setdefault(rid, v)
    except Exception: pass
    json.dump(doc, open('flow-history.json', 'w'), separators=(',', ':'))

if __name__ == '__main__':
    main()
