import time
from typing import Optional, List
import pandas as pd
import requests

CB_API = "https://api.exchange.coinbase.com"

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


def fetch_klines_coinbase(product_id: str, granularity_sec: int, start_ms: int, end_ms: Optional[int] = None, max_loops: int = 500) -> pd.DataFrame:
    if granularity_sec not in (60, 300, 900, 3600, 21600, 86400):
        granularity_sec = 3600
    url = f"{CB_API}/products/{product_id}/candles"
    out: List[List[float]] = []
    if end_ms is None:
        end_ms = int(time.time() * 1000)
    window_ms = granularity_sec * 1000 * 300
    cur_start = start_ms
    loops = 0
    while cur_start < end_ms and loops < max_loops:
        cur_end = min(cur_start + window_ms - 1000, end_ms)
        params = {
            "granularity": granularity_sec,
            "start": time.strftime('%Y-%m-%dT%H:%M:%SZ', time.gmtime(cur_start / 1000)),
            "end": time.strftime('%Y-%m-%dT%H:%M:%SZ', time.gmtime(cur_end / 1000)),
        }
        data = _req_json(url, params)
        if not data:
            break
        out.extend(data)
        cur_start = cur_end + granularity_sec * 1000
        loops += 1
    if not out:
        return pd.DataFrame()
    df = pd.DataFrame(out, columns=["time","low","high","open","close","volume"])  # reverse chronological order per docs
    df["time"] = pd.to_datetime(pd.to_numeric(df["time"]), unit="s")
    df = df.rename(columns={"time":"ts"})
    for col in ["open","high","low","close","volume"]:
        df[col] = pd.to_numeric(df[col], errors="coerce")
    df = df[["ts","open","high","low","close","volume"]]
    df = df.dropna().drop_duplicates(subset=["ts"]).sort_values("ts")
    df = df[(df["ts"] >= pd.to_datetime(start_ms, unit="ms")) & (df["ts"] <= pd.to_datetime(end_ms, unit="ms"))]
    return df.set_index("ts")
