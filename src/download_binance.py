"""Stiahnutie historických sviečok (klines) BTC/USDT z verejného API Binance.

Nepotrebuje API kľúč: endpoint /api/v3/klines je verejný (market data).
Primárne sa používa zrkadlo data-api.binance.vision (určené len na trhové dáta),
pri chybe sa skúsi api.binance.com.

Použitie (z koreňa repozitára):
    python src/download_binance.py --interval 1h --start 2018-01-01 --end 2027-01-01
    python src/download_binance.py --interval 5m --start 2018-01-01 --end 2027-01-01

Výstup: data/raw/BTCUSDT_<interval>.csv, časy v UTC.
Skript sa dá prerušiť a spustiť znova: pokračuje od poslednej uloženej sviečky.
"""
from __future__ import annotations

import argparse
import time
from datetime import datetime, timezone
from pathlib import Path

import pandas as pd
import requests

BASE_URLS = [
    "https://data-api.binance.vision",
    "https://api.binance.com",
]
LIMIT = 1000  # max. počet sviečok na jednu požiadavku
INTERVAL_MS = {
    "1m": 60_000, "5m": 300_000, "15m": 900_000, "30m": 1_800_000,
    "1h": 3_600_000, "4h": 14_400_000, "1d": 86_400_000,
}
COLUMNS = [
    "open_time", "open", "high", "low", "close", "volume", "close_time",
    "quote_volume", "trades", "taker_buy_base", "taker_buy_quote", "ignore",
]


def to_ms(date_str: str) -> int:
    dt = datetime.strptime(date_str, "%Y-%m-%d").replace(tzinfo=timezone.utc)
    return int(dt.timestamp() * 1000)


def fetch_batch(session: requests.Session, symbol: str, interval: str,
                start_ms: int, end_ms: int, retries: int = 5) -> list[list]:
    params = {"symbol": symbol, "interval": interval, "startTime": start_ms,
              "endTime": end_ms - 1, "limit": LIMIT}
    last_err: Exception | None = None
    for attempt in range(retries):
        for base in BASE_URLS:
            try:
                r = session.get(f"{base}/api/v3/klines", params=params, timeout=30)
                if r.status_code in (418, 429):  # rate limit: počkať podľa Retry-After
                    time.sleep(int(r.headers.get("Retry-After", 60)))
                    continue
                r.raise_for_status()
                return r.json()
            except requests.RequestException as e:
                last_err = e
        time.sleep(2 ** attempt)
    raise RuntimeError(f"Nepodarilo sa stiahnuť dáta od {start_ms}: {last_err}")


def download(symbol: str, interval: str, start: str, end: str, out: Path,
             session: requests.Session | None = None) -> pd.DataFrame:
    session = session or requests.Session()
    step = INTERVAL_MS[interval]
    start_ms, end_ms = to_ms(start), to_ms(end)

    frames: list[pd.DataFrame] = []
    if out.exists():  # pokračovanie po prerušení
        old = pd.read_csv(out)
        if len(old):
            frames.append(old)
            start_ms = max(start_ms, int(old["open_time"].max()) + step)
            print(f"Pokračujem od {pd.to_datetime(start_ms, unit='ms', utc=True)}")

    cursor, n_req = start_ms, 0
    while cursor < end_ms:
        rows = fetch_batch(session, symbol, interval, cursor, end_ms)
        n_req += 1
        if not rows:
            # žiadne dáta v tomto okne (napr. pred spustením páru) -> posun ďalej
            cursor += step * LIMIT
            continue
        df = pd.DataFrame(rows, columns=COLUMNS)
        frames.append(df)
        cursor = int(rows[-1][0]) + step
        if n_req % 50 == 0:
            print(f"{n_req} požiadaviek, posledná sviečka "
                  f"{pd.to_datetime(rows[-1][0], unit='ms', utc=True)}")
            save(frames, out)  # priebežné uloženie
        time.sleep(0.1)  # šetrne k limitom API

    return save(frames, out)


def save(frames: list[pd.DataFrame], out: Path) -> pd.DataFrame:
    df = pd.concat(frames, ignore_index=True).drop(columns="ignore", errors="ignore")
    num = ["open", "high", "low", "close", "volume", "quote_volume",
           "taker_buy_base", "taker_buy_quote"]
    df[num] = df[num].astype(float)
    df[["open_time", "close_time", "trades"]] = df[["open_time", "close_time", "trades"]].astype("int64")
    df = df.drop_duplicates("open_time").sort_values("open_time")
    df["datetime_utc"] = pd.to_datetime(df["open_time"], unit="ms", utc=True)
    out.parent.mkdir(parents=True, exist_ok=True)
    df.to_csv(out, index=False)
    return df


def report_gaps(df: pd.DataFrame, interval: str) -> None:
    diffs = df["open_time"].diff().dropna()
    gaps = diffs[diffs > INTERVAL_MS[interval]]
    print(f"Sviečok: {len(df)}, od {df['datetime_utc'].iloc[0]} do {df['datetime_utc'].iloc[-1]}")
    missing = int(((gaps / INTERVAL_MS[interval]) - 1).sum())
    print(f"Medzery: {len(gaps)} (chýba spolu {missing} sviečok)")
    for idx in gaps.sort_values(ascending=False).index[:5]:
        print(f"  pred {df.loc[idx, 'datetime_utc']}: {int(gaps[idx] / INTERVAL_MS[interval]) - 1} sviečok")


def main() -> None:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--symbol", default="BTCUSDT")
    p.add_argument("--interval", default="1h", choices=INTERVAL_MS)
    p.add_argument("--start", default="2018-01-01", help="YYYY-MM-DD (UTC, vrátane)")
    p.add_argument("--end", default="2027-01-01", help="YYYY-MM-DD (UTC, bez)")
    p.add_argument("--out", default=None, help="cesta k CSV (predvolene data/raw/)")
    a = p.parse_args()
    out = Path(a.out or f"data/raw/{a.symbol}_{a.interval}.csv")
    df = download(a.symbol, a.interval, a.start, a.end, out)
    report_gaps(df, a.interval)
    print(f"Uložené: {out}")


if __name__ == "__main__":
    main()
