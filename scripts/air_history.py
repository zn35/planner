"""Build air-history.json: is each river's air running warmer or colder than usual?

For each day from yesterday to 8 days ahead (Denver time), it averages the daily mean air temperature
over the 30 days ending that day and compares it with the usual value for the same 30 days in past years.

  usual     air-normals.json: for every calendar day, the average over the baseline years of the 30-day
            mean ending that day (ERA5-Land reanalysis via Open-Meteo). Built once, 4 rivers per run so as
            to stay under Open-Meteo's hourly cap, and rebuilt each January when a new year joins the baseline.
  observed  ERA5-Land daily means for the last 60 days (it lags about 5-7 days).
  forecast  The mean of 5 models (ECMWF, GFS, ICON, GEM, NBM) for the gap and the days ahead, from
            Open-Meteo's historical-forecast API. It is shifted by the river's offset: the average of
            (models - ERA5-Land) over the last 30 days both have, so it lines up with the normals.

label: 'w' warmer than usual (diff >= +4 F), 'c' colder than usual (diff <= -4 F), 'n' otherwise.
Run by .github/workflows/air-history.yml twice a day. Standard library only.
"""
import json, os, sys, time, urllib.request, urllib.parse, datetime as dt
from zoneinfo import ZoneInfo

RIVERS = {  # the planner's weather points (Cheesman uses Deckers' weather)
    'deckers': (39.254, -105.226), 'blue': (39.632, -106.071), 'pueblo': (38.265, -104.70),
    'sbc': (39.935, -105.335), 'elevenmile': (38.9053, -105.4733), 'dreamstream': (38.9675, -105.5814),
    'williamsfork': (40.0359, -106.2050), 'bigt': (40.3764, -105.4856),
}
ALIAS = {'cheesman': 'deckers'}
MODELS = ['ecmwf_ifs025', 'gfs_global', 'icon_global', 'gem_global', 'ncep_nbm_conus']
BASE_Y0, BAND, WIN = 2000, 4.0, 30
NORMALS, OUT = 'air-normals.json', 'air-history.json'
TZ = 'America/Denver'

def get(url, tries=6):
    for k in range(tries):
        try:
            req = urllib.request.Request(url, headers={'User-Agent': 'tailwater-planner (github.com/zn35/planner)'})
            with urllib.request.urlopen(req, timeout=180) as r:
                j = json.load(r)
            if j.get('error'): raise RuntimeError(j.get('reason'))
            return j
        except Exception as e:
            if k == tries - 1: raise
            wait = 30 * (k + 1)
            print(f'  retry in {wait}s after {e}', file=sys.stderr); time.sleep(wait)

def daily(host, lat, lon, start, end, models=None):
    q = {'latitude': lat, 'longitude': lon, 'start_date': start.isoformat(), 'end_date': end.isoformat(),
         'daily': 'temperature_2m_mean', 'temperature_unit': 'fahrenheit', 'timezone': TZ}
    if models: q['models'] = ','.join(models)
    j = get(f'https://{host}?' + urllib.parse.urlencode(q))
    d = j['daily']; days = [dt.date.fromisoformat(t) for t in d['time']]
    if not models:
        return {day: v for day, v in zip(days, d['temperature_2m_mean']) if v is not None}
    out = {}
    for i, day in enumerate(days):
        vals = [d.get(f'temperature_2m_mean_{m}', [None] * len(days))[i] for m in models]
        vals = [v for v in vals if v is not None]
        if vals: out[day] = sum(vals) / len(vals)
    return out

def _era(lat, lon, a, b):
    q = {'latitude': lat, 'longitude': lon, 'start_date': a.isoformat(), 'end_date': b.isoformat(),
         'daily': 'temperature_2m_mean', 'models': 'era5_land', 'temperature_unit': 'fahrenheit', 'timezone': TZ}
    j = get('https://archive-api.open-meteo.com/v1/archive?' + urllib.parse.urlencode(q))
    d = j['daily']
    return {dt.date.fromisoformat(t): v for t, v in zip(d['time'], d['temperature_2m_mean']) if v is not None}

def trailing(series, day):
    vals = [series.get(day - dt.timedelta(days=k)) for k in range(WIN)]
    return None if any(v is None for v in vals) else sum(vals) / WIN

