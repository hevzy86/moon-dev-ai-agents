import time
from typing import List, Optional
import pandas as pd
import requests

BINANCE_FAPI = "https://fapi.binance.com"
BINANCE_SAPI = "https://api.binance.com"


def _req_json(url: str, params: dict, retries: int = 3, timeout: int = 20):
    for i in range(retries):
        try:
            r = requests.get(url, params=params, timeout=timeout)
            if r.status_code == 200:
                return r.json()
        except Exception:
            pass
        time.sleep(1 + i)
    return None


def fetch_funding_history(symbol: str, start_ms: int, end_ms: Optional[int] = None, max_loops: int = 10, limit: int = 1000) -> pd.DataFrame:
    """
    Fetch Binance futures funding rate history (8h intervals) backwards until start_ms is covered
    """
    url = f"{BINANCE_FAPI}/fapi/v1/fundingRate"
    out: List[dict] = []
    end = end_ms
    loops = 0
    while loops < max_loops:
        params = {"symbol": symbol, "limit": limit}
        if end is not None:
            params["endTime"] = end
        data = _req_json(url, params)
        if not data:
            break
        # API returns ascending by fundingTime
        # keep only points <= end (if specified)
        if end is not None:
            data = [d for d in data if int(d.get("fundingTime", 0)) <= end]
        if not data:
            break
        out.extend(data)
        # next page end is just before first element
        first_ts = int(data[0]["fundingTime"]) if data else None
        if first_ts is None:
            break
        if first_ts <= start_ms:
            break
        end = first_ts - 1
        loops += 1
    if not out:
        return pd.DataFrame()
    df = pd.DataFrame(out)
    df["fundingTime"] = pd.to_datetime(df["fundingTime"], unit="ms")
    df = df.sort_values("fundingTime")
    df = df[df["fundingTime"] >= pd.to_datetime(start_ms, unit="ms")]
    # fundingRate as float
    df["funding_rate"] = pd.to_numeric(df["fundingRate"], errors="coerce")
    return df[["fundingTime", "funding_rate"]].rename(columns={"fundingTime": "ts"}).set_index("ts")


_ALLOWED_OI_PERIODS = {"5m", "15m", "30m", "1h", "2h", "4h", "6h", "12h"}


def fetch_oi_history(symbol: str, period: str = "4h", start_ms: int = 0, end_ms: Optional[int] = None, max_loops: int = 20, limit: int = 500) -> pd.DataFrame:
    """
    Fetch Binance futures open interest history. Period must be one of allowed periods.
    Paginates backwards using endTime until start_ms is covered.
    """
    if period not in _ALLOWED_OI_PERIODS:
        period = "4h"
    url = f"{BINANCE_FAPI}/futures/data/openInterestHist"
    out: List[dict] = []
    end = end_ms
    loops = 0
    while loops < max_loops:
        params = {
            "symbol": symbol,
            "period": period,
            "limit": limit,
        }
        if end is not None:
            params["endTime"] = end
        data = _req_json(url, params)
        if not data:
            break
        # API returns ascending by timestamp
        if end is not None:
            data = [d for d in data if int(d.get("timestamp", 0)) <= end]
        if not data:
            break
        out.extend(data)
        first_ts = int(data[0]["timestamp"]) if data else None
        if first_ts is None:
            break
        if first_ts <= start_ms:
            break
        end = first_ts - 1
        loops += 1
    if not out:
        return pd.DataFrame()
    df = pd.DataFrame(out)
    df["timestamp"] = pd.to_datetime(df["timestamp"], unit="ms")
    df = df.sort_values("timestamp")
    df = df[df["timestamp"] >= pd.to_datetime(start_ms, unit="ms")]
    df["open_interest"] = pd.to_numeric(df["sumOpenInterest"], errors="coerce")
    return df[["timestamp", "open_interest"]].rename(columns={"timestamp": "ts"}).set_index("ts")


