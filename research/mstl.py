"""MSTL on hourly water temperature (Pueblo gauges), then explain the residuals with weather anomalies."""
import json, sys, time, urllib.request, urllib.parse, datetime, os
import numpy as np, pandas as pd
from statsmodels.tsa.seasonal import STL
import matplotlib; matplotlib.use('Agg'); import matplotlib.pyplot as plt

RUN = os.environ.get('RUN', 'pueblo')
CFG = {'pueblo': ({'07099400': '0.4 mi below Pueblo Dam', '07099969': 'In town (St Charles Mesa diversion)'}, 38.265, -104.70, 2015),
       'blue': ({'09050700': 'Blue at Silverthorne, below Dillon Dam'}, 39.632, -106.071, 2022)}
SITES, LAT, LON, Y0 = CFG[RUN]
OUT = 'research/out'; os.makedirs(OUT, exist_ok=True)
LOG = open(f'{OUT}/mstl_results_{RUN}.txt', 'w')
def say(*a):
    s = ' '.join(str(x) for x in a); print(s); LOG.write(s + '\n'); LOG.flush()

def get(url, tries=6):
    for k in range(tries):
        try:
            req = urllib.request.Request(url, headers={'User-Agent': 'tailwater-planner research (github.com/zn35/planner)'})
            with urllib.request.urlopen(req, timeout=240) as r: return json.load(r)
        except Exception as e:
            if k == tries - 1: raise
            print('  retry', e, file=sys.stderr); time.sleep(20 * (k + 1))

def usgs_iv(site):
    rows = []
    today = datetime.date.today()
    for y in range(Y0, today.year + 1):
        q = urllib.parse.urlencode({'f': 'json', 'monitoring_location_id': 'USGS-' + site, 'parameter_code': '00010',
            'properties': 'time,value', 'skipGeometry': 'true', 'limit': '10000', 'time': f'{y}-01-01T00:00:00Z/{y}-12-31T23:59:59Z'})
        url = 'https://api.waterdata.usgs.gov/ogcapi/v1/collections/continuous/items?' + q
        n = 0
        while url:
            j = get(url)
            for f in j.get('features', []):
                p = f.get('properties', {})
                try: rows.append((p['time'], float(p['value']))); n += 1
                except (TypeError, ValueError, KeyError): pass
            url = next((l['href'] for l in j.get('links', []) if l.get('rel') == 'next'), None)
        print(f'  {site} {y}: {n} readings', file=sys.stderr)
    s = pd.Series([v for _, v in rows], index=pd.to_datetime([t for t, _ in rows], utc=True))
    s = s[~s.index.duplicated()].sort_index().tz_convert('America/Denver').tz_localize(None)
    return (s.resample('h').mean() * 9 / 5 + 32)

def weather():
    hv = ['temperature_2m', 'shortwave_radiation', 'cloud_cover', 'wind_speed_10m', 'dew_point_2m']
    parts = []; y = Y0; today = datetime.date.today()
    while y <= today.year:
        y2 = min(y + 1, today.year)
        end = min(datetime.date(y2, 12, 31), today - datetime.timedelta(days=6)).isoformat()
        q = urllib.parse.urlencode({'latitude': LAT, 'longitude': LON, 'start_date': f'{y}-01-01', 'end_date': end,
            'hourly': ','.join(hv), 'timezone': 'America/Denver', 'temperature_unit': 'fahrenheit', 'wind_speed_unit': 'mph'})
        h = get('https://archive-api.open-meteo.com/v1/archive?' + q)['hourly']
        parts.append(pd.DataFrame({v: h[v] for v in hv}, index=pd.to_datetime(h['time']))); y += 2; time.sleep(10)
    W = pd.concat(parts); W = W[~W.index.duplicated()]
    return W.rename(columns={'temperature_2m': 'air', 'shortwave_radiation': 'sw', 'cloud_cover': 'cloud', 'wind_speed_10m': 'wind', 'dew_point_2m': 'dew'})

