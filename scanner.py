import argparse
import html
import io
import json
import math
import os
import re
import time
from urllib.parse import quote
import zipfile
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

import numpy as np
import pandas as pd
import requests

IST = timezone(timedelta(hours=5, minutes=30))
DATA_DIR = Path("data")
DOCS_DIR = Path("docs")
HISTORY_PATH = DATA_DIR / "history.parquet"
SIGNALS_PATH = DOCS_DIR / "signals.json"

HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
        "AppleWebKit/537.36 (KHTML, like Gecko) "
        "Chrome/132.0.0.0 Safari/537.36"
    ),
    "Accept": "*/*",
    "Accept-Language": "en-US,en;q=0.9",
}

NSE_UDIFF_URL = (
    "https://nsearchives.nseindia.com/content/cm/"
    "BhavCopy_NSE_CM_0_0_0_{ymd}_F_0000.csv.zip"
)
NSE_EQUITY_LIST_URL = (
    "https://nsearchives.nseindia.com/content/equities/EQUITY_L.csv"
)
BSE_EQUITY_LIST_URL = (
    "https://api.bseindia.com/BseIndiaAPI/api/ListofScripData/w"
)
BSE_UDIFF_URL = (
    "https://www.bseindia.com/download/BhavCopy/Equity/"
    "BhavCopy_BSE_CM_0_0_0_{ymd}_F_0000.CSV"
)
NSE_QUOTE_URL = "https://www.nseindia.com/api/quote-equity"
SCREENER_COMPANY_URL = "https://www.screener.in/company/{}/"


def parse_udiff_df(raw_bytes: bytes, is_zip: bool, exchange: str, req_date: date):
    """Parse an NSE/BSE UDiFF CM bhavcopy and verify TradDt matches req_date."""
    if is_zip:
        with zipfile.ZipFile(io.BytesIO(raw_bytes)) as zf:
            csv_names = [n for n in zf.namelist() if n.lower().endswith(".csv")]
            if not csv_names:
                return None
            with zf.open(csv_names[0]) as f:
                df = pd.read_csv(f, dtype=str, keep_default_na=False)
    else:
        df = pd.read_csv(io.BytesIO(raw_bytes), dtype=str, keep_default_na=False)

    df.columns = [c.strip() for c in df.columns]
    needed = {
        "TradDt", "Sgmt", "FinInstrmTp", "FinInstrmId", "ISIN",
        "TckrSymb", "OpnPric", "HghPric", "LwPric", "ClsPric", "TtlTradgVol",
    }
    if not needed.issubset(df.columns):
        return None

    for col in ["TradDt", "Sgmt", "FinInstrmTp", "FinInstrmId", "ISIN", "TckrSymb"]:
        df[col] = df[col].str.strip()
    if "SctySrs" in df.columns:
        df["SctySrs"] = df["SctySrs"].str.strip()

    actual_dates = set(df["TradDt"].unique())
    expected = req_date.strftime("%Y-%m-%d")
    if expected not in actual_dates:
        return None
    df = df[df["TradDt"] == expected]

    df = df[(df["Sgmt"] == "CM") & (df["FinInstrmTp"] == "STK")]
    df = df[df["ISIN"].str.startswith("INE", na=False)]
    if exchange == "NSE" and "SctySrs" in df.columns:
        df = df[df["SctySrs"].isin({"EQ", "BE", "BZ"})]

    if df.empty:
        return None

    out = pd.DataFrame({
        "date": df["TradDt"],
        "ex": exchange,
        "id": df["TckrSymb"] if exchange == "NSE" else df["FinInstrmId"],
        "sym": df["TckrSymb"].where(df["TckrSymb"] != "", df["FinInstrmId"]),
        "isin": df["ISIN"],
        "open": pd.to_numeric(df["OpnPric"].str.strip(), errors="coerce"),
        "high": pd.to_numeric(df["HghPric"].str.strip(), errors="coerce"),
        "low": pd.to_numeric(df["LwPric"].str.strip(), errors="coerce"),
        "close": pd.to_numeric(df["ClsPric"].str.strip(), errors="coerce"),
        "vol": pd.to_numeric(df["TtlTradgVol"].str.strip(), errors="coerce").fillna(0.0),
    })
    out = out.dropna(subset=["open", "high", "low", "close"])
    out = out[out["close"] > 0]
    out = out.drop_duplicates(subset=["ex", "id", "date"], keep="last")
    return out


def fetch_bhavcopy_day(session: requests.Session, exchange: str, d: date):
    ymd = d.strftime("%Y%m%d")
    url = NSE_UDIFF_URL.format(ymd=ymd) if exchange == "NSE" else BSE_UDIFF_URL.format(ymd=ymd)
    is_zip = exchange == "NSE"
    for attempt in range(3):
        try:
            r = session.get(url, headers=HEADERS, timeout=25)
            if r.status_code == 404:
                return None, "missing"
            if r.status_code in (403, 429):
                time.sleep(2.5 * (attempt + 1))
                continue
            r.raise_for_status()
            parsed = parse_udiff_df(r.content, is_zip=is_zip, exchange=exchange, req_date=d)
            return parsed, "ok" if parsed is not None else "holiday"
        except Exception:
            time.sleep(2.0 * (attempt + 1))
    return None, "blocked"