def era_chunked(lat, lon, a, b, years=2):
    """Open-Meteo counts a long request as many calls (one per ~2 weeks of data) and caps calls per
    minute and per hour, so long records are fetched 2 years at a time with a pause in between."""
    out, y = {}, a.year
    while y <= b.year:
        s, e = max(a, dt.date(y, 1, 1)), min(b, dt.date(y + years - 1, 12, 31))
        out.update(_era(lat, lon, s, e)); y += years; time.sleep(8)
    return out

def build_normals(normals, y1, limit):
    """Add up to `limit` rivers' normals per run (each one is ~700 calls against Open-Meteo's hourly cap)."""
    done = 0
    for rid, (lat, lon) in RIVERS.items():
        if rid in normals['rivers'] or done >= limit: continue
        print('normals', rid, file=sys.stderr)
        s = era_chunked(lat, lon, dt.date(BASE_Y0 - 1, 12, 1), dt.date(y1, 12, 31))
        acc = {}
        d = dt.date(BASE_Y0, 1, 1)
        while d <= dt.date(y1, 12, 31):
            m = trailing(s, d)
            if m is not None: acc.setdefault(d.strftime('%m-%d'), []).append(m)
            d += dt.timedelta(days=1)
        normals['rivers'][rid] = {k: round(sum(v) / len(v), 2) for k, v in sorted(acc.items())}
        normals['built'] = dt.datetime.now(dt.timezone.utc).isoformat(timespec='minutes')
        json.dump(normals, open(NORMALS, 'w'), separators=(',', ':'))   # keep progress if a later river fails
        done += 1

def main():
    today = dt.datetime.now(ZoneInfo(TZ)).date()
    y1 = today.year - 1
    normals = json.load(open(NORMALS)) if os.path.exists(NORMALS) else None
    if not normals or normals.get('years', [0, 0])[1] != y1 or '--normals' in sys.argv:   # new year joins the baseline
        normals = {'years': [BASE_Y0, y1], 'source': 'ERA5-Land daily mean air temperature (Open-Meteo archive)',
                   'window_days': WIN, 'rivers': {}}
    try:
        build_normals(normals, y1, limit=4)
    except Exception as e:
        print('normals stopped:', e, file=sys.stderr)
    a, b = today - dt.timedelta(days=60), today + dt.timedelta(days=9)
    out = {'updated': dt.datetime.now(dt.timezone.utc).isoformat(timespec='minutes'), 'today': today.isoformat(),
           'band': BAND, 'window_days': WIN, 'baseline': normals['years'], 'alias': ALIAS, 'rivers': {}}
    for rid, (lat, lon) in RIVERS.items():
        if rid not in normals['rivers']: continue
        try:
            E = _era(lat, lon, a, today)
            F = daily('historical-forecast-api.open-meteo.com/v1/forecast', lat, lon, a, b, MODELS)
            both = sorted(set(E) & set(F))[-WIN:]
            off = sum(F[d] - E[d] for d in both) / len(both) if len(both) >= 10 else 0.0
            series = {d: E[d] if d in E else F[d] - off for d in set(E) | set(F)}
            days = {}
            for k in range(-1, 9):
                d = today + dt.timedelta(days=k)
                m = trailing(series, d); u = normals['rivers'][rid].get(d.strftime('%m-%d'))
                if m is None or u is None: continue
                diff = round(m - u, 1)
                days[d.isoformat()] = {'avg': round(m, 1), 'usual': round(u, 1), 'diff': diff,
                    'fc': sum(1 for j in range(WIN) if (d - dt.timedelta(days=j)) not in E),
                    'label': 'w' if diff >= BAND else 'c' if diff <= -BAND else 'n'}
            out['rivers'][rid] = {'offset': round(off, 1), 'overlap_days': len(both), 'days': days}
            print(rid, 'offset', round(off, 1), {k: v['label'] + f"{v['diff']:+}" for k, v in days.items()}, file=sys.stderr)
        except Exception as e:
            print('FAILED', rid, e, file=sys.stderr)
        time.sleep(3)
    if not out['rivers']: sys.exit('no rivers built')
    old = json.load(open(OUT)) if os.path.exists(OUT) else {}
    for rid in RIVERS:   # keep yesterday's numbers for a river that failed this time
        if rid not in out['rivers'] and rid in old.get('rivers', {}): out['rivers'][rid] = old['rivers'][rid]
    json.dump(out, open(OUT, 'w'), indent=1)

if __name__ == '__main__':
    main()
