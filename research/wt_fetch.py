"""One-off research pull: daily water temperature + flow (USGS) and daily weather features (Open-Meteo archive)."""
import json, sys, time, urllib.request, urllib.parse, datetime, os
from collections import defaultdict

SITES = ['07099970', '07099973', '07099960', '07099969', '07099500', '07099400', '06701900', '06701500', '06700000',
         '09050700', '09050100', '09038500', '09037500']
PTS = {'07099': (38.265, -104.70), '0670': (39.254, -105.226), '09050': (39.632, -106.071), '0903': (40.0359, -106.2050)}
Y0 = 2008

def get(url, tries=5):
    for k in range(tries):
        try:
            req = urllib.request.Request(url, headers={'User-Agent': 'tailwater-planner research (github.com/zn35/planner)'})
            with urllib.request.urlopen(req, timeout=180) as r: return json.load(r)
        except Exception as e:
            if k == tries - 1: raise
            print('  retry', e, file=sys.stderr); time.sleep(20 * (k + 1))

def usgs_daily(site, param, stat):
    q = urllib.parse.urlencode({'f': 'json', 'monitoring_location_id': 'USGS-' + site, 'parameter_code': param,
        'statistic_id': stat, 'properties': 'time,value', 'skipGeometry': 'true', 'limit': '10000',
        'time': f'{Y0}-01-01/{datetime.date.today().isoformat()}'})
    url, out = 'https://api.waterdata.usgs.gov/ogcapi/v1/collections/daily/items?' + q, {}
    while url:
        j = get(url)
        for f in j.get('features', []):
            p = f.get('properties', {})
            try: out[p['time'][:10]] = float(p['value'])
            except (TypeError, ValueError, KeyError): pass
        url = next((l['href'] for l in j.get('links', []) if l.get('rel') == 'next'), None)
    return out

def wx_daily(lat, lon):
    hv = ['temperature_2m', 'shortwave_radiation', 'cloud_cover', 'wind_speed_10m', 'dew_point_2m']
    H = {}
    y = Y0
    while y <= datetime.date.today().year:
        y2 = min(y + 1, datetime.date.today().year)
        end = min(datetime.date(y2, 12, 31), datetime.date.today() - datetime.timedelta(days=6)).isoformat()
        q = urllib.parse.urlencode({'latitude': lat, 'longitude': lon, 'start_date': f'{y}-01-01', 'end_date': end,
            'hourly': ','.join(hv), 'timezone': 'America/Denver', 'temperature_unit': 'fahrenheit', 'wind_speed_unit': 'mph'})
        j = get('https://archive-api.open-meteo.com/v1/archive?' + q)
        h = j['hourly']
        for i, t in enumerate(h['time']): H[t] = [h[v][i] for v in hv]
        print(f'  wx {y}-{y2}: {len(h["time"])} h', file=sys.stderr); y += 2; time.sleep(10)
    by = defaultdict(dict)
    for t, v in H.items(): by[t[:10]][int(t[11:13])] = v
    days = sorted(by); out = {}
    for i, d in enumerate(days):
        cur = by[d]; prev = by[days[i-1]] if i and (datetime.date.fromisoformat(d) - datetime.date.fromisoformat(days[i-1])).days == 1 else None
        def col(hrs_prev, hrs_cur, k):
            xs = ([prev.get(h, [None]*5)[k] for h in hrs_prev] if prev else [None]*len(hrs_prev)) + [cur.get(h, [None]*5)[k] for h in hrs_cur]
            return None if any(x is None for x in xs) else xs
        nt = col(range(18, 24), range(0, 10), 0); nc = col(range(18, 24), range(0, 7), 2)
        sw = col([], range(8, 14), 1); swd = col([], range(0, 24), 1); dt = col([], range(10, 16), 0)
        wd = col([], range(10, 16), 3); dp = col([], range(0, 24), 4); ta = col([], range(0, 24), 0)
        out[d] = {'night_low': min(nt) if nt else None, 'night_cloud': sum(nc)/len(nc) if nc else None,
                  'sw_8_14': sum(sw) if sw else None, 'sw_day': sum(swd) if swd else None,
                  'day_high': max(dt) if dt else None, 'wind_10_16': sum(wd)/len(wd) if wd else None,
                  'dew_mean': sum(dp)/len(dp) if dp else None, 'air_mean': sum(ta)/len(ta) if ta else None}
    return out

def main():
    os.makedirs('research/data', exist_ok=True)
    found = {}
    for s in SITES:
        try:
            tmax = usgs_daily(s, '00010', '00001')
        except Exception as e:
            print(s, 'temp failed', e, file=sys.stderr); continue
        print(s, 'water temp max days:', len(tmax), file=sys.stderr)
        if len(tmax) < 200: continue
        rec = {'tmax': tmax, 'tmin': usgs_daily(s, '00010', '00002'), 'tmean': usgs_daily(s, '00010', '00003'),
               'q': usgs_daily(s, '00060', '00003')}
        json.dump(rec, open(f'research/data/usgs_{s}.json', 'w'))
        found[s] = {k: len(v) for k, v in rec.items()}
    json.dump(found, open('research/data/found.json', 'w'), indent=1)
    done = set()
    for s in found:
        pre = next(p for p in PTS if s.startswith(p))
        if pre in done: continue
        done.add(pre); lat, lon = PTS[pre]
        json.dump(wx_daily(lat, lon), open(f'research/data/wx_{pre}.json', 'w'))

if __name__ == '__main__':
    main()