def fetch_bhavcopy_range(dates: list[date], exchanges=("NSE", "BSE"), delay=0.9):
    frames = []
    session = requests.Session()
    for ex in exchanges:
        blocked_streak = 0
        ok_count = 0
        for d in dates:
            df, status = fetch_bhavcopy_day(session, ex, d)
            if status == "blocked":
                blocked_streak += 1
                print(f"[{ex}] {d}: blocked/timeout ({blocked_streak})")
                if blocked_streak >= 4:
                    print(f"[{ex}] Stopping loop after consecutive blocks.")
                    break
            elif status == "ok" and df is not None:
                blocked_streak = 0
                ok_count += 1
                frames.append(df)
                print(f"[{ex}] {d}: {len(df)} rows")
            else:
                blocked_streak = 0
            time.sleep(delay)
        print(f"[{ex}] Completed range fetch: {ok_count} trading days.")
    return pd.concat(frames, ignore_index=True) if frames else pd.DataFrame()


def fetch_nse_equity_universe() -> pd.DataFrame:
    r = requests.get(NSE_EQUITY_LIST_URL, headers=HEADERS, timeout=25)
    r.raise_for_status()
    df = pd.read_csv(io.BytesIO(r.content), dtype=str, keep_default_na=False)
    df.columns = [c.strip() for c in df.columns]
    needed = {"SYMBOL", "ISIN NUMBER", "SERIES"}
    if not needed.issubset(df.columns):
        raise ValueError("NSE equity list is missing expected columns.")
    universe = pd.DataFrame({
        "sym": df["SYMBOL"].str.strip(),
        "isin": df["ISIN NUMBER"].str.strip(),
        "series": df["SERIES"].str.strip(),
    }).query("series in ['EQ', 'BE', 'BZ']")
    return universe[universe["sym"] != ""].drop_duplicates(subset=["sym"], keep="last")


def fetch_bse_equity_universe() -> pd.DataFrame:
    headers = {
        **HEADERS,
        "Accept": "application/json,text/plain,*/*",
        "Origin": "https://www.bseindia.com",
        "Referer": "https://www.bseindia.com/corporates/List_Scrips.html",
    }
    params = {
        "Group": "",
        "Scripcode": "",
        "industry": "",
        "segment": "Equity",
        "status": "Active",
    }
    response = requests.get(BSE_EQUITY_LIST_URL, params=params, headers=headers, timeout=25)
    response.raise_for_status()
    payload = response.json()
    if not isinstance(payload, list):
        raise ValueError("BSE active equity list returned an unexpected response.")
    df = pd.DataFrame(payload)
    needed = {"SCRIP_CD", "ISIN_NUMBER"}
    if not needed.issubset(df.columns):
        raise ValueError("BSE active equity list is missing expected columns.")
    symbol = df.get("scrip_id", df["SCRIP_CD"]).fillna("").astype(str).str.strip()
    columns = {
        re.sub(r"[^a-z0-9]", "", str(name).lower()): name
        for name in df.columns
    }

    def optional_column(names):
        source = next((columns[name] for name in names if name in columns), None)
        return df[source] if source else pd.Series("", index=df.index)

    universe = pd.DataFrame({
        "id": (
            df["SCRIP_CD"].fillna("").astype(str)
            .str.replace(r"\.0$", "", regex=True).str.strip()
        ),
        "sym": symbol,
        "isin": df["ISIN_NUMBER"].fillna("").astype(str).str.strip().str.upper(),
        "sector": optional_column(("industry", "sector")).fillna("").astype(str).str.strip(),
        "issuedSize": optional_column(("issuedsize", "sharesoutstanding")),
        "marketCap": optional_column(("marketcaprupees", "marketcapitalizationrupees")),
    })
    universe = universe[
        (universe["id"] != "") &
        universe["isin"].str.startswith("INE", na=False)
    ]
    universe["sym"] = universe["sym"].where(universe["sym"] != "", universe["id"])
    return universe.drop_duplicates(subset=["id"], keep="last")


def parse_screener_metadata(page: str) -> dict:
    text = html.unescape(re.sub(r"<[^>]+>", " ", page))
    text = re.sub(r"\s+", " ", text)
    cap = re.search(
        r"Market\s*Cap\s*₹?\s*([\d,]+(?:\.\d+)?)\s*Cr\.?",
        text,
        re.IGNORECASE,
    )
    sector = None
    for anchor in re.findall(r"<a\b[^>]*>.*?</a>", page, re.IGNORECASE | re.DOTALL):
        href = re.search(r"""href=["']([^"']+)["']""", anchor, re.IGNORECASE)
        title = re.search(r"""title=["']([^"']+)["']""", anchor, re.IGNORECASE)
        if not href or "/market/" not in href.group(1) or not title:
            continue
        if title.group(1) not in {"Sector", "Broad Sector", "Broad Industry", "Industry"}:
            continue
        candidate = re.sub(r"<[^>]+>", " ", anchor)
        candidate = re.sub(r"\s+", " ", html.unescape(candidate)).strip()
        if candidate:
            sector = candidate
    return {
        "market_cap_cr": float(cap.group(1).replace(",", "")) if cap else None,
        "sector": sector,
    }