def clim_anom(s):
    """Anomaly vs a smooth climatology: harmonics of day-of-year x hour-of-day (3 yearly x 3 daily, plus interactions)."""
    t = s.index; doy = 2*np.pi*t.dayofyear.values/365.25; hod = 2*np.pi*t.hour.values/24
    cols = [np.ones(len(t))]
    Y = [np.sin(k*doy) for k in (1,2,3)] + [np.cos(k*doy) for k in (1,2,3)]
    D = [np.sin(k*hod) for k in (1,2,3)] + [np.cos(k*hod) for k in (1,2,3)]
    cols += Y + D + [a*b for a in Y[:2]+Y[3:5] for b in D]
    X = np.column_stack(cols); ok = ~np.isnan(s.values)
    b, *_ = np.linalg.lstsq(X[ok], s.values[ok], rcond=None)
    return s - X @ b

def cv_fit(df, feats, target, label):
    X = df[feats].values; y = df[target].values; yrs = df.index.year.values; pred = np.zeros(len(y))
    for yr in np.unique(yrs):
        tr = yrs != yr; A = np.c_[np.ones(tr.sum()), X[tr]]; b, *_ = np.linalg.lstsq(A, y[tr], rcond=None)
        pred[~tr] = np.c_[np.ones((~tr).sum()), X[~tr]] @ b
    A = np.c_[np.ones(len(y)), X]; b, *_ = np.linalg.lstsq(A, y, rcond=None)
    r2 = 1 - np.mean((y-pred)**2)/np.var(y)
    say(f'   {label}: n={len(y)}  residual sd {y.std():.2f}F  -> out-of-year R2 {r2:.2f}, RMSE {np.sqrt(np.mean((y-pred)**2)):.2f}F')
    sd = X.std(0)
    for k, f in sorted(enumerate(feats), key=lambda kv: -abs(b[kv[0]+1]*sd[kv[0]])):
        say(f'      {f:28s} coef {b[k+1]:+.3f}   per 1 SD {b[k+1]*sd[k]:+.2f}F')
    return r2

