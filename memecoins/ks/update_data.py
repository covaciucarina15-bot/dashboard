#!/usr/bin/env python3
"""Kishastreet: actualizare automată a datelor (rulează în GitHub Actions, doar biblioteca standard, fără chei API).
Scrie memecoins/ks/data.json = {"fred": {fetched, series}, "tlt": {...}, "fc": {cpi, core, unrate, nfp, fed}, "mk": {materii prime Yahoo}, "fx": {forex și indici Yahoo}, "updated": ISO UTC}.
- FRED: CSV public fredgraph (aceleași serii ca kishastreet/fetch_fred.py).
- US Treasury Daily Par Yield Curve (CSV luna curentă + arhivă anuală, rezervă yield.xml): se preia întâi
  și se îmbină în fred.series pentru punctele de curbă (DGS3MO…DGS30). Pe datele comune câștigă Treasury;
  FRED rămâne istoric și rezervă. T10Y2Y = 10Y − 2Y (rotunjit la 2 zecimale). Un eșec Treasury lasă FRED neschimbat.
- TLT: Yahoo Finance chart API (închideri zilnice; bara zilei curente e scoasă cât timp piața e deschisă).
- Materii prime (mk): Yahoo Finance futures GC=F, SI=F, CL=F, BZ=F, PL=F, PA=F, HG=F (preț + închiderea anterioară).
- Forex și indici (fx): Yahoo Finance ^VIX, DX-Y.NYB, ^NDX, ^GSPC, EURUSD=X, GBPJPY=X, GBPUSD=X, ^GDAXI, ^N225 (preț + închiderea anterioară).
- Crypto (cr): BTC/ETH/SOL Binance 24h (rezervă TradingView), BTC.D/ETH.D/USDT.D/TOTAL/TOTAL2/TOTAL3/IBIT/ETHA din scanner-ul TradingView
  (rezervă CoinGecko /global), volum 24h CoinGecko /global, Fear & Greed alternative.me (30 de zile), Altcoin Season calculat (vezi alt_season).
- --fed-only: actualizează doar fc.fed.prob din last_price_dollars al pieței KXFED-<ședință>-T<prag DFEDTARU>, fără celelalte surse.
- Money flow (`money_flow`, widget „Unde s-au dus banii"): variații pe 1/7/30/90 de zile calendaristice
  din închideri zilnice (nu Perf.W). Yahoo Finance chart API (DX-Y.NYB, TLT, ^GSPC, ^NDX, GC=F, SI=F,
  CL=F, HG=F, BTC-USD); TOTAL3 = capitalizare globală CoinMarketCap × (1 − dominanța BTC − dominanța ETH).
  Aur/argint sunt futures COMEX (Yahoo GC=F / SI=F), nu spot XAU/XAG — prețurile spot (TVC:GOLD/SILVER) diferă,
  deci pagina folosește doar pct-ul din data.json pentru aceste două. Eșec: se păstrează money_flow anterior
  și simbolul intră în status.failed, ca la celelalte surse.
- ETF flows (`etf`, widget „Intră sau ies banii din ETF-uri?"): fluxuri nete zilnice (US$ mil.) ale ETF-urilor spot Bitcoin și Ethereum din SUA,
  de la Farside Investors (paginile „all data"; Farside răspunde 403 la User-Agent-ul implicit urllib, deci se trimite User-Agent de browser).
  1Z = ultima zi de tranzacționare publicată; 7Z/30Z/90Z = suma zilelor de tranzacționare din ultimele 7/30/90 zile calendaristice care se
  termină la ultima zi publicată (data > ultima − N zile). Pe secțiune: rândul Total + 3 fonduri FIXE (cele mai mari după AUM, nu după flux).
  Clasamentul AUM (verificat 2026-12-02): stockanalysis.com/list/bitcoin-etfs și /ethereum-etfs (Assets), confirmat de coin365.io/etf/bitcoin și /ethereum
  și de cryptonisation.pro (ETH) și ishares.com (ETHA). BTC: IBIT 44,11 mld., FBTC 10,09 mld., GBTC 7,20 mld. (urmează BTC Mini 3,58 mld.).
  ETH: ETHA 4,18 mld., ETH (Grayscale Mini) 1,47 mld., ETHE 1,11 mld. (urmează FETH 0,99 mld.). Lista e în ETF_FUNDS; se schimbă doar manual.
  Nu se suprascrie niciodată cu o dată mai veche; eșec: se păstrează `etf` anterior, iar în status.failed intră ETF-BTC / ETF-ETH (detalii în status.etf).
- Sectoare S&P 500 (`sectors`, widget „Ce sectoare cresc în S&P 500”): 11 ETF-uri sectoriale SPDR (XLK, XLV, XLF, XLY, XLP, XLC, XLI, XLE, XLU, XLB, XLRE)
  ca proxy pentru sectoarele GICS. Sursă principală: TradingView scanner (america/scan, AMEX:XL*): change = 1Z, Perf.W = 7Z, Perf.1M = 30Z, Perf.3M = 90Z (în %);
  data = data lumânării zilnice (coloana `time`, fus New York). Rezervă per simbol: Yahoo chart (închideri zilnice, aceeași metodă pe zile calendaristice ca la money_flow).
  Nu se suprascrie un simbol cu o dată mai veche; la eșec se păstrează ultima valoare bună, iar în status.failed intră SEC-<TICKER> (detalii în status.sectors).
Dacă o sursă eșuează, se păstrează ultimele valori bune din data.json existent. Ieșire mereu cu cod 0."""
import csv, io, json, os, sys, time, datetime as dt, urllib.request, urllib.parse, http.cookiejar

HERE = os.path.dirname(os.path.abspath(__file__))
OUT = os.path.join(HERE, "data.json")
SERIES = ["DGS3MO", "DGS6MO", "DGS1", "DGS2", "DGS3", "DGS5", "DGS7", "DGS10", "DGS20", "DGS30",
          "DFEDTARU", "T10Y2Y", "T10YIE", "PAYEMS", "UNRATE", "CPIAUCSL", "CPILFESL"]
TREAS_COLS = {
    "DGS3MO": "3 Mo", "DGS6MO": "6 Mo", "DGS1": "1 Yr", "DGS2": "2 Yr",
    "DGS3": "3 Yr", "DGS5": "5 Yr", "DGS7": "7 Yr", "DGS10": "10 Yr",
    "DGS20": "20 Yr", "DGS30": "30 Yr",
}
TREAS_XML = {
    "DGS3MO": "BC_3MONTH", "DGS6MO": "BC_6MONTH", "DGS1": "BC_1YEAR", "DGS2": "BC_2YEAR",
    "DGS3": "BC_3YEAR", "DGS5": "BC_5YEAR", "DGS7": "BC_7YEAR", "DGS10": "BC_10YEAR",
    "DGS20": "BC_20YEAR", "DGS30": "BC_30YEAR",
}
UTC = dt.timezone.utc
today = dt.datetime.now(UTC).date()
START = (today - dt.timedelta(days=760)).isoformat()

def log(*a): print(*a, file=sys.stderr, flush=True)

def get(url, ua=None, timeout=40, tries=3):
    # FRED blochează antetele de browser: pentru FRED se folosește User-Agent-ul implicit urllib.
    # Fără antet Origin: Kalshi răspunde la ticker-ul pieței doar cu User-Agent.
    last = None
    for k in range(tries):
        try:
            req = urllib.request.Request(url, headers={"User-Agent": ua} if ua else {})
            with urllib.request.urlopen(req, timeout=timeout) as r:
                return r.read().decode("utf-8", "replace")
        except Exception as e:
            last = e; log("  retry", k + 1, url[:90], e); time.sleep(3 + 3 * k)
    raise RuntimeError(str(last))

CHROME = "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120 Safari/537.36"
FED_MON = ["JAN", "FEB", "MAR", "APR", "MAY", "JUN", "JUL", "AUG", "SEP", "OCT", "NOV", "DEC"]
FED_FALLBACK = "KXFED-26DEC-T4.00"  # doar cât timp ședința din decembrie 2026 e încă viitoare