def enrich_signal_metadata(signals: list[dict], bse_universe: pd.DataFrame | None) -> dict:
    """Use exchange metadata first, then Screener.in for missing fields."""
    bse_by_id = {}
    if bse_universe is not None and not bse_universe.empty:
        bse_by_id = {
            str(row["id"]): row
            for _, row in bse_universe.iterrows()
        }

    nse_signals = [signal for signal in signals if signal["ex"] == "NSE"]
    metadata_errors = 0
    nse_session = requests.Session()
    nse_session.headers.update({
        **HEADERS,
        "Accept": "application/json,text/plain,*/*",
        "Referer": "https://www.nseindia.com/",
    })
    nse_ready = not nse_signals
    if nse_signals:
        try:
            nse_session.get("https://www.nseindia.com/", timeout=15).raise_for_status()
            nse_ready = True
        except requests.RequestException as error:
            metadata_errors += 1
            print(f"[metadata] NSE session unavailable: {error}")

    def number(value):
        try:
            result = float(str(value).replace(",", "").strip())
        except (TypeError, ValueError):
            return None
        return result if math.isfinite(result) and result > 0 else None

    failed_streak = 0
    if nse_ready:
        for index, signal in enumerate(nse_signals):
            try:
                response = nse_session.get(
                    NSE_QUOTE_URL,
                    params={"symbol": signal["sym"]},
                    timeout=10,
                )
                response.raise_for_status()
                payload = response.json()
                security = payload.get("securityInfo") or {}
                industry = payload.get("industryInfo") or {}
                meta = payload.get("metadata") or {}
                signal["sector"] = (
                    industry.get("sector")
                    or industry.get("industry")
                    or meta.get("industry")
                    or None
                )
                shares = number(security.get("issuedSize"))
                signal["market_cap_cr"] = (
                    round(signal["close"] * shares / 10_000_000, 2)
                    if shares is not None else None
                )
                failed_streak = 0
            except (requests.RequestException, ValueError, TypeError) as error:
                metadata_errors += 1
                failed_streak += 1
                print(f"[metadata] NSE quote unavailable for {signal['sym']}: {error}")
                signal["sector"] = None
                signal["market_cap_cr"] = None
                if failed_streak >= 5:
                    remaining = len(nse_signals) - index - 1
                    metadata_errors += remaining
                    print("[metadata] Stopping NSE lookups after consecutive failures.")
                    break
            time.sleep(0.25)

    for signal in signals:
        signal.setdefault("sector", None)
        signal.setdefault("market_cap_cr", None)
        if signal["ex"] == "BSE":
            listing = bse_by_id.get(str(signal["id"]))
            if listing is not None:
                signal["sector"] = str(listing.get("sector", "")).strip() or None
                shares = number(listing.get("issuedSize"))
                market_cap = number(listing.get("marketCap"))
                if shares is not None:
                    signal["market_cap_cr"] = round(
                        signal["close"] * shares / 10_000_000, 2
                    )
                elif market_cap is not None:
                    signal["market_cap_cr"] = round(market_cap / 10_000_000, 2)

    missing = [
        signal for signal in signals
        if signal["market_cap_cr"] is None or not signal["sector"]
    ]
    screener_session = requests.Session()
    screener_session.headers.update({
        **HEADERS,
        "Accept": "text/html,application/xhtml+xml",
        "Referer": "https://www.screener.in/",
    })
    screener_blocked = 0
    stop_screener = False
    for signal in missing:
        keys = [signal["sym"]]
        if signal["ex"] == "BSE" and str(signal["id"]) != signal["sym"]:
            keys.append(str(signal["id"]))
        for key in keys:
            try:
                response = screener_session.get(
                    SCREENER_COMPANY_URL.format(quote(key, safe="")),
                    timeout=10,
                )
                response.raise_for_status()
                parsed = parse_screener_metadata(response.text)
                if signal["market_cap_cr"] is None:
                    signal["market_cap_cr"] = parsed["market_cap_cr"]
                if not signal["sector"]:
                    signal["sector"] = parsed["sector"]
                screener_blocked = 0
                if signal["market_cap_cr"] is not None and signal["sector"]:
                    break
            except requests.HTTPError as error:
                metadata_errors += 1
                status = error.response.status_code if error.response is not None else None
                print(f"[metadata] Screener.in lookup unavailable for {key}: {error}")
                if status in {403, 429}:
                    screener_blocked += 1
                else:
                    screener_blocked = 0
                if screener_blocked >= 3:
                    print("[metadata] Stopping Screener.in lookups after repeated rate limits.")
                    stop_screener = True
                    break
            except (requests.RequestException, ValueError) as error:
                metadata_errors += 1
                screener_blocked = 0
                print(f"[metadata] Screener.in lookup unavailable for {key}: {error}")
            time.sleep(1.0)
        if stop_screener:
            break

    return {
        "market_cap_available": sum(signal["market_cap_cr"] is not None for signal in signals),
        "sector_available": sum(bool(signal["sector"]) for signal in signals),
        "metadata_errors": metadata_errors,
    }