def infer_binance_period_from_index(idx: pd.DatetimeIndex) -> str:
    if len(idx) < 3:
        return "4h"
    delta = (idx[1] - idx[0]).total_seconds()
    # simple mapping
    if delta <= 60 * 60:  # <=1h
        return "1h"
    if delta <= 2 * 60 * 60:
        return "2h"
    if delta <= 4 * 60 * 60:
        return "4h"
    if delta <= 6 * 60 * 60:
        return "6h"
    if delta <= 12 * 60 * 60:
        return "12h"
    return "4h"


# ---- OHLCV (Klines) helpers ----

_ALLOWED_INTERVALS = {
    "1m", "3m", "5m", "15m", "30m",
    "1h", "2h", "4h", "6h", "8h", "12h",
    "1d", "3d", "1w", "1M",
}


def binance_interval_from_tf(tf: str) -> str:
    tf = (tf or "").strip()
    # normalize to lowercase hours/days
    tf = tf.replace("H", "h").replace("D", "d").replace("W", "w").replace("M", "M")
    # common aliases
    mapping = {
        "1m": "1m", "3m": "3m", "5m": "5m", "15m": "15m", "30m": "30m",
        "1h": "1h", "2h": "2h", "4h": "4h", "6h": "6h", "8h": "8h", "12h": "12h",
        "1d": "1d", "3d": "3d", "1w": "1w", "1M": "1M",
    }
    iv = mapping.get(tf, tf)
    if iv not in _ALLOWED_INTERVALS:
        # fallback to 4h
        iv = "4h"
    return iv


def _fetch_klines_base(url: str, symbol: str, interval: str, start_ms: int, end_ms: Optional[int], limit: int, max_loops: int) -> pd.DataFrame:
    out = []
    start = start_ms
    loops = 0
    while loops < max_loops:
        params = {
            "symbol": symbol,
            "interval": interval,
            "limit": min(1500, int(limit)),
            "startTime": start,
        }
        if end_ms is not None:
            params["endTime"] = end_ms
        data = _req_json(url, params)
        if not data:
            break
        chunk = []
        for k in data:
            ot = int(k[0])
            if end_ms is not None and ot > end_ms:
                continue
            chunk.append(k)
        if not chunk:
            break
        out.extend(chunk)
        next_start = int(chunk[-1][6]) + 1
        if end_ms is not None and next_start > end_ms:
            break
        if next_start <= start:
            break
        start = next_start
        loops += 1
    if not out:
        return pd.DataFrame()
    df = pd.DataFrame(out, columns=[
        "openTime","open","high","low","close","volume","closeTime",
        "quoteAssetVolume","numberOfTrades","takerBuyBase","takerBuyQuote","ignore"
    ])
    df["openTime"] = pd.to_datetime(df["openTime"], unit="ms")
    for col in ["open","high","low","close","volume"]:
        df[col] = pd.to_numeric(df[col], errors="coerce")
    df = df[["openTime","open","high","low","close","volume"]].rename(columns={"openTime": "ts"})
    df = df.set_index("ts").sort_index()
    if end_ms is not None:
        df = df[df.index <= pd.to_datetime(end_ms, unit="ms")]
    if start_ms is not None:
        df = df[df.index >= pd.to_datetime(start_ms, unit="ms")]
    return df


def fetch_klines(symbol: str, interval: str, start_ms: int, end_ms: Optional[int] = None, limit: int = 1000, max_loops: int = 100) -> pd.DataFrame:
    """
    Fetch Binance klines. Try Futures first; if empty, fallback to Spot klines.
    Returns DataFrame indexed by ts with columns: open, high, low, close, volume.
    """
    if interval not in _ALLOWED_INTERVALS:
        interval = "4h"
    # Try USD-M Futures klines
    fut_url = f"{BINANCE_FAPI}/fapi/v1/klines"
    df = _fetch_klines_base(fut_url, symbol, interval, start_ms, end_ms, limit, max_loops)
    if df is not None and not df.empty:
        return df
    # Fallback to Spot klines
    spot_url = f"{BINANCE_SAPI}/api/v3/klines"
    return _fetch_klines_base(spot_url, symbol, interval, start_ms, end_ms, limit, max_loops)