def main():
    W = weather()
    Wa = pd.DataFrame({c: clim_anom(W[c]) for c in W.columns})
    for site, name in SITES.items():
        say(f'\n=========== {site} {name} ===========')
        wt = usgs_iv(site)
        wt = wt[wt.index >= f'{Y0}-01-01']
        # longest stretch with <5% missing; short gaps (<=12 h) interpolated, longer ones filled from the seasonal fit but excluded later
        miss = wt.isna()
        say(f' hourly span {wt.index.min()} .. {wt.index.max()}, missing {miss.mean()*100:.1f}%')
        filled = wt.interpolate(limit=12, limit_area='inside')
        longgap = filled.isna()
        filled = filled.fillna(wt - clim_anom(wt)).ffill().bfill()
        # Two-stage MSTL (same components, much faster): yearly cycle + trend by STL on daily means,
        # then the daily cycle as the typical hour-of-day profile for that time of year (+-15 days), then the residual.
        t0 = time.time()
        dm = filled.resample('D').mean()
        st = STL(dm, period=365, seasonal=7, trend=549, robust=False).fit()
        trend_h = st.trend.reindex(filled.index, method='ffill'); yearly_h = st.seasonal.reindex(filled.index, method='ffill')
        dev = filled - dm.reindex(filled.index, method='ffill')          # hour minus that day's mean
        prof = dev.groupby([dev.index.dayofyear, dev.index.hour]).mean().unstack()   # doy x hour
        prof = prof.reindex(range(1, 367)).interpolate(limit_direction='both')
        prof = pd.concat([prof.iloc[-15:], prof, prof.iloc[:15]]).rolling(31, center=True).mean().iloc[15:-15]  # +-15-day smoothing, wrapping
        daily_h = pd.Series(prof.values[filled.index.dayofyear.values - 1, filled.index.hour.values], index=filled.index)
        comp = pd.DataFrame({'obs': filled, 'trend': trend_h, 'daily': daily_h, 'yearly': yearly_h, 'gap': longgap})
        comp['resid'] = comp.obs - comp.trend - comp.yearly - comp.daily
        say(f' decomposition took {time.time()-t0:.0f}s')
        v = comp[['trend','daily','yearly','resid']].var()
        say(' variance share of each component (hourly, all seasons):', ', '.join(f'{k} {v[k]/v.sum()*100:.0f}%' for k in v.index))
        comp.to_csv(f'{OUT}/mstl_{site}_hourly.csv.gz', float_format='%.3f', compression='gzip')
        # daily residual targets
        c = comp[~comp.gap]
        daily = pd.DataFrame({'resid_mean': c.resid.resample('D').mean(), 'resid_aft': c.resid.between_time('13:00', '16:00').resample('D').mean(),
                              'n': c.resid.resample('D').count()})
        # daily weather anomaly features
        Wd = pd.DataFrame(index=daily.index)
        Wd['air_anom_day'] = Wa.air.resample('D').mean()
        Wd['air_anom_prev2'] = Wd.air_anom_day.shift(1).rolling(2).mean()
        Wd['sw_anom_8_14'] = Wa.sw.between_time('08:00','14:00').resample('D').sum()/1000
        Wd['sw_anom_prev2'] = (Wa.sw.resample('D').sum()/1000).shift(1).rolling(2).mean()
        nl = W.air.between_time('18:00','23:59').resample('D').min().shift(1).combine(W.air.between_time('00:00','09:00').resample('D').min(), min)
        Wd['night_low_anom'] = nl - nl.rolling(31, center=True, min_periods=20).mean()
        Wd['cloud_anom_night'] = Wa.cloud.between_time('00:00','07:00').resample('D').mean()
        Wd['wind_anom_day'] = Wa.wind.between_time('10:00','16:00').resample('D').mean()
        Wd['dew_anom_day'] = Wa.dew.resample('D').mean()
        D = daily.join(Wd).dropna(); D = D[D.n >= 20]
        D['resid_lag1'] = D.resid_mean.shift(1); D = D.dropna()
        feats = ['air_anom_day','air_anom_prev2','sw_anom_8_14','sw_anom_prev2','night_low_anom','cloud_anom_night','wind_anom_day','dew_anom_day']
        for season, ms in [('WINTER Nov-Mar', [11,12,1,2,3]), ('SUMMER Jun-Sep', [6,7,8,9])]:
            S = D[D.index.month.isin(ms)]
            say(f'\n {season}')
            cv_fit(S, feats, 'resid_mean', 'daily-mean residual ~ weather anomalies')
            cv_fit(S, feats, 'resid_aft', '1-4 pm residual ~ weather anomalies')
            cv_fit(S, feats + ['resid_lag1'], 'resid_aft', '1-4 pm residual ~ weather + yesterday residual')
        # figure: one winter
        w0 = comp.loc['2025-11-01':'2026-03-31'] if RUN=='blue' else comp.loc['2024-11-01':'2025-03-31']
        fig, ax = plt.subplots(5, 1, figsize=(11, 10), sharex=True)
        for a, k, t in zip(ax, ['obs','trend','yearly','daily','resid'], ['Observed (°F)','Trend','Yearly cycle','Daily cycle','Residual (weather etc.)']):
            a.plot(w0.index, w0[k], lw=.6); a.set_ylabel(t, fontsize=8)
        ax[0].set_title(f'MSTL of hourly water temperature, {name} ({site}), winter ' + ('2025–26' if RUN=='blue' else '2024–25'))
        fig.tight_layout(); fig.savefig(f'{OUT}/mstl_{site}_winter.png', dpi=110); plt.close(fig)

main()