def bootstrap_with_yfinance(existing_df: pd.DataFrame, max_tickers: int = 10000) -> pd.DataFrame:
    """Fallback Day-1 1Y daily history bootstrap via Yahoo Finance."""
    import yfinance as yf

    tickers_meta = []
    try:
        nse_uni = fetch_nse_equity_universe()
    except Exception as e:
        print(f"[yfinance fallback] Could not fetch NSE equity universe: {e}")
        nse_uni = pd.DataFrame()
    if not nse_uni.empty:
        for _, row in nse_uni.head(max_tickers).iterrows():
            tickers_meta.append(("NSE", row["sym"], row["sym"], row["isin"], f"{row['sym']}.NS"))

    nse_isins = set(m[3] for m in tickers_meta)
    try:
        bse_uni = fetch_bse_equity_universe()
    except Exception as e:
        print(f"[yfinance fallback] Could not fetch BSE equity universe: {e}")
        bse_uni = pd.DataFrame()
    known_keys = {(meta[0], meta[1]) for meta in tickers_meta}
    for _, row in bse_uni.iterrows():
        if row["isin"] not in nse_isins and len(tickers_meta) < max_tickers * 2:
            tickers_meta.append((
                "BSE", str(row["id"]), str(row["sym"]), str(row["isin"]),
                f"{row['sym']}.BO",
            ))
            known_keys.add(("BSE", str(row["id"])))

    if not existing_df.empty and "ex" in existing_df.columns:
        bse_rows = (
            existing_df[existing_df["ex"] == "BSE"]
            .drop_duplicates(subset=["id"], keep="last")
        )
        for _, row in bse_rows.iterrows():
            key = ("BSE", str(row["id"]))
            if row["isin"] not in nse_isins and key not in known_keys and len(tickers_meta) < max_tickers * 2:
                tickers_meta.append(("BSE", str(row["id"]), str(row["sym"]), str(row["isin"]), f"{row['sym']}.BO"))
                known_keys.add(key)

    if not tickers_meta:
        print("[yfinance fallback] No tickers discovered.")
        return pd.DataFrame()

    print(f"[yfinance fallback] Downloading 1y history for {len(tickers_meta)} symbols...")
    frames = []
    batch_size = 80
    meta_by_yf = {m[4]: m for m in tickers_meta}
    yf_syms = [m[4] for m in tickers_meta]

    for i in range(0, len(yf_syms), batch_size):
        batch = yf_syms[i:i + batch_size]
        try:
            raw = yf.download(
                batch, period="1y", interval="1d", auto_adjust=True,
                group_by="ticker", progress=False, threads=True,
            )
            if raw is None or raw.empty:
                continue
            if isinstance(raw.columns, pd.MultiIndex):
                level0 = set(raw.columns.get_level_values(0))
                for yf_sym in batch:
                    if yf_sym not in level0:
                        continue
                    sub = raw[yf_sym].dropna(subset=["Close"])
                    if sub.empty:
                        continue
                    ex, sid, sym, isin, _ = meta_by_yf[yf_sym]
                    frames.append(pd.DataFrame({
                        "date": sub.index.strftime("%Y-%m-%d"),
                        "ex": ex, "id": sid, "sym": sym, "isin": isin,
                        "open": sub["Open"].values, "high": sub["High"].values,
                        "low": sub["Low"].values, "close": sub["Close"].values,
                        "vol": sub["Volume"].fillna(0).values,
                    }))
        except Exception as e:
            print(f"[yfinance] Batch {i} error: {e}")
        time.sleep(0.5)

    return pd.concat(frames, ignore_index=True) if frames else pd.DataFrame()


