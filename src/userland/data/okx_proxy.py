import time
from typing import Optional, List
import pandas as pd
import requests

OKX_API = "https://www.okx.com"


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


# OKX bars: 1m,3m,5m,15m,30m,1H,2H,4H,6H,12H,1D,2D,3D,1W,1M,3M,6M,1Y
_ALLOWED_OKX_BARS = {
    "1m","3m","5m","15m","30m",
    "1H","2H","4H","6H","12H",
    "1D","2D","3D","1W","1M","3M","6M","1Y",
}


def okx_bar_from_tf(tf: str) -> str:
    tf = (tf or "").strip()
    # Normalize common forms
    tf = tf.replace("h", "H").replace("d", "D").replace("w", "W").replace("m", "m")
    mapping = {
        "1m":"1m","3m":"3m","5m":"5m","15m":"15m","30m":"30m",
        "1H":"1H","2H":"2H","4H":"4H","6H":"6H","12H":"12H",
        "1D":"1D","3D":"3D","1W":"1W","1M":"1M",
    }
    bar = mapping.get(tf, tf)
    if bar not in _ALLOWED_OKX_BARS:
        bar = "2H"
    return bar


def fetch_klines_okx(inst_id: str, bar: str, start_ms: int, end_ms: Optional[int] = None, limit: int = 300, max_loops: int = 200) -> pd.DataFrame:
    """
    Fetch OKX market candles for instId across a time range using backward pagination via 'before'.
    Returns DataFrame indexed by ts with columns: open, high, low, close, volume
    """
    if bar not in _ALLOWED_OKX_BARS:
        bar = "2H"
    url = f"{OKX_API}/api/v5/market/candles"
    out: List[List[str]] = []
    before = end_ms
    loops = 0
    while loops < max_loops:
        params = {
            "instId": inst_id,
            "bar": bar,
            "limit": min(300, int(limit)),
        }
        if before is not None:
            params["before"] = before
        data = _req_json(url, params)
        if not data or data.get("code") != '0':
            break
        arr = data.get("data") or []
        if not arr:
            break
        # OKX returns newest first; keep only items <= before (if provided)
        if before is not None:
            arr = [row for row in arr if int(row[0]) <= int(before)]
        if not arr:
            break
        out.extend(arr)
        oldest_ts = int(arr[-1][0])
        if oldest_ts <= int(start_ms):
            break
        before = oldest_ts - 1
        loops += 1
    if not out:
        return pd.DataFrame()
    # Columns per OKX docs: ts, o, h, l, c, vol, volCcy, volCcyQuote, confirm, ...
    df = pd.DataFrame(out, columns=[
        "ts","open","high","low","close","volume","volCcy","volCcyQuote","confirm"
    ])
    df["ts"] = pd.to_datetime(pd.to_numeric(df["ts"], errors="coerce"), unit="ms")
    for col in ["open","high","low","close","volume"]:
        df[col] = pd.to_numeric(df[col], errors="coerce")
    df = df[["ts","open","high","low","close","volume"]]
    df = df.dropna().drop_duplicates(subset=["ts"]).sort_values("ts")
    df = df[df["ts"] >= pd.to_datetime(start_ms, unit="ms")]
    if end_ms is not None:
        df = df[df["ts"] <= pd.to_datetime(end_ms, unit="ms")]
    return df.set_index("ts")


def fetch_funding_history_okx(inst_id: str, start_ms: int, end_ms: Optional[int] = None, limit: int = 100, max_loops: int = 400) -> pd.DataFrame:
    """
    Fetch OKX perpetual funding rate history for a given instrument (e.g., SOL-USDT-SWAP).
    Paginates backwards using 'before' until start_ms is covered. Returns DataFrame indexed by ts with 'funding_rate'.
    """
    url = f"{OKX_API}/api/v5/public/funding-rate-history"
    out: List[List[str]] = []
    before = end_ms
    loops = 0
    while loops < max_loops:
        params = {
            "instId": inst_id,
            "limit": min(100, int(limit)),
        }
        if before is not None:
            params["before"] = before
        data = _req_json(url, params)
        if not data or data.get("code") != '0':
            break
        arr = data.get("data") or []
        if not arr:
            break
        # Each row: [fundingTime, fundingRate, nextFundingTime, interestRate, instId]
        if before is not None:
            arr = [row for row in arr if int(row[0]) <= int(before)]
        if not arr:
            break
        out.extend(arr)
        oldest_ts = int(arr[-1][0])
        if oldest_ts <= int(start_ms):
            break
        before = oldest_ts - 1
        loops += 1
    if not out:
        return pd.DataFrame()
    df = pd.DataFrame(out, columns=["ts_ms","fundingRate","nextFundingTime","interestRate","instId"])
    df["ts_ms"] = pd.to_numeric(df["ts_ms"], errors="coerce")
    df["ts"] = pd.to_datetime(df["ts_ms"], unit="ms")
    df["funding_rate"] = pd.to_numeric(df["fundingRate"], errors="coerce")
    df = df[["ts","funding_rate"]].dropna().drop_duplicates(subset=["ts"]).sort_values("ts")
    df = df[df["ts"] >= pd.to_datetime(start_ms, unit="ms")]
    if end_ms is not None:
        df = df[df["ts"] <= pd.to_datetime(end_ms, unit="ms")]
    return df.set_index("ts")