def fed_event_code(event_ticker):
    tail = (event_ticker or "").rsplit("-", 1)[-1].upper()
    if len(tail) == 5 and tail[:2].isdigit() and tail[2:] in FED_MON:
        return tail
    return None

def fed_code_from_date(iso_date):
    y, m, _d = iso_date.split("-")
    return y[2:] + FED_MON[int(m) - 1]

def fed_upper_bound(series_map):
    pts = (series_map or {}).get("DFEDTARU") or []
    if not pts: return None
    try: return float(pts[-1][1])
    except Exception: return None

def nearest_open_fed_event():
    """Aceeași alegere ca blocul Fed: evenimentul KXFEDDECISION deschis cu închiderea cea mai apropiată."""
    ev = json.loads(get("https://api.elections.kalshi.com/trade-api/v2/events?series_ticker=KXFEDDECISION&status=open&with_nested_markets=true", ua=CHROME, tries=2))["events"]
    best = None
    now_s = dt.datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")
    for e in ev:
        ms = [m for m in e.get("markets", []) if m.get("status") == "active"]
        if not ms: continue
        cl = min(m["close_time"] for m in ms)
        if cl < now_s: continue
        if best is None or cl < best[0]:
            best = (cl, ms, e.get("event_ticker"))
    if not best: raise RuntimeError("nicio piață deschisă")
    return best

def apply_fed_last_prob(fed, event_code, upper):
    """Suprascrie doar fc.fed.prob din last_price_dollars. La eroare lasă valoarea existentă."""
    if not isinstance(fed, dict): return
    derived = None
    try:
        if event_code and upper is not None:
            derived = f"KXFED-{event_code}-T{float(upper):.2f}"
    except Exception as e:
        log("ticker Fed derivat invalid", e)
    todo = []
    if derived: todo.append((derived, False))
    if FED_FALLBACK not in [t for t, _fb in todo]:
        todo.append((FED_FALLBACK, True))
    now_s = dt.datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")
    for ticker, is_fallback in todo:
        try:
            body = json.loads(get(f"https://api.elections.kalshi.com/trade-api/v2/markets/{ticker}", ua=CHROME, tries=2))
            market = body.get("market") or body
            lp = float(market.get("last_price_dollars") or 0)
            close = market.get("close_time") or ""
            if is_fallback and close and close < now_s:
                log("ședința de rezervă a trecut", ticker, close); continue
            if lp > 0:
                fed["prob"] = round(lp, 2)
                log("fed last_price", ticker, fed["prob"])
                return
            log("last_price gol", ticker, lp)
        except Exception as e:
            log("ticker Fed eșuat", ticker, e)
    log("prob Fed neschimbat", fed.get("prob"))

try: prev = json.load(open(OUT, encoding="utf-8"))
except Exception: prev = {}

def run_fed_only():
    """Reîncarcă doar fc.fed.prob din Kalshi. Nu atinge FRED, TLT, mk, fx, cr."""
    fed = (prev.get("fc") or {}).get("fed")
    if not isinstance(fed, dict):
        log("fc.fed lipsește, nu scriu"); return
    before = fed.get("prob")
    code = None
    try:
        _cl, _ms, event_ticker = nearest_open_fed_event()
        code = fed_event_code(event_ticker)
    except Exception as e:
        log("eveniment Fed eșuat, folosesc data salvată", e)
    if not code and fed.get("date"):
        try: code = fed_code_from_date(fed["date"])
        except Exception as e: log("dată Fed invalidă", e)
    upper = fed_upper_bound((prev.get("fred") or {}).get("series") or {})
    try:
        apply_fed_last_prob(fed, code, upper)
    except Exception as e:
        log("fed-only eșuat (păstrez valoarea)", e); return
    if fed.get("prob") == before:
        log("prob neschimbat", before); return
    prev.setdefault("fc", {})["fed"] = fed
    raw = open(OUT, encoding="utf-8").read()
    payload = json.dumps(prev, separators=(",", ":"), ensure_ascii=False)
    if raw.endswith("\n"): payload += "\n"
    with open(OUT, "w", encoding="utf-8") as f: f.write(payload)
    log("scris", OUT, "prob", fed.get("prob"))

if "--fed-only" in sys.argv:
    try: run_fed_only()
    except Exception as e: log("fed-only", e)
    sys.exit(0)
pfred = (prev.get("fred") or {}).get("series") or {}
ptlt = prev.get("tlt") or {}

now_utc = dt.datetime.now(UTC)
series, failed = {}, []
# FRED (17 CSV-uri zilnice), Trezoreria și paginile Trading Economics nu țin 96 de cereri/zi.
# Le reluăm la cel mult 6 ore. Jobul tot pornește la 15 minute și reîmprospătează prețurile intraday.
SLOW_HOURS = 6
_fst = (prev.get("fred") or {}).get("fetched")
skip_slow = False
try:
    _ft = dt.datetime.strptime(_fst, "%Y-%m-%d %H:%M").replace(tzinfo=UTC)
    skip_slow = bool(pfred) and (now_utc - _ft) < dt.timedelta(hours=SLOW_HOURS)
except Exception:
    skip_slow = False
if skip_slow:
    series = {k: [list(p) for p in v] for k, v in pfred.items()}
    treas = (prev.get("status") or {}).get("treasury") or {"status": "sărit"}
    log("FRED sărit, ultima", _fst, "(Treasury se încearcă oricum)")
else:
    for s in SERIES:
        try:
            raw = get(f"https://fred.stlouisfed.org/graph/fredgraph.csv?id={s}&cosd={START}")
            if not (raw.startswith("observation_date") or raw.startswith("DATE")): raise RuntimeError("răspuns neașteptat")
            pts = [[d, round(float(v), 3)] for d, v in list(csv.reader(io.StringIO(raw)))[1:] if v not in ("", ".")]
            if not pts: raise RuntimeError("serie goală")
            # nu accepta o serie mai veche decât cea deja salvată
            old = pfred.get(s)
            if old and old[-1][0] > pts[-1][0]:
                if s in TREAS_COLS: pts += [p for p in old if p[0] > pts[-1][0]]  # zile deja preluate de la Trezorerie
                else: raise RuntimeError("mai veche decât data.json")
            series[s] = pts; log(s, len(pts), pts[-1])
        except Exception as e:
            failed.append(s); log("FRED eșuat", s, e)
            if pfred.get(s): series[s] = pfred[s]

# --- Trezoreria SUA: par yield curve (întâi; FRED rămâne istoric + rezervă)
# Endpointurile vechi daily-treasury-rates.csv/all și xml?data=daily_treasury_yield_curve dau 404.
def treas_parse_date(s):
    s = (s or "").strip()
    if not s:
        return None
    parts = s.replace("/", "-").split("-")
    if len(parts) != 3:
        return None
    a, b, c = parts[0], parts[1], parts[2]
    mon = {"JAN": 1, "FEB": 2, "MAR": 3, "APR": 4, "MAY": 5, "JUN": 6,
           "JUL": 7, "AUG": 8, "SEP": 9, "OCT": 10, "NOV": 11, "DEC": 12}
    try:
        if a.isdigit() and c.isdigit() and b.isalpha():
            m = mon.get(b.upper())
            y = int(c)
            if y < 100:
                y += 2000
            return f"{y}-{m:02d}-{int(a):02d}" if m else None
        if a.isdigit() and b.isdigit() and c.isdigit():
            y = int(c)
            if y < 100:
                y += 2000
            return f"{y}-{int(a):02d}-{int(b):02d}"
    except Exception:
        return None
    return None

def treas_add_csv(tv, raw):
    rows = list(csv.DictReader(io.StringIO(raw)))
    n = 0
    horizon = (today + dt.timedelta(days=1)).isoformat()
    for r in rows:
        day = treas_parse_date(r.get("Date") or r.get("date") or "")
        if not day or day > horizon:
            continue
        vals = {}
        for sid, col in TREAS_COLS.items():
            cell = r.get(col)
            if cell in (None, "", "."):
                continue
            try:
                v = float(cell)
            except ValueError:
                continue
            if 0 < v < 25:
                vals[sid] = v
        if vals:
            tv.setdefault(day, {}).update(vals)
            n += 1
    return n

