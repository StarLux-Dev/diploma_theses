"""
Stiahnutie historických sviečok (klines) BTC/USDT z Binance.

Zdroj 1 (hlavný): data.binance.vision – verejné mesačné ZIP súbory, bez API kľúča.
Zdroj 2 (doplnok): REST API api.binance.com/api/v3/klines – na dotiahnutie
                   aktuálneho mesiaca, ktorý ešte nie je v mesačných súboroch.

Žiadny API kľúč nie je potrebný (verejné trhové dáta).

Použitie:
    python src/download_binance.py --interval 1h --start 2018-01
    python src/download_binance.py --interval 5m --start 2018-01
    python src/download_binance.py --interval 1h --start 2018-01 --symbol BTCUSDT --no-api

Výstup: data/raw/BTCUSDT_1h.parquet (+ .csv ak --csv). Časy sú v UTC.
"""
from __future__ import annotations

import argparse
import io
import sys
import time
import zipfile
from datetime import datetime, timezone
from pathlib import Path

import pandas as pd
import requests

VISION_URL = "https://data.binance.vision/data/spot/monthly/klines/{sym}/{iv}/{sym}-{iv}-{ym}.zip"
API_URL = "https://api.binance.com/api/v3/klines"

COLUMNS = [
    "open_time", "open", "high", "low", "close", "volume",
    "close_time", "quote_volume", "n_trades",
    "taker_buy_base", "taker_buy_quote", "ignore",
]
INTERVAL_MS = {"1m": 60_000, "5m": 300_000, "15m": 900_000, "30m": 1_800_000,
               "1h": 3_600_000, "4h": 14_400_000, "1d": 86_400_000}

ROOT = Path(__file__).resolve().parents[1]
OUT_DIR = ROOT / "data" / "raw"
CACHE_DIR = OUT_DIR / "_zip_cache"


def months(start: str, end: str) -> list[str]:
    """Zoznam mesiacov 'YYYY-MM' od start po end (vrátane)."""
    return [p.strftime("%Y-%m") for p in pd.period_range(start, end, freq="M")]