def build_log_renko(closes: np.ndarray, brick_pct: float = 2.0, max_bricks: int = 200):
    """Close-based traditional 2-brick-reversal Renko built strictly on log scaling."""
    if len(closes) < 5:
        return []
    step = math.log(1.0 + brick_pct / 100.0)
    anchor = math.floor(math.log(closes[0]) / step) * step
    bot = anchor
    top = anchor
    direction = 0
    bricks = []
    prev_l = math.log(closes[0])
    jump_reset = math.log(1.45)

    for c in closes:
        if c <= 0 or not math.isfinite(c):
            continue
        l = math.log(c)
        if abs(l - prev_l) > jump_reset:
            anchor = math.floor(l / step) * step
            bot = anchor
            top = anchor
            direction = 0
            bricks = []
            prev_l = l
            continue
        prev_l = l

        emitted = 0
        if direction == 0:
            while l >= anchor + step and emitted < 25:
                o, cl = math.exp(anchor), math.exp(anchor + step)
                bricks.append((o, cl, cl, o))
                bot, top = anchor, anchor + step
                anchor = top
                direction = 1
                emitted += 1
            if direction == 0:
                while l <= anchor - step and emitted < 25:
                    o, cl = math.exp(anchor), math.exp(anchor - step)
                    bricks.append((o, cl, o, cl))
                    top, bot = anchor, anchor - step
                    anchor = bot
                    direction = -1
                    emitted += 1
        elif direction == 1:
            if l >= top + step:
                while l >= top + step and emitted < 25:
                    bot, top = top, top + step
                    o, cl = math.exp(bot), math.exp(top)
                    bricks.append((o, cl, cl, o))
                    emitted += 1
            elif l <= bot - step:
                top, bot = bot, bot - step
                o, cl = math.exp(top), math.exp(bot)
                bricks.append((o, cl, o, cl))
                direction = -1
                emitted += 1
                while l <= bot - step and emitted < 25:
                    top, bot = bot, bot - step
                    o, cl = math.exp(top), math.exp(bot)
                    bricks.append((o, cl, o, cl))
                    emitted += 1
        else:
            if l <= bot - step:
                while l <= bot - step and emitted < 25:
                    top, bot = bot, bot - step
                    o, cl = math.exp(top), math.exp(bot)
                    bricks.append((o, cl, o, cl))
                    emitted += 1
            elif l >= top + step:
                bot, top = top, top + step
                o, cl = math.exp(bot), math.exp(top)
                bricks.append((o, cl, cl, o))
                direction = 1
                emitted += 1
                while l >= top + step and emitted < 25:
                    bot, top = top, top + step
                    o, cl = math.exp(bot), math.exp(top)
                    bricks.append((o, cl, cl, o))
                    emitted += 1

    return bricks[-max_bricks:]


def rolling_linreg_endpoint(arr: np.ndarray, length: int) -> np.ndarray:
    out = np.full(len(arr), np.nan, dtype=np.float64)
    if len(arr) < length:
        return out
    x = np.arange(length, dtype=np.float64)
    sx = x.sum()
    sx2 = (x * x).sum()
    denom = length * sx2 - sx * sx
    windows = np.lib.stride_tricks.sliding_window_view(arr, length)
    sy = np.sum(windows, axis=1)
    sxy = windows @ x
    slope = (length * sxy - sx * sy) / denom
    intercept = (sy - slope * sx) / length
    out[length - 1:] = intercept + slope * (length - 1)
    return out


def laguerre_moving_average(prices: np.ndarray, gamma: float = 0.75) -> np.ndarray:
    """Return the four-stage Laguerre filter average for each price."""
    values = np.asarray(prices, dtype=np.float64)
    if not 0.0 <= gamma < 1.0:
        raise ValueError("Laguerre gamma must be in the range [0, 1).")
    if values.size == 0:
        return np.array([], dtype=np.float64)

    l0 = l1 = l2 = l3 = float(values[0])
    out = np.empty(values.size, dtype=np.float64)
    out[0] = (l0 + 2.0 * l1 + 2.0 * l2 + l3) / 6.0
    for i, price in enumerate(values[1:], start=1):
        prev_l0, prev_l1, prev_l2 = l0, l1, l2
        l0 = (1.0 - gamma) * price + gamma * l0
        l1 = -gamma * l0 + prev_l0 + gamma * l1
        l2 = -gamma * l1 + prev_l1 + gamma * l2
        l3 = -gamma * l2 + prev_l2 + gamma * l3
        out[i] = (l0 + 2.0 * l1 + 2.0 * l2 + l3) / 6.0
    return out