def treas_add_xml(tv, raw):
    n = 0
    horizon = (today + dt.timedelta(days=1)).isoformat()
    for ch in raw.split("<G_NEW_DATE>")[1:]:
        day = None
        a, b = ch.find("<NEW_DATE>"), ch.find("</NEW_DATE>")
        if a >= 0 and b > a:
            day = treas_parse_date(ch[a + 10:b])
        if not day:
            a, b = ch.find("<BID_CURVE_DATE>"), ch.find("</BID_CURVE_DATE>")
            if a >= 0 and b > a:
                day = treas_parse_date(ch[a + 16:b])
        if not day or day > horizon:
            continue
        vals = {}
        for sid, tag in TREAS_XML.items():
            a, b = ch.find("<%s>" % tag), ch.find("</%s>" % tag)
            if a < 0 or b < 0:
                continue
            try:
                v = float(ch[a + len(tag) + 2:b].strip())
            except ValueError:
                continue
            if 0 < v < 25:
                vals[sid] = v
        if vals:
            tv.setdefault(day, {}).update(vals)
            n += 1
    return n

def treas_load():
    tv, errors = {}, []
    urls = ["https://home.treasury.gov/resource-center/data-chart-center/interest-rates/current-month/par-yield-curve/csv/current-month.csv"]
    for y in sorted({today.year, (today - dt.timedelta(days=40)).year}):
        urls.append("https://home.treasury.gov/resource-center/data-chart-center/interest-rates/daily-treasury-rate-archives/par-yield-curve-rates-%d.csv" % y)
    for url in urls:
        try:
            raw = get(url, ua="Mozilla/5.0", tries=2)
            if "<html" in raw[:400].lower():
                raise RuntimeError("HTML în loc de CSV")
            n = treas_add_csv(tv, raw)
            if not n:
                raise RuntimeError("niciun rând valid")
            log("Treasury CSV", n, "zile din", url.rsplit("/", 1)[-1])
        except Exception as e:
            errors.append(str(e)[:120])
            log("Treasury CSV sărit", url[:90], e)
    if not tv:
        try:
            raw = get("https://home.treasury.gov/sites/default/files/interest-rates/yield.xml", ua="Mozilla/5.0", tries=2)
            n = treas_add_xml(tv, raw)
            if not n:
                raise RuntimeError("xml gol")
            log("Treasury XML", n, "zile")
        except Exception as e:
            errors.append(str(e)[:120])
            log("Treasury XML sărit", e)
    if not tv:
        raise RuntimeError("niciun rând valid" + (("; " + "; ".join(errors)) if errors else ""))
    return tv

def treas_apply(series, tv):
    sids = list(TREAS_COLS) + ["T10Y2Y"]
    prev_last = {sid: (series[sid][-1][0] if series.get(sid) else None) for sid in sids}
    for sid in TREAS_COLS:
        by = {d: v for d, v in (series.get(sid) or [])}
        for day, vals in tv.items():
            if sid in vals:
                by[day] = round(vals[sid], 3)
        if prev_last[sid] and by and max(by) < prev_last[sid]:
            for d, v in (series.get(sid) or []):
                if d >= prev_last[sid]:
                    by[d] = v
        if by:
            series[sid] = [[d, by[d]] for d in sorted(by)]
    m2 = dict(series.get("DGS2") or [])
    m10 = dict(series.get("DGS10") or [])
    by = {d: v for d, v in (series.get("T10Y2Y") or [])}
    for d in set(m2) & set(m10):
        by[d] = round(m10[d] - m2[d], 2)
    if prev_last["T10Y2Y"] and by and max(by) < prev_last["T10Y2Y"]:
        for d, v in (series.get("T10Y2Y") or []):
            if d >= prev_last["T10Y2Y"]:
                by[d] = v
    if by:
        series["T10Y2Y"] = [[d, by[d]] for d in sorted(by)]
    added = sorted({d for sid in sids for d, _v in (series.get(sid) or [])
                    if prev_last[sid] is None or d > prev_last[sid]})
    return {"status": "ok", "latest": max(tv), "added": added}

treas = {"status": "neîncercat"}
try:
    tv = treas_load()
    treas = treas_apply(series, tv)
    log("Treasury ok, ultima zi", treas.get("latest"), "adăugat", treas.get("added"))
except Exception as e:
    treas = {"status": "eșuat", "error": str(e)[:200]}
    log("Treasury eșuat (ignorat, rămâne FRED):", e)

# --- TLT (Yahoo Finance)
tlt = ptlt if ptlt.get("closes") else None
try:
    r = json.loads(get("https://query1.finance.yahoo.com/v8/finance/chart/TLT?range=2y&interval=1d", ua="Mozilla/5.0"))["chart"]["result"][0]
    meta = r["meta"]; off = meta.get("gmtoffset", -18000)
    end = meta.get("currentTradingPeriod", {}).get("regular", {}).get("end", 0)
    rows = [[dt.datetime.fromtimestamp(t + off, UTC).strftime("%Y-%m-%d"), round(c, 2), t]
            for t, c in zip(r["timestamp"], r["indicators"]["quote"][0]["close"]) if c is not None]
    if rows and rows[-1][2] >= end - 86400 and time.time() < end: rows.pop()  # bară intraday
    rows = [x[:2] for x in rows]
    if not rows: raise RuntimeError("fără închideri")
    if tlt and tlt["closes"][-1][0] > rows[-1][0]: raise RuntimeError("mai veche decât data.json")
    tlt = {"fetched": now_utc.isoformat(timespec="seconds"), "source": "Yahoo Finance", "symbol": "TLT", "closes": rows}
    log("TLT", len(rows), rows[-1])
except Exception as e:
    failed.append("TLT"); log("TLT eșuat", e)


# --- Forecast (consens) pentru următoarea publicare: Trading Economics (Consensus, apoi TEForecast), ForexFactory (săptămâna curentă), Kalshi (decizia Fed)
# Nicio valoare inventată: doar ce apare publicat. Se păstrează ultima valoare bună doar pentru aceeași publicare viitoare.
import html as _html, re as _re
MONRO = ['ian','feb','mar','apr','mai','iun','iul','aug','sep','oct','nov','dec']
MONEN = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"]  # etichete fc afișate pe pagină (EN)
MONEN = ['Jan','Feb','Mar','Apr','May','Jun','Jul','Aug','Sep','Oct','Nov','Dec']
def num(s):
    m = _re.search(r'-?\d+(?:\.\d+)?', (s or '').replace(',', ''))
    if not m: return None
    v = float(m.group(0))
    if s.strip().upper().endswith('M'): v *= 1000  # NFP în milioane -> mii
    return v
pfc = prev.get("fc") or {}
fc = {}
if skip_slow:
    fc = dict(pfc)
    log("prognoze lunare sărite, ultima", _fst)
    fed = fc.get("fed") if isinstance(fc.get("fed"), dict) else None
    if fed:
        code = None
        try:
            _cl, _ms, event_ticker = nearest_open_fed_event()
            code = fed_event_code(event_ticker)
        except Exception as e:
            log("eveniment Fed eșuat", e)
        if not code and fed.get("date"):
            try: code = fed_code_from_date(fed["date"])
            except Exception as e: log("dată Fed invalidă", e)
        try: apply_fed_last_prob(fed, code, fed_upper_bound(series))
        except Exception as e: log("last_price Fed eșuat (păstrez prob):", e)
        fc["fed"] = fed
        log("forecast fed", fed)
else:
  TE = {"cpi": ("inflation-cpi", "Inflation Rate YoY", "CPI y/y"), "core": ("core-inflation-rate", "Core Inflation Rate YoY", None),
      "unrate": ("unemployment-rate", "Unemployment Rate", "Unemployment Rate"), "nfp": ("non-farm-payrolls", "Non Farm Payrolls", "Non-Farm Employment Change")}