def to_ms(series: pd.Series) -> pd.Series:
    """Binance od 2025 dáva v spot súboroch časy v mikrosekundách -> zjednotiť na ms."""
    s = series.astype("int64")
    return s.where(s < 10**14, s // 1000)


def fetch_month_zip(sym: str, iv: str, ym: str, session: requests.Session) -> pd.DataFrame | None:
    CACHE_DIR.mkdir(parents=True, exist_ok=True)
    path = CACHE_DIR / f"{sym}-{iv}-{ym}.zip"
    if not path.exists():
        r = session.get(VISION_URL.format(sym=sym, iv=iv, ym=ym), timeout=60)
        if r.status_code == 404:
            return None  # mesiac ešte nie je publikovaný
        r.raise_for_status()
        path.write_bytes(r.content)
    with zipfile.ZipFile(path) as z:
        with z.open(z.namelist()[0]) as f:
            raw = f.read()
    df = pd.read_csv(io.BytesIO(raw), header=None)
    if not str(df.iloc[0, 0]).isdigit():  # niektoré súbory majú hlavičku
        df = df.iloc[1:]
    df.columns = COLUMNS
    return df


def fetch_api(sym: str, iv: str, start_ms: int, session: requests.Session) -> pd.DataFrame:
    """Stránkovanie REST API po 1000 sviečkach od start_ms po súčasnosť."""
    rows, cur = [], start_ms
    now_ms = int(time.time() * 1000)
    while cur < now_ms:
        r = session.get(API_URL, params={"symbol": sym, "interval": iv,
                                         "startTime": cur, "limit": 1000}, timeout=30)
        if r.status_code in (418, 429):  # rate limit
            time.sleep(int(r.headers.get("Retry-After", 30)))
            continue
        r.raise_for_status()
        batch = r.json()
        if not batch:
            break
        rows.extend(batch)
        cur = batch[-1][0] + INTERVAL_MS[iv]
        time.sleep(0.2)
    return pd.DataFrame(rows, columns=COLUMNS)


def clean(df: pd.DataFrame, now_ms: int) -> pd.DataFrame:
    df = df.drop(columns="ignore").copy()
    df["open_time"] = to_ms(df["open_time"])
    df["close_time"] = to_ms(df["close_time"])
    df = df[df["close_time"] < now_ms]  # vyhodiť ešte neuzavretú sviečku
    num = ["open", "high", "low", "close", "volume", "quote_volume",
           "taker_buy_base", "taker_buy_quote"]
    df[num] = df[num].astype(float)
    df["n_trades"] = df["n_trades"].astype("int64")
    df = df.drop_duplicates("open_time").sort_values("open_time")
    df.insert(0, "timestamp", pd.to_datetime(df["open_time"], unit="ms", utc=True))
    return df.drop(columns=["open_time", "close_time"]).reset_index(drop=True)


def report_gaps(df: pd.DataFrame, iv: str) -> None:
    step = pd.Timedelta(milliseconds=INTERVAL_MS[iv])
    d = df["timestamp"].diff()
    gaps = df.loc[d > step, "timestamp"]
    full = pd.date_range(df["timestamp"].iloc[0], df["timestamp"].iloc[-1], freq=step)
    print(f"  sviečok: {len(df):,} | očakávaných: {len(full):,} | chýba: {len(full) - len(df):,}")
    if len(gaps):
        print(f"  medzier: {len(gaps)} (najväčšie):")
        top = d[d > step].sort_values(ascending=False).head(5)
        for idx, g in top.items():
            print(f"    {df.loc[idx - 1, 'timestamp']} -> {df.loc[idx, 'timestamp']}  ({g})")


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--symbol", default="BTCUSDT")
    ap.add_argument("--interval", default="1h", choices=INTERVAL_MS.keys())
    ap.add_argument("--start", default="2018-01", help="prvý mesiac YYYY-MM")
    ap.add_argument("--end", default=None, help="posledný mesiac YYYY-MM (default: aktuálny)")
    ap.add_argument("--no-api", action="store_true", help="nedoťahovať aktuálny mesiac cez REST API")
    ap.add_argument("--csv", action="store_true", help="uložiť aj CSV")
    a = ap.parse_args()

    now = datetime.now(timezone.utc)
    end = a.end or now.strftime("%Y-%m")
    s = requests.Session()
    s.headers["User-Agent"] = "thesis-data-download/1.0"

    parts = []
    for ym in months(a.start, end):
        df = fetch_month_zip(a.symbol, a.interval, ym, s)
        print(f"{ym}: {'—' if df is None else len(df)}")
        if df is not None:
            parts.append(df)
    data = pd.concat(parts, ignore_index=True) if parts else pd.DataFrame(columns=COLUMNS)

    if not a.no_api and a.end is None:
        last = int(to_ms(data["open_time"]).max()) + INTERVAL_MS[a.interval] if len(data) \
            else int(pd.Timestamp(a.start + "-01", tz="UTC").value // 10**6)
        print(f"API doťahujem od {pd.to_datetime(last, unit='ms', utc=True)} ...")
        try:
            data = pd.concat([data, fetch_api(a.symbol, a.interval, last, s)], ignore_index=True)
        except requests.RequestException as e:
            print(f"  REST API nedostupné ({e}); pokračujem len s mesačnými súbormi.")

    data = clean(data, int(now.timestamp() * 1000))
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    out = OUT_DIR / f"{a.symbol}_{a.interval}.parquet"
    data.to_parquet(out, index=False)
    if a.csv:
        data.to_csv(out.with_suffix(".csv"), index=False)
    print(f"\nUložené: {out}")
    print(f"  od {data['timestamp'].iloc[0]} do {data['timestamp'].iloc[-1]} (UTC)")
    report_gaps(data, a.interval)
    return 0


if __name__ == "__main__":
    sys.exit(main())