def compute_indicators(bricks, wt_n1=10, wt_n2=21, wt_sig=4, smi_k=7, smi_d=7,
                       smi_s=7, sqz_len=20, bb_mult=2.0, kc_mult=1.5):
    o = np.array([b[0] for b in bricks], dtype=np.float64)
    c = np.array([b[1] for b in bricks], dtype=np.float64)
    h = np.array([b[2] for b in bricks], dtype=np.float64)
    l = np.array([b[3] for b in bricks], dtype=np.float64)

    s_c = pd.Series(c)
    s_h = pd.Series(h)
    s_l = pd.Series(l)

    ap = (s_h + s_l + s_c) / 3.0
    esa = ap.ewm(span=wt_n1, adjust=False).mean()
    d = (ap - esa).abs().ewm(span=wt_n1, adjust=False).mean()
    ci = ((ap - esa) / (0.015 * d.replace(0.0, np.nan))).fillna(0.0)
    wt1 = ci.ewm(span=wt_n2, adjust=False).mean()
    wt2 = wt1.rolling(wt_sig).mean().fillna(wt1)

    hh = s_h.rolling(smi_k).max()
    ll = s_l.rolling(smi_k).min()
    diff = hh - ll
    rdiff = s_c - 0.5 * (hh + ll)
    avgrel = rdiff.ewm(span=smi_d, adjust=False).mean().ewm(span=smi_d, adjust=False).mean()
    avgdiff = diff.ewm(span=smi_d, adjust=False).mean().ewm(span=smi_d, adjust=False).mean()
    smi = (100.0 * avgrel / (0.5 * avgdiff.replace(0.0, np.nan))).fillna(0.0).clip(-100.0, 100.0)
    smi_sig = smi.ewm(span=smi_s, adjust=False).mean()

    basis = s_c.rolling(sqz_len).mean()
    dev = bb_mult * s_c.rolling(sqz_len).std(ddof=0)
    upper_bb = basis + dev
    lower_bb = basis - dev
    prev_c = s_c.shift(1).fillna(s_c)
    tr = pd.concat([(s_h - s_l), (s_h - prev_c).abs(), (s_l - prev_c).abs()], axis=1).max(axis=1)
    rangema = tr.rolling(sqz_len).mean()
    upper_kc = basis + rangema * kc_mult
    lower_kc = basis - rangema * kc_mult
    sqz_on = (lower_bb > lower_kc) & (upper_bb < upper_kc)

    hh_sqz = s_h.rolling(sqz_len).max()
    ll_sqz = s_l.rolling(sqz_len).min()
    val_in = (s_c - ((0.5 * (hh_sqz + ll_sqz) + basis) * 0.5)).fillna(0.0).to_numpy()
    mom = rolling_linreg_endpoint(val_in, sqz_len)
    mom = np.nan_to_num(mom, nan=0.0)

    return {
        "o": o, "c": c, "wt1": wt1.to_numpy(), "wt2": wt2.to_numpy(),
        "smi": smi.to_numpy(), "smi_sig": smi_sig.to_numpy(),
        "mom": mom, "sqz_on": sqz_on.fillna(False).to_numpy(),
    }


def last_cross_ago(a: np.ndarray, b: np.ndarray, bullish: bool, lookback: int):
    n = len(a)
    for k in range(lookback):
        i = n - 1 - k
        if i <= 0:
            break
        if bullish and a[i - 1] <= b[i - 1] and a[i] > b[i]:
            return k
        if not bullish and a[i - 1] >= b[i - 1] and a[i] < b[i]:
            return k
    return None


def last_zero_turn_ago(arr: np.ndarray, bullish: bool, lookback: int):
    n = len(arr)
    for k in range(lookback):
        i = n - 1 - k
        if i <= 0:
            break
        if bullish and arr[i - 1] <= 0.0 and arr[i] > 0.0:
            return k
        if not bullish and arr[i - 1] >= 0.0 and arr[i] < 0.0:
            return k
    return None


def safe_num(v, digits=2):
    val = float(v)
    return round(val, digits) if math.isfinite(val) else 0.0