if not skip_slow:
    ff = []
    try: ff = [e for e in json.loads(get("https://nfs.faireconomy.media/ff_calendar_thisweek.json", ua=CHROME, tries=2)) if e.get("country") == "USD"]
    except Exception as e: log("ForexFactory eșuat (ignorat):", e)
    for key, (slug, name, ffname) in TE.items():
        nxt = None
        try:
            page = get(f"https://tradingeconomics.com/united-states/{slug}", ua=CHROME, tries=2)
            tab = _re.search(r"<table[^>]*>.*?Consensus.*?</table>", page, _re.S).group(0)
            for r in _re.findall(r"<tr.*?</tr>", tab, _re.S):
                c = [_re.sub(r"\s+", " ", _html.unescape(_re.sub(r"<[^>]+>", "", x))).strip() for x in _re.findall(r"<td[^>]*>(.*?)</td>", r, _re.S)]
                if len(c) >= 8 and c[2] == name and c[0] >= today.isoformat() and not c[4]:
                    nxt = c; break
        except Exception as e: log("Trading Economics eșuat", key, e)
        item = None
        if nxt:
            ref = nxt[3]; mi = MONEN.index(ref) + 1 if ref in MONEN else None
            y = int(nxt[0][:4]) - (1 if mi and mi > int(nxt[0][5:7]) else 0)
            item = {"date": nxt[0], "for": (MONEN[mi - 1] + ' ' + str(y)) if mi else ref, "value": None, "src": None}
            if num(nxt[6]) is not None: item.update(value=num(nxt[6]), src="Trading Economics (consens)")
            if item["value"] is None and ffname:
                for e in ff:
                    if e.get("title") == ffname and e.get("date", "")[:10] == nxt[0] and num(e.get("forecast")) is not None:
                        item.update(value=num(e["forecast"]), src="ForexFactory (consens)"); break
            if item["value"] is None and num(nxt[7]) is not None: item.update(value=num(nxt[7]), src="Trading Economics (TE forecast)")
        old = pfc.get(key)
        if old and old.get("value") is not None and old.get("date", "") >= today.isoformat() and (not item or (item["date"] == old["date"] and item["value"] is None)):
            item = old  # ultima valoare bună pentru aceeași publicare
        if item: fc[key] = item
        log("forecast", key, item)
    # Fed: piața Kalshi (public, fără cheie), cea mai probabilă decizie la următoarea ședință
    try:
        ev = json.loads(get("https://api.elections.kalshi.com/trade-api/v2/events?series_ticker=KXFEDDECISION&status=open&with_nested_markets=true", ua=CHROME, tries=2))["events"]
        best = None
        best_ticker = None
        for e in ev:
            ms = [m for m in e.get("markets", []) if m.get("status") == "active"]
            if not ms: continue
            cl = min(m["close_time"] for m in ms)
            if cl < now_utc.strftime("%Y-%m-%dT%H:%M:%SZ"): continue
            if best is None or cl < best[0]:
                best = (cl, ms)
                best_ticker = e.get("event_ticker")
        if not best: raise RuntimeError("nicio piață deschisă")
        def pr(m):
            b, a = float(m.get("yes_bid_dollars") or 0), float(m.get("yes_ask_dollars") or 0)
            return (b + a) / 2 if b > 0 and a > 0 else float(m.get("last_price_dollars") or 0)
        top = max(best[1], key=pr)
        cs = top.get("custom_strike") or {}
        kind, bp = next(iter(cs.items()))
        if bp.startswith(">"): raise RuntimeError("cel mai probabil e o mișcare > 25 pb (fără valoare exactă)")
        mv = (1 if kind == "Hike" else -1) * int(bp) / 100
        cur = series["DFEDTARU"][-1][1] if series.get("DFEDTARU") else None
        d = best[0][:10]
        fc["fed"] = {"date": d, "for": f"{MONEN[int(d[5:7]) - 1]} {int(d[8:])}, {d[:4]}", "move": mv, "prob": round(pr(top), 2),
                     "value": round(cur + mv, 2) if cur is not None else None, "src": "Kalshi (prediction market)"}
        # Probabilitatea afișată e last_price al pieței „rămâne la pragul curent”, nu media bid/ask a deciziei.
        # Move, data și eticheta (+0.25 pp, din move) rămân cele de mai sus.
        code = fed_event_code(best_ticker) or fed_code_from_date(d)
        try:
            apply_fed_last_prob(fc["fed"], code, cur)
        except Exception as e:
            log("last_price Fed eșuat (păstrez prob):", e)
        log("forecast fed", fc["fed"])
    except Exception as e:
        log("Kalshi eșuat (păstrez ultima valoare):", e)
    old = pfc.get("fed")
    if old and old.get("date", "") >= today.isoformat(): fc["fed"] = old

# --- Materii prime (Yahoo Finance futures)
# GC=F aur, SI=F argint, CL=F WTI, BZ=F Brent, PL=F platină, PA=F paladiu, HG=F cupru
MK_Y = [("gold","GC=F",2),("silver","SI=F",3),("wti","CL=F",2),("brent","BZ=F",2),("plat","PL=F",2),("pall","PA=F",2),("copper","HG=F",4)]
FX_Y = [("vix","^VIX",2),("dxy","DX-Y.NYB",2),("nas100","^NDX",2),("sp500","^GSPC",2),("eurusd","EURUSD=X",5),("gbpjpy","GBPJPY=X",3),("gbpusd","GBPUSD=X",5),("dax","^GDAXI",2),("nikkei","^N225",2)]
pmk = (prev.get("mk") or {}).get("items") or {}
pfx_prev = (prev.get("fx") or {}).get("items") or {}
_yahoo_opener = None
_yahoo_crumb = None
def yahoo_body(url):
    """Yahoo poate răspunde 429 fără cookie; atunci folosim crumb + cookie de la fc.yahoo.com."""
    global _yahoo_opener, _yahoo_crumb
    try:
        return get(url, ua="Mozilla/5.0")
    except Exception as e1:
        if _yahoo_opener is None:
            cj = http.cookiejar.CookieJar()
            _yahoo_opener = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(cj))
            try:
                _yahoo_opener.open(urllib.request.Request("https://fc.yahoo.com/", headers={"User-Agent": "Mozilla/5.0"}), timeout=20).read()
            except Exception as e:
                log("yahoo cookie:", e)
            try:
                _yahoo_crumb = _yahoo_opener.open(urllib.request.Request("https://query1.finance.yahoo.com/v1/test/getcrumb", headers={"User-Agent": "Mozilla/5.0"}), timeout=20).read().decode("utf-8", "replace")
            except Exception as e:
                _yahoo_crumb = ""
                log("yahoo crumb:", e)
            if not _yahoo_crumb or "Unauthorized" in _yahoo_crumb or len(_yahoo_crumb) > 80:
                raise RuntimeError(f"yahoo 429 și crumb invalid ({e1}); crumb={(_yahoo_crumb or '')[:80]}")
        sep = "&" if "?" in url else "?"
        req = urllib.request.Request(url + sep + "crumb=" + urllib.parse.quote(_yahoo_crumb), headers={"User-Agent": "Mozilla/5.0"})
        with _yahoo_opener.open(req, timeout=40) as r:
            return r.read().decode("utf-8", "replace")

def yahoo_quotes(pairs, prev_items, tag):
    items, failed = {}, []
    for key, sym, dp in pairs:
        try:
            url = "https://query1.finance.yahoo.com/v8/finance/chart/" + urllib.parse.quote(sym, safe="") + "?range=5d&interval=1d"
            r = json.loads(yahoo_body(url))["chart"]["result"][0]
            meta = r["meta"]
            off = meta.get("gmtoffset", 0)
            px = meta.get("regularMarketPrice")
            if px is None: px = meta.get("fulldayPrice")
            ch = meta.get("fulldayChange")
            chp = meta.get("fulldayChangePercent")
            if chp is None: chp = meta.get("regularMarketChangePercent")
            if px is None:
                raise RuntimeError("fără preț")
            if ch is None and chp is not None:
                prev_px = px / (1 + chp / 100.0) if chp != -100 else None
                ch = (px - prev_px) if prev_px is not None else None
            if chp is None and ch is not None and (px - ch) != 0:
                chp = 100.0 * ch / (px - ch)
            if ch is None or chp is None:
                # rezervă: ultimele două închideri zilnice
                rows = []
                for ts, c in zip(r.get("timestamp") or [], (r.get("indicators") or {}).get("quote", [{}])[0].get("close") or []):
                    if c is None: continue
                    rows.append((dt.datetime.fromtimestamp(ts + off, UTC).strftime("%Y-%m-%d"), c))
                rmt = meta.get("regularMarketTime")
                last_d = dt.datetime.fromtimestamp(rmt + off, UTC).strftime("%Y-%m-%d") if rmt else (rows[-1][0] if rows else None)
                prev_px = None
                for d, c in reversed(rows):
                    if last_d and d < last_d:
                        prev_px = c; break
                if prev_px is None and len(rows) >= 2: prev_px = rows[-2][1]
                if prev_px is None: raise RuntimeError("fără închiderea anterioară")
                ch = px - prev_px
                chp = 100.0 * ch / prev_px if prev_px else None
            prev_px = px - ch if ch is not None else None
            rmt = meta.get("regularMarketTime")
            day = dt.datetime.fromtimestamp(rmt + off, UTC).strftime("%Y-%m-%d") if rmt else None
            item = {"sym": sym, "px": round(float(px), dp), "prev": round(float(prev_px), dp) if prev_px is not None else None,
                    "chg": round(float(ch), dp), "chp": round(float(chp), 3), "date": day}
            items[key] = item
            log(tag, key, item)
        except Exception as e:
            failed.append(sym); log(tag + " eșuat", sym, e)
            if prev_items.get(key) and prev_items[key].get("px") is not None:
                items[key] = prev_items[key]
    return items, failed

mk_items, mk_failed = yahoo_quotes(MK_Y, pmk, "mk")
if mk_failed:
    failed.extend(mk_failed)
mk = {"fetched": now_utc.isoformat(timespec="seconds").replace("+00:00", "Z"), "source": "Yahoo Finance", "items": mk_items} if mk_items else (prev.get("mk") or {})
fx_items, fx_failed = yahoo_quotes(FX_Y, pfx_prev, "fx")
if fx_failed:
    failed.extend(fx_failed)
fx = {"fetched": now_utc.isoformat(timespec="seconds").replace("+00:00", "Z"), "source": "Yahoo Finance", "items": fx_items} if fx_items else (prev.get("fx") or {})

# --- Crypto (cr): TradingView scanner (CRYPTOCAP, ETF-uri), Binance (BTC/ETH/SOL 24h), CoinGecko /global (volum 24h),
#     alternative.me (Fear & Greed, 30 zile) și Altcoin Season calculat aici (vezi alt_season). Fiecare valoare eșuată păstrează ultima valoare bună.
def cr_update(prev_cr):
    pitems = (prev_cr or {}).get("items") or {}
    items, src_fail = {}, []
    def jget(url, tries=2):
        return json.loads(get(url, ua="Mozilla/5.0", timeout=25, tries=tries))
    def tv(sym):
        j = jget("https://scanner.tradingview.com/symbol?symbol=" + urllib.parse.quote(sym) + "&fields=close,change,change_abs,volume")
        if j.get("close") is None: raise RuntimeError("fără close")
        px, chp, ch = float(j["close"]), j.get("change"), j.get("change_abs")
        if ch is None and chp is not None: ch = px - px / (1 + chp / 100)
        return {"px": px, "chg": ch, "chp": chp, "src": "TradingView " + sym}
    # Binance: variație pe 24 h glisante
    try:
        l = jget("https://data-api.binance.vision/api/v3/ticker/24hr?symbols=" + urllib.parse.quote('["BTCUSDT","ETHUSDT","SOLUSDT"]'))
        for t in l:
            k = {"BTCUSDT": "btc", "ETHUSDT": "eth", "SOLUSDT": "sol"}.get(t.get("symbol"))
            if k: items[k] = {"px": float(t["lastPrice"]), "chg": float(t["priceChange"]), "chp": float(t["priceChangePercent"]), "src": "Binance " + t["symbol"]}
    except Exception as e: log("cr Binance eșuat", e)
    TVS = {"btc": "CRYPTO:BTCUSD", "eth": "CRYPTO:ETHUSD", "sol": "CRYPTO:SOLUSD", "btcd": "CRYPTOCAP:BTC.D", "ethd": "CRYPTOCAP:ETH.D", "usdtd": "CRYPTOCAP:USDT.D",
           "total": "CRYPTOCAP:TOTAL", "total2": "CRYPTOCAP:TOTAL2", "total3": "CRYPTOCAP:TOTAL3", "ibit": "NASDAQ:IBIT", "etha": "NASDAQ:ETHA"}
    for k, sym in TVS.items():
        if k in items: continue
        try: items[k] = tv(sym)
        except Exception as e: log("cr TV eșuat", sym, e)
        time.sleep(0.3)
    # CoinGecko /global: volum 24h + rezervă pentru capitalizare și dominanțe
    try:
        g = jget("https://api.coingecko.com/api/v3/global")["data"]
        tm, pc = g["total_market_cap"]["usd"], g.get("market_cap_percentage") or {}
        items["vol"] = {"px": g["total_volume"]["usd"], "chg": None, "chp": None, "src": "CoinGecko /global"}
        cg = {"total": (tm, g.get("market_cap_change_percentage_24h_usd")), "btcd": (pc.get("btc"), None), "ethd": (pc.get("eth"), None), "usdtd": (pc.get("usdt"), None)}
        if pc.get("btc") is not None: cg["total2"] = (tm * (1 - pc["btc"] / 100), None)
        if pc.get("btc") is not None and pc.get("eth") is not None: cg["total3"] = (tm * (1 - (pc["btc"] + pc["eth"]) / 100), None)
        for k, (v, chp) in cg.items():
            if k not in items and v is not None: items[k] = {"px": v, "chg": None, "chp": chp, "src": "CoinGecko /global"}
    except Exception as e: log("cr CoinGecko global eșuat", e)
    for k in list(TVS) + ["vol"]:
        if k not in items:
            src_fail.append(k)
            if pitems.get(k): items[k] = pitems[k]
    out = {"fetched": now_utc.isoformat(timespec="seconds").replace("+00:00", "Z"), "items": items, "failed": src_fail}
    # Fear & Greed (30 de zile)
    try:
        d = jget("https://api.alternative.me/fng/?limit=30").get("data") or []
        hist = [[dt.datetime.fromtimestamp(int(x["timestamp"]), UTC).strftime("%Y-%m-%d"), int(x["value"])] for x in d][::-1]
        out["fng"] = {"v": int(d[0]["value"]), "cls": d[0].get("value_classification"), "date": hist[-1][0], "hist": hist, "src": "alternative.me"}
    except Exception as e:
        log("cr F&G eșuat", e)
        if (prev_cr or {}).get("fng"): out["fng"] = prev_cr["fng"]
    # ~50 de cereri Binance klines; indicele se mișcă o dată pe zi, nu la fiecare 15 minute
    alt_prev = (prev_cr or {}).get("alt") or {}
    if alt_prev.get("v") is not None and alt_prev.get("date") == today.isoformat():
        out["alt"] = alt_prev
        log("alt season sărit, deja azi", alt_prev.get("date"))
    else:
        try: out["alt"] = alt_season()
        except Exception as e:
            log("cr Altcoin Season eșuat", e)
            if alt_prev: out["alt"] = alt_prev
    return out