def scan_universe(
    history_df: pd.DataFrame,
    brick_pct: float,
    lookback: int,
    source_label: str,
    nse_universe: pd.DataFrame | None = None,
    bse_universe: pd.DataFrame | None = None,
    universe_errors: list[str] | None = None,
) -> dict:
    latest_meta = history_df.sort_values("date").drop_duplicates(subset=["ex", "id"], keep="last")
    if nse_universe is not None and not nse_universe.empty:
        nse_keys = [("NSE", str(sym)) for sym in nse_universe["sym"]]
        nse_isins = set(nse_universe["isin"].dropna().astype(str))
    else:
        nse_rows = latest_meta[latest_meta["ex"] == "NSE"]
        nse_keys = [("NSE", str(sid)) for sid in nse_rows["id"]]
        nse_isins = set(nse_rows["isin"].dropna().astype(str))

    if bse_universe is not None and not bse_universe.empty:
        bse_rows = bse_universe[
            ~bse_universe["isin"].astype(str).isin(nse_isins)
        ]
        bse_only_keys = [("BSE", str(sid)) for sid in bse_rows["id"]]
    else:
        bse_rows = latest_meta[
            (latest_meta["ex"] == "BSE") &
            (~latest_meta["isin"].astype(str).isin(nse_isins))
        ]
        bse_only_keys = [("BSE", str(sid)) for sid in bse_rows["id"]]

    selected_keys = set(nse_keys + bse_only_keys)

    history_df = history_df.copy()
    history_df["id"] = history_df["id"].astype(str)
    history_df["key"] = list(zip(history_df["ex"], history_df["id"]))
    filtered = history_df[history_df["key"].isin(selected_keys)].sort_values(["ex", "id", "date"])
    groups = {
        (str(ex), str(sid)): grp
        for (ex, sid), grp in filtered.groupby(["ex", "id"], sort=False)
    }
    errors = universe_errors or []

    signals = []
    stats = {
        "total_scanned": len(selected_keys),
        "history_count": len(groups),
        "no_history": len(selected_keys - set(groups)),
        "nse_count": len(set(nse_keys)),
        "bse_only_count": len(set(bse_only_keys)),
        "universe_complete": (
            not errors
            and nse_universe is not None and not nse_universe.empty
            and bse_universe is not None and not bse_universe.empty
        ),
        "universe_errors": errors,
        "strong_buy": 0, "buy_setup": 0, "super_strength_buy_setup": 0,
        "strong_sell": 0, "sell_setup": 0,
        "skipped_short": len(selected_keys - set(groups)),
    }
    trade_date = str(history_df["date"].max())

    for (ex, sid), grp in groups.items():
        closes = grp["close"].to_numpy(dtype=np.float64)
        if len(closes) < 40:
            stats["skipped_short"] += 1
            continue

        bricks = build_log_renko(closes, brick_pct=brick_pct, max_bricks=200)
        if len(bricks) < 45:
            stats["skipped_short"] += 1
            continue

        ind = compute_indicators(bricks)
        wt1, wt2 = ind["wt1"], ind["wt2"]
        smi, smis = ind["smi"], ind["smi_sig"]
        mom, sqz_on = ind["mom"], ind["sqz_on"]

        wt_b = last_cross_ago(wt1, wt2, True, lookback)
        smi_b = last_cross_ago(smi, smis, True, lookback)
        sqz_b = last_zero_turn_ago(mom, True, lookback)
        wt_s = last_cross_ago(wt1, wt2, False, lookback)
        smi_s = last_cross_ago(smi, smis, False, lookback)
        sqz_s = last_zero_turn_ago(mom, False, lookback)

        bull_score = sum([
            wt_b is not None and wt1[-1] > wt2[-1],
            smi_b is not None and smi[-1] > smis[-1],
            sqz_b is not None and mom[-1] > 0,
        ])
        bear_score = sum([
            wt_s is not None and wt1[-1] < wt2[-1],
            smi_s is not None and smi[-1] < smis[-1],
            sqz_s is not None and mom[-1] < 0,
        ])
        lma = laguerre_moving_average(closes, gamma=0.75)[-1]

        if bull_score == 3:
            label = "STRONG BUY"
            stats["strong_buy"] += 1
        elif bear_score == 3:
            label = "STRONG SELL"
            stats["strong_sell"] += 1
        elif bull_score == 2 and bull_score > bear_score:
            if float(closes[-1]) > lma:
                label = "SUPER STRENGTH BUY SETUP"
                stats["super_strength_buy_setup"] += 1
            else:
                label = "BUY SETUP"
                stats["buy_setup"] += 1
        elif bear_score == 2 and bear_score > bull_score:
            label = "SELL SETUP"
            stats["sell_setup"] += 1
        else:
            continue

        is_bull = bull_score >= bear_score
        last_close = float(closes[-1])
        prev_close = float(closes[-2]) if len(closes) > 1 else last_close
        chg_pct = ((last_close - prev_close) / prev_close * 100.0) if prev_close > 0 else 0.0
        vol_last = float(grp["vol"].iloc[-1])
        turnover_cr = (last_close * vol_last) / 1e7
        chart = [
            [
                safe_num(ind["o"][j], 2), safe_num(ind["c"][j], 2),
                safe_num(wt1[j], 2), safe_num(wt2[j], 2),
                safe_num(smi[j], 2), safe_num(smis[j], 2), safe_num(mom[j], 4),
            ]
            for j in range(max(0, len(bricks) - 55), len(bricks))
        ]

        signals.append({
            "sym": str(grp["sym"].iloc[-1]), "ex": str(ex), "id": str(sid),
            "isin": str(grp["isin"].iloc[-1]), "close": safe_num(last_close, 2),
            "lma075": safe_num(lma, 2), "above_lma075": bool(last_close > lma),
            "chg_pct": safe_num(chg_pct, 2), "turnover_cr": safe_num(turnover_cr, 2),
            "signal": label, "score": int(bull_score if is_bull else bear_score),
            "wt_hit": wt_b if is_bull else wt_s,
            "smi_hit": smi_b if is_bull else smi_s,
            "sqz_hit": sqz_b if is_bull else sqz_s,
            "wt1": safe_num(wt1[-1], 2), "wt2": safe_num(wt2[-1], 2),
            "smi": safe_num(smi[-1], 2), "smis": safe_num(smis[-1], 2),
            "mom": safe_num(mom[-1], 4), "sqz_on": bool(sqz_on[-1]),
            "brick_dir": 1 if ind["c"][-1] >= ind["o"][-1] else -1,
            "last_date": str(grp["date"].iloc[-1]), "chart": chart,
        })

    stats.update(enrich_signal_metadata(signals, bse_universe))
    rank = {
        "STRONG BUY": 0, "SUPER STRENGTH BUY SETUP": 1, "BUY SETUP": 2,
        "STRONG SELL": 3, "SELL SETUP": 4,
    }
    signals.sort(key=lambda s: (rank[s["signal"]], -s["turnover_cr"]))
    return {
        "generated_at": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "trade_date": trade_date, "source": source_label,
        "params": {
            "brick_pct": brick_pct, "wt": [10, 21, 4], "smi": [7, 7, 7],
            "sqz": [20, 2.0, 1.5], "lookback": lookback, "laguerre_gamma": 0.75,
        },
        "stats": stats, "signals": signals,
    }


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--mode", choices=["daily", "bootstrap"], default="daily")
    parser.add_argument("--brick-pct", type=float, default=float(os.getenv("BRICK_PCT", "2.0")))
    parser.add_argument("--lookback", type=int, default=int(os.getenv("LOOKBACK_BRICKS", "3")))
    parser.add_argument("--backfill-days", type=int, default=int(os.getenv("BACKFILL_DAYS", "300")))
    args = parser.parse_args()

    DATA_DIR.mkdir(parents=True, exist_ok=True)
    DOCS_DIR.mkdir(parents=True, exist_ok=True)
    today_ist = datetime.now(IST).date()
    history = pd.read_parquet(HISTORY_PATH) if HISTORY_PATH.exists() else pd.DataFrame()
    existing_days = history["date"].nunique() if not history.empty else 0
    source_parts = []

    if args.mode == "bootstrap" or existing_days < 60:
        print(f"Bootstrapping history (existing days: {existing_days})...")
        all_dates = [today_ist - timedelta(days=k) for k in range(args.backfill_days, -1, -1)]
        weekdays = [d for d in all_dates if d.weekday() < 5]
        probe_df = fetch_bhavcopy_range(weekdays[-5:], ("NSE", "BSE"), delay=0.8)
        if not probe_df.empty:
            history = pd.concat([history, probe_df], ignore_index=True)
            ex_found = sorted(probe_df["ex"].unique().tolist())
            print(f"Probe succeeded for exchanges: {ex_found}. Running historical backfill...")
            older_df = fetch_bhavcopy_range(weekdays[:-5], tuple(ex_found), delay=0.8)
            if not older_df.empty:
                history = pd.concat([history, older_df], ignore_index=True)
                source_parts.append(f"bhavcopy ({'+'.join(ex_found)})")

        days_now = history["date"].nunique() if not history.empty else 0
        if days_now < 60:
            print(f"Bhavcopy gave only {days_now} days; running yfinance fallback bootstrap...")
            yf_df = bootstrap_with_yfinance(history)
            if not yf_df.empty:
                history = pd.concat([history, yf_df], ignore_index=True)
                source_parts.append("yfinance bootstrap")
    else:
        last_dt = datetime.strptime(str(history["date"].max()), "%Y-%m-%d").date()
        delta = max(1, min(14, (today_ist - last_dt).days + 1))
        recent_dates = [today_ist - timedelta(days=k) for k in range(delta, -1, -1)]
        weekdays = [d for d in recent_dates if d.weekday() < 5]
        new_df = fetch_bhavcopy_range(weekdays, ("NSE", "BSE"), delay=1.0)
        if not new_df.empty:
            history = pd.concat([history, new_df], ignore_index=True)
            ex_found = sorted(new_df["ex"].unique().tolist())
            source_parts.append(f"bhavcopy ({'+'.join(ex_found)})")
        else:
            source_parts.append("cached history (no new bhavcopy)")

    if history.empty:
        raise RuntimeError("No historical OHLCV data available from Bhavcopy or yfinance fallback.")

    history = history.drop_duplicates(subset=["ex", "id", "date"], keep="last")
    unique_dates = sorted(history["date"].unique())
    if len(unique_dates) > 320:
        keep_dates = set(unique_dates[-320:])
        history = history[history["date"].isin(keep_dates)]

    history.to_parquet(HISTORY_PATH, index=False)
    print(f"Saved {len(history)} rows across {history['date'].nunique()} trading days.")

    universes = {}
    universe_errors = []
    for exchange, fetch_universe in (
        ("NSE", fetch_nse_equity_universe),
        ("BSE", fetch_bse_equity_universe),
    ):
        try:
            universe = fetch_universe()
            if universe.empty:
                raise ValueError("the active equity list was empty")
            universes[exchange] = universe
            print(f"[{exchange}] Active equity list: {len(universe)} stocks")
        except Exception as e:
            print(f"[{exchange}] Active equity list unavailable; using bhavcopy history: {e}")
            universe_errors.append(f"{exchange} active equity list unavailable")

    source_parts.append(
        "NSE+BSE active equity lists"
        if not universe_errors else "partial universe (bhavcopy fallback)"
    )
    source_label = " + ".join(source_parts) if source_parts else "bhavcopy"
    payload = scan_universe(
        history,
        args.brick_pct,
        args.lookback,
        source_label,
        nse_universe=universes.get("NSE"),
        bse_universe=universes.get("BSE"),
        universe_errors=universe_errors,
    )
    with open(SIGNALS_PATH, "w", encoding="utf-8") as f:
        json.dump(payload, f, separators=(",", ":"), allow_nan=False)
    print(
        f"Scan done: {payload['stats']} | "
        f"signals written: {len(payload['signals'])} ({SIGNALS_PATH.stat().st_size // 1024} KB)"
    )


if __name__ == "__main__":
    main()