STABLE = set("usdt usdc usde dai fdusd usds pyusd usd1 tusd busd rlusd usdg susde usdd usdx usdb frax lusd gusd eurc eure usdtb usdf usd0 bfusd usdai usdp buidl ustb ousg xaut paxg u usyc gho".split())  # + tokeni pe aur / fonduri de trezorerie
WRAP = set("wbtc weth steth wsteth cbbtc weeth reth ezeth meth rseth lbtc solvbtc tbtc cbeth bnsol jitosol msol bsol wbnb wsteth wbeth sweth oseth btcb fbtc clbtc susds sdai".split())
def alt_season(n_want=50, days=90, hist_days=30):
    """Metoda Blockchaincenter: din primele 50 de monede (fără stablecoins și tokeni wrapped/staked, fără BTC), câte au crescut
    mai mult decât BTC în ultimele 90 de zile, în procente (0–100). ≥ 75 = Altcoin season, ≤ 25 = Bitcoin season.
    Lista: CoinGecko /coins/markets (top 150 după mcap, azi); prețuri: închideri zilnice Binance (perechi USDT), deci monedele fără
    pereche USDT pe Binance sau cu sub 91 de zile de istoric sunt sărite și se trece la următoarea. Istoricul pe 30 de zile folosește aceeași listă de azi."""
    mk = json.loads(get("https://api.coingecko.com/api/v3/coins/markets?vs_currency=usd&order=market_cap_desc&per_page=150&page=1", ua="Mozilla/5.0", timeout=30, tries=2))
    pairs = {t["symbol"] for t in json.loads(get("https://data-api.binance.vision/api/v3/ticker/price", ua="Mozilla/5.0", timeout=30, tries=2))}
    def kl(sym):
        if sym + "USDT" not in pairs: raise RuntimeError("fără pereche USDT pe Binance")
        j = json.loads(get(f"https://data-api.binance.vision/api/v3/klines?symbol={sym}USDT&interval=1d&limit={days + hist_days + 2}", ua="Mozilla/5.0", timeout=20, tries=2))
        return [(dt.datetime.fromtimestamp(k[0] / 1000, UTC).strftime("%Y-%m-%d"), float(k[4])) for k in j]
    btc = kl("BTC")
    if len(btc) < days + hist_days: raise RuntimeError("istoric BTC prea scurt")
    dates = [d for d, _ in btc]
    coins, skipped = [], []
    for c in mk:
        s = (c.get("symbol") or "").lower(); cid = c.get("id") or ""
        if s in STABLE or s in WRAP or s == "btc" or "usd" in s or any(w in cid for w in ("wrapped", "staked", "bridged", "-peg", "tokenized")): continue
        try:
            k = dict(kl(s.upper()))
            if sum(1 for d in dates if d in k) < days + 1: raise RuntimeError("istoric scurt")
            coins.append((s.upper(), k))
        except Exception:
            skipped.append(s.upper())
        if len(coins) >= n_want: break
        time.sleep(0.1)
    if len(coins) < 30: raise RuntimeError(f"doar {len(coins)} monede eligibile")
    bc = dict(btc); hist = []
    for i in range(len(dates) - hist_days, len(dates)):
        d, d0 = dates[i], dates[i - days]
        rb = bc[d] / bc[d0] - 1
        el = [(k[d] / k[d0] - 1) for _, k in coins if d in k and d0 in k]
        if len(el) >= 30: hist.append([d, round(100 * sum(1 for r in el if r > rb) / len(el))])
    if not hist: raise RuntimeError("istoric gol")
    return {"v": hist[-1][1], "date": hist[-1][0], "hist": hist, "n": len(coins), "coins": [s for s, _ in coins], "skipped": skipped[:40],
            "method": "top 50 CoinGecko excluding stablecoins/wrapped, 90-day return vs BTC (Binance daily closes)", "src": "computed (CoinGecko + Binance)"}

cr = cr_update(prev.get("cr"))


# --- Money flow (Unde s-au dus banii): variații pe zile calendaristice din închideri zilnice
# Yahoo (DXY, TLT, S&P, Nasdaq, GC=F, SI=F, CL=F, HG=F, BTC-USD). TOTAL3 din istoric public CMC.
# Pentru un simbol eșuat se păstrează ultima valoare; dacă toate cad, rămâne money_flow anterior.
MF_YAHOO = [
    ("dxy", "DX-Y.NYB", "TVC:DXY", True),
    ("tlt", "TLT", "NASDAQ:TLT", True),
    ("spx", "^GSPC", "SP:SPX", True),
    ("ndx", "^NDX", "NASDAQ:NDX", True),
    # futures COMEX, nu spot — live overlay oprit (TVC:GOLD / TVC:SILVER diferă material)
    ("gold", "GC=F", "TVC:GOLD", False),
    ("silver", "SI=F", "TVC:SILVER", False),
    ("wti", "CL=F", "NYMEX:CL1!", True),
    ("copper", "HG=F", "COMEX:HG1!", True),
    ("btc", "BTC-USD", "BINANCE:BTCUSDT", True),
]
MF_PERIODS = (1, 7, 30, 90)

def mf_on_or_before(rows, target):
    hit = None
    for d, c in rows:
        if d <= target:
            hit = (d, c)
        else:
            break
    return hit

def mf_yahoo_rows(sym):
    url = "https://query1.finance.yahoo.com/v8/finance/chart/" + urllib.parse.quote(sym, safe="") + "?range=1y&interval=1d"
    r = json.loads(yahoo_body(url))["chart"]["result"][0]
    meta = r["meta"]
    off = meta.get("gmtoffset", 0)
    rows = []
    for ts, c in zip(r.get("timestamp") or [], (r.get("indicators") or {}).get("quote", [{}])[0].get("close") or []):
        if c is None:
            continue
        rows.append((dt.datetime.fromtimestamp(ts + off, UTC).strftime("%Y-%m-%d"), float(c)))
    px = meta.get("regularMarketPrice")
    rmt = meta.get("regularMarketTime")
    latest_d = dt.datetime.fromtimestamp(rmt + off, UTC).strftime("%Y-%m-%d") if rmt else (rows[-1][0] if rows else None)
    if px is not None and latest_d:
        if rows and rows[-1][0] == latest_d:
            rows[-1] = (latest_d, float(px))
        elif not rows or rows[-1][0] < latest_d:
            rows.append((latest_d, float(px)))
    if not rows:
        raise RuntimeError("fără închideri")
    latest_px = float(px if px is not None else rows[-1][1])
    return rows, latest_d, latest_px

def mf_total3_rows():
    start = int((now_utc - dt.timedelta(days=200)).timestamp())
    end = int(now_utc.timestamp())
    url = "https://api.coinmarketcap.com/data-api/v3/global-metrics/quotes/historical?timeEnd=%d&timeStart=%d&interval=1d" % (end, start)
    j = json.loads(get(url, ua="Mozilla/5.0", timeout=40, tries=2))
    quotes = (j.get("data") or {}).get("quotes") or []
    acc = {}
    for q in quotes:
        d = (q.get("timestamp") or "")[:10]
        btc, eth = q.get("btcDominance"), q.get("ethDominance")
        mcap = ((q.get("quote") or [{}])[0]).get("totalMarketCap")
        if not d or mcap is None or btc is None or eth is None:
            continue
        acc[d] = float(mcap) * (1.0 - (float(btc) + float(eth)) / 100.0)
    rows = sorted(acc.items())
    if not rows:
        raise RuntimeError("fără istoric TOTAL3")
    latest_d, latest_px = rows[-1][0], rows[-1][1]
    try:
        j2 = json.loads(get("https://api.coinmarketcap.com/data-api/v3/global-metrics/quotes/latest", ua="Mozilla/5.0", timeout=20, tries=2))
        data = (j2.get("data") or {})
        btc, eth = data.get("btcDominance"), data.get("ethDominance")
        q0 = ((data.get("quotes") or [None])[0]) or {}
        mcap = q0.get("totalMarketCap")
        lu = q0.get("last_updated") or ""
        if mcap is not None and btc is not None and eth is not None:
            px = float(mcap) * (1.0 - (float(btc) + float(eth)) / 100.0)
            try:
                from zoneinfo import ZoneInfo
                ld = dt.datetime.fromisoformat(lu.replace("Z", "+00:00")).astimezone(ZoneInfo("Europe/Amsterdam")).date().isoformat()
            except Exception:
                ld = (lu[:10] if len(lu) >= 10 else latest_d)
            if ld:
                if rows[-1][0] == ld:
                    rows[-1] = (ld, px)
                elif rows[-1][0] < ld:
                    rows.append((ld, px))
                latest_d, latest_px = ld, px
    except Exception as e:
        log("mf TOTAL3 latest sărit", e)
    return rows, latest_d, latest_px

def money_flow_update(prev_mf):
    prev_items = (prev_mf or {}).get("items") or {}
    items, src_fail = {}, []
    try:
        from zoneinfo import ZoneInfo
        asof_d = now_utc.astimezone(ZoneInfo("Europe/Amsterdam")).date().isoformat()
    except Exception:
        asof_d = now_utc.date().isoformat()
    today = dt.date.fromisoformat(asof_d)

    def pack(key, sym, tv, live, rows, latest_d, latest_px):
        refs, pcts = {}, {}
        for n in MF_PERIODS:
            target = (today - dt.timedelta(days=n)).isoformat()
            hit = mf_on_or_before(rows, target)
            if hit and latest_px and hit[1]:
                refs[str(n)] = {"d": hit[0], "px": hit[1]}
                pcts[str(n)] = 100.0 * (latest_px / hit[1] - 1.0)
            else:
                refs[str(n)] = None
                pcts[str(n)] = None
        return {"id": key, "sym": sym, "tv": tv, "live": bool(live), "latest": latest_px,
                "latest_date": latest_d, "ref": refs, "pct": pcts}

    for key, sym, tv, live in MF_YAHOO:
        try:
            rows, latest_d, latest_px = mf_yahoo_rows(sym)
            items[key] = pack(key, sym, tv, live, rows, latest_d, latest_px)
            log("mf", key, {k: (round(v, 3) if v is not None else None) for k, v in items[key]["pct"].items()})
        except Exception as e:
            src_fail.append(sym)
            log("mf eșuat", sym, e)
            if prev_items.get(key):
                items[key] = prev_items[key]
        time.sleep(0.15)

    try:
        rows, latest_d, latest_px = mf_total3_rows()
        items["total3"] = pack("total3", "CRYPTOCAP:TOTAL3", "CRYPTOCAP:TOTAL3", False, rows, latest_d, latest_px)
        log("mf", "total3", {k: (round(v, 3) if v is not None else None) for k, v in items["total3"]["pct"].items()})
    except Exception as e:
        src_fail.append("TOTAL3")
        log("mf eșuat TOTAL3", e)
        if prev_items.get("total3"):
            items["total3"] = prev_items["total3"]

    if src_fail:
        failed.extend(src_fail)
    if not items:
        return prev_mf or {}
    return {"fetched": now_utc.isoformat(timespec="seconds").replace("+00:00", "Z"),
            "asof": asof_d,
            "source": "Yahoo Finance (daily closes); gold/silver: COMEX futures GC=F/SI=F; TOTAL3: CoinMarketCap global mcap × (1 − BTC − ETH dominance)",
            "failed": src_fail, "items": items}

mf = money_flow_update(prev.get("money_flow"))


# --- ETF flows (Intră sau ies banii din ETF-uri?): Farside Investors, US$ milioane
# Cele 3 fonduri afișate sunt FIXE = cele mai mari după AUM (nu după flux). Sursă AUM: stockanalysis.com/list/{bitcoin,ethereum}-etfs
# (coloana Assets), verificat 2026-12-02 cu coin365.io/etf/{bitcoin,ethereum}, cryptonisation.pro/en/crypto-etf/ethereum-etf, ishares.com (ETHA).
ETF_AUM_ASOF = "2026-12-02"
ETF_AUM_SOURCE = "stockanalysis.com ETF lists (Assets), confirmed by coin365.io and cryptonisation.pro"
ETF_FUNDS = {
    "btc": {"url": "https://farside.co.uk/bitcoin-etf-flow-all-data/", "key": "BTC", "total_name": "Total Bitcoin", "total_ticker": "BTC ETF",
            "funds": [("IBIT", "BlackRock", 44110), ("FBTC", "Fidelity", 10090), ("GBTC", "Grayscale", 7200)]},
    "eth": {"url": "https://farside.co.uk/ethereum-etf-flow-all-data/", "key": "ETH", "total_name": "Total Ethereum", "total_ticker": "ETH ETF",
            "funds": [("ETHA", "BlackRock", 4180), ("ETH", "Grayscale Mini", 1470), ("ETHE", "Grayscale", 1110)]},
}
ETF_PERIODS = (1, 7, 30, 90)

def etf_cell_num(t):
    t = (t or "").strip().replace("\xa0", " ").replace("$", "").replace(",", "").replace("*", "").strip()
    if t in ("", "-", "–", "—"): return None
    neg = t.startswith("(") and t.endswith(")")
    if neg: t = t[1:-1]
    v = float(t)
    return -v if neg else v

def etf_parse_farside(html):
    """Farside: <tr> nenchise -> aplatizăm celulele și tăiem la fiecare dată. Întoarce (coloane, {dată: {coloană: valoare|None}})."""
    import re
    i = html.find('<table class="etf"')
    if i < 0: i = html.find("<table")
    j = html.find("</table>", i)
    if i < 0 or j < 0: raise RuntimeError("tabel Farside lipsă")
    cells = [re.sub(r"\s+", " ", re.sub(r"<[^>]+>", "", c[1]).replace("&nbsp;", " ")).strip() for c in re.findall(r"<t([dh])[^>]*>(.*?)</t\1>", html[i:j], re.S)]
    dre = re.compile(r"^(\d{1,2}) ([A-Za-z]{3}) (\d{4})$")
    first = next((k for k, c in enumerate(cells) if dre.match(c)), None)
    if first is None: raise RuntimeError("fără date în tabel")
    head = cells[:first]
    if "Total" not in head: raise RuntimeError("antet fără Total")
    cols = head[: head.index("Total") + 1]          # [Date/'' , fonduri..., Total]; urmează rânduri Fee/Seed, ignorate
    n = len(cols)
    mons = {m: k + 1 for k, m in enumerate(["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"])}
    rows = {}
    for k in range(first, len(cells)):
        m = dre.match(cells[k])
        if not m or k + n > len(cells): continue
        chunk = cells[k + 1: k + n]
        if any(dre.match(x) for x in chunk): continue   # rând trunchiat
        d = dt.date(int(m.group(3)), mons[m.group(2)], int(m.group(1))).isoformat()
        rows[d] = {cols[q + 1]: etf_cell_num(chunk[q]) for q in range(n - 1)}
    return cols[1:], rows

def etf_build(cfg, html):
    cols, rows = etf_parse_farside(html)
    fund_cols = cols[:-1]
    for t, _n, _a in cfg["funds"]:
        if t not in fund_cols: raise RuntimeError("fond lipsă în Farside: " + t)
    # zi publicată = cel puțin un fond are valoare (rândurile viitoare/sărbători sunt doar „-")
    pub = sorted(d for d, r in rows.items() if any(r.get(c) is not None for c in fund_cols))
    if not pub: raise RuntimeError("nicio zi publicată")
    latest = pub[-1]
    # control de coerență pe ultimele zile: suma fondurilor ~ coloana Total (prinde coloane decalate)
    for d in pub[-10:]:
        r = rows[d]; sm = sum(r[c] or 0.0 for c in fund_cols); tt = r.get("Total")
        if tt is None or abs(sm - tt) > 1.0: raise RuntimeError("suma fondurilor ≠ Total pe %s (%.1f vs %s)" % (d, sm, tt))
    ld = dt.date.fromisoformat(latest)
    def agg(col):
        out = {}
        for n in ETF_PERIODS:
            lo = (ld - dt.timedelta(days=n)).isoformat()
            if n == 1: days = [latest]
            else: days = [d for d in pub if lo < d <= latest]
            out[str(n)] = round(sum(rows[d].get(col) or 0.0 for d in days), 1)
        return out
    return {"latest_date": latest, "unit": "USD mil.",
            "aum_source": ETF_AUM_SOURCE, "aum_asof": ETF_AUM_ASOF,
            "total_name": cfg["total_name"], "total_ticker": cfg["total_ticker"],
            "total": agg("Total"),
            "funds": [{"ticker": t, "name": nm, "aum_musd": a, "p": agg(t)} for t, nm, a in cfg["funds"]]}

def etf_update(prev_etf):
    prev_etf = prev_etf if isinstance(prev_etf, dict) else {}
    out = {k: v for k, v in prev_etf.items() if k in ETF_FUNDS}
    st = {}
    for key, cfg in ETF_FUNDS.items():
        try:
            new = etf_build(cfg, get(cfg["url"], ua=CHROME, timeout=40, tries=3))
            old = out.get(key) or {}
            if old.get("latest_date") and new["latest_date"] < old["latest_date"]:
                st[key] = {"status": "păstrat (dată mai veche)", "latest": old["latest_date"], "seen": new["latest_date"]}
            else:
                out[key] = new; st[key] = {"status": "ok", "latest": new["latest_date"]}
            log("etf", key, new["latest_date"], new["total"])
        except Exception as e:
            failed.append("ETF-" + cfg["key"]); st[key] = {"status": "eșuat", "error": str(e)[:200]}
            log("etf eșuat", key, e)
    if not any(k in out for k in ETF_FUNDS):
        return prev_etf, st
    dates = [out[k]["latest_date"] for k in ETF_FUNDS if k in out]
    out["asof"] = max(dates)
    out["source"] = "Farside Investors (US$ mil.)"
    out["fetched"] = now_utc.isoformat(timespec="seconds").replace("+00:00", "Z")
    return out, st

etf, etf_status = etf_update(prev.get("etf"))

# --- Sectoare S&P 500 (Ce sectoare cresc în S&P 500): ETF-uri sectoriale SPDR; TradingView scanner, rezervă Yahoo
SEC_LIST = [
    ("tech", "Tehnologie", "XLK"), ("health", "Sănătate", "XLV"), ("fin", "Financiar", "XLF"),
    ("disc", "Consum discreționar", "XLY"), ("staples", "Consum de bază", "XLP"), ("comm", "Comunicații", "XLC"),
    ("ind", "Industrie", "XLI"), ("energy", "Energie", "XLE"), ("util", "Utilități", "XLU"),
    ("mat", "Materiale", "XLB"), ("re", "Imobiliare", "XLRE"),
]
SEC_COLS = ["close", "change", "Perf.W", "Perf.1M", "Perf.3M", "time"]

def sec_ny_date(ts):
    try:
        from zoneinfo import ZoneInfo
        return dt.datetime.fromtimestamp(ts, ZoneInfo("America/New_York")).date().isoformat()
    except Exception:
        return dt.datetime.fromtimestamp(ts - 5 * 3600, UTC).date().isoformat()

def sec_tv_scan():
    body = json.dumps({"symbols": {"tickers": ["AMEX:" + s[2] for s in SEC_LIST]}, "columns": SEC_COLS}).encode()
    last = None
    for k in range(3):
        try:
            req = urllib.request.Request("https://scanner.tradingview.com/america/scan", data=body, headers={"Content-Type": "application/json", "User-Agent": "Mozilla/5.0"})
            with urllib.request.urlopen(req, timeout=25) as r:
                j = json.loads(r.read().decode("utf-8", "replace"))
            return {x["s"].split(":")[-1]: dict(zip(SEC_COLS, x["d"])) for x in (j.get("data") or [])}
        except Exception as e:
            last = e; log("  retry sectors TV", k + 1, e); time.sleep(2 + 2 * k)
    raise RuntimeError(str(last))

def sec_from_tv(row):
    vals = [row.get(c) for c in SEC_COLS]
    if any(v is None for v in vals): raise RuntimeError("câmpuri lipsă")
    px, p1, p7, p30, p90, ts = vals
    pct = {"1": float(p1), "7": float(p7), "30": float(p30), "90": float(p90)}
    if any(abs(v) > 100 for v in pct.values()) or not px or px <= 0: raise RuntimeError("valori nerealiste")
    return {"close": float(px), "pct": pct, "date": sec_ny_date(int(ts)), "src": "TradingView"}

def sec_from_yahoo(sym, today_nl):
    rows, latest_d, latest_px = mf_yahoo_rows(sym)
    pct = {}
    for n in MF_PERIODS:
        hit = mf_on_or_before(rows, (today_nl - dt.timedelta(days=n)).isoformat())
        if not hit or not hit[1]: raise RuntimeError("istoric insuficient")
        pct[str(n)] = 100.0 * (latest_px / hit[1] - 1.0)
    return {"close": float(latest_px), "pct": pct, "date": latest_d, "src": "Yahoo Finance"}

def sectors_update(prev_sec):
    prev_sec = prev_sec if isinstance(prev_sec, dict) else {}
    prev_items = prev_sec.get("items") or {}
    items, st = {}, {}
    try:
        from zoneinfo import ZoneInfo
        today_nl = now_utc.astimezone(ZoneInfo("Europe/Amsterdam")).date()
    except Exception:
        today_nl = now_utc.date()
    try:
        tv_rows = sec_tv_scan()
    except Exception as e:
        tv_rows = {}; log("sectors TV eșuat", e)
    for key, name, tick in SEC_LIST:
        new, err = None, None
        try:
            new = sec_from_tv(tv_rows[tick]) if tick in tv_rows else None
            if new is None: err = "TV: simbol lipsă"
        except Exception as e:
            err = "TV: " + str(e)[:80]
        if new is None:
            try:
                new = sec_from_yahoo(tick, today_nl)
            except Exception as e:
                err = (err or "") + "; Yahoo: " + str(e)[:80]
            time.sleep(0.15)
        old = prev_items.get(key)
        if new is None:
            failed.append("SEC-" + tick); st[tick] = {"status": "eșuat", "error": err}
            if old: items[key] = old
            continue
        if old and old.get("date") and new["date"] < old["date"]:
            st[tick] = {"status": "păstrat (dată mai veche)", "latest": old["date"], "seen": new["date"]}
            items[key] = old; continue
        items[key] = {"id": key, "name": name, "ticker": tick, "tv": "AMEX:" + tick, **new}
        st[tick] = {"status": "ok", "src": new["src"], "latest": new["date"]}
        log("sectors", tick, new["src"], new["date"], {k: round(v, 2) for k, v in new["pct"].items()})
    if not items:
        return prev_sec, st
    out = {"fetched": now_utc.isoformat(timespec="seconds").replace("+00:00", "Z"),
           "asof": max(i["date"] for i in items.values()),
           "source": "ETF-urile sectoriale SPDR (XLK, XLV, XLF, XLY, XLP, XLC, XLI, XLE, XLU, XLB, XLRE); TradingView scanner, rezervă Yahoo Finance",
           "items": items}
    return out, st

sectors, sectors_status = sectors_update(prev.get("sectors"))

if not series and not tlt:
    log("nimic descărcat și nimic salvat: nu scriu data.json"); sys.exit(0)

def strip(o):  # câmpurile de timp nu intră în comparație (commit doar dacă datele s-au schimbat)
    return {"fc": o.get("fc"), "fred": {"series": (o.get("fred") or {}).get("series")}, "tlt": {k: v for k, v in (o.get("tlt") or {}).items() if k != "fetched"}, "mk": {k: v for k, v in (o.get("mk") or {}).items() if k != "fetched"}, "fx": {k: v for k, v in (o.get("fx") or {}).items() if k != "fetched"}, "cr": {k: v for k, v in (o.get("cr") or {}).items() if k != "fetched"}, "money_flow": {k: v for k, v in (o.get("money_flow") or {}).items() if k != "fetched"}, "etf": {k: v for k, v in (o.get("etf") or {}).items() if k != "fetched"}, "sectors": {k: v for k, v in (o.get("sectors") or {}).items() if k != "fetched"}}
new = {"fred": {"fetched": now_utc.strftime("%Y-%m-%d %H:%M"), "series": series}, "tlt": tlt or {}, "fc": fc, "mk": mk, "fx": fx, "cr": cr, "money_flow": mf, "etf": etf, "sectors": sectors, "updated": now_utc.isoformat(timespec="seconds").replace("+00:00", "Z")}
if prev and strip(prev) == strip(new):
    log("date neschimbate: nu rescriu data.json"); sys.exit(0)
new["status"] = {"failed": failed, "treasury": treas, "etf": etf_status, "sectors": sectors_status}
with open(OUT, "w", encoding="utf-8") as f: json.dump(new, f, separators=(",", ":"), ensure_ascii=False)
log("scris", OUT, "eșuate:", failed or "niciuna")
sys.exit(0)
