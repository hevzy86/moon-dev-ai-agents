import pandas as pd
import numpy as np
from typing import Optional

from src.agents.api import MoonDevAPI
from src.userland.data.binance_proxy import (
    fetch_funding_history,
    fetch_oi_history,
    infer_binance_period_from_index,
)
from src.userland.data.okx_proxy import (
    fetch_funding_history_okx,
)


def _find_time_col(df: pd.DataFrame) -> Optional[str]:
    candidates = [
        c for c in df.columns if any(x in str(c).lower() for x in ["time", "timestamp", "event_time", "datetime"])
    ]
    for c in candidates:
        try:
            ts = pd.to_datetime(df[c], errors="coerce", unit=None)
            if ts.notna().any():
                return c
        except Exception:
            try:
                ts = pd.to_datetime(df[c], errors="coerce", unit="ms")
                if ts.notna().any():
                    return c
            except Exception:
                continue
    return None


def _numeric_series(df: pd.DataFrame, names: list[str]) -> Optional[pd.Series]:
    for n in names:
        if n in df.columns:
            s = pd.to_numeric(df[n], errors="coerce")
            if s.notna().any():
                return s
    for c in df.columns:
        s = pd.to_numeric(df[c], errors="coerce")
        if s.notna().any() and s.abs().sum() > 0:
            return s
    return None


def compute_funding_oi_overlay(
    ohlcv: pd.DataFrame,
    symbol: str = "SOL",
    fund_ema: int = 24,
    fund_thr: float = 0.0,
    oi_ma: int = 24,
    oi_slope_thr: float = 0.0,
    funding_csv: Optional[str] = None,
    oi_csv: Optional[str] = None,
    use_binance_proxy: bool = False,
    binance_symbol: Optional[str] = None,
    binance_oi_period: Optional[str] = None,
    no_api_fallback: bool = False,
    use_okx_proxy_funding: bool = False,
    okx_inst_id: Optional[str] = None,
) -> pd.DataFrame:
    api = MoonDevAPI()

    fund_ok = pd.Series(True, index=ohlcv.index)
    fund_ema_series = pd.Series(np.nan, index=ohlcv.index)

    try:
        # Priority 0: Binance proxy
        if use_binance_proxy:
            if binance_symbol is None:
                binance_symbol = f"{symbol.upper()}USDT"
            start_ms = int(pd.to_datetime(ohlcv.index.min()).value // 10**6)
            end_ms = int(pd.to_datetime(ohlcv.index.max()).value // 10**6)
            # Funding (8h points)
            df_bf = fetch_funding_history(binance_symbol, start_ms=start_ms, end_ms=end_ms)
            if df_bf is not None and not df_bf.empty:
                s = df_bf["funding_rate"].astype(float)
                s = s.ewm(span=max(1, int(fund_ema)), adjust=False).mean()
                s = s.reindex(ohlcv.index, method="ffill")
                fund_ema_series = s
                fund_ok = (s <= float(fund_thr))
        # Priority 1: OKX funding
        if fund_ema_series.isna().all() and use_okx_proxy_funding:
            if okx_inst_id is None:
                okx_inst_id = f"{symbol.upper()}-USDT-SWAP"
            start_ms = int(pd.to_datetime(ohlcv.index.min()).value // 10**6)
            end_ms = int(pd.to_datetime(ohlcv.index.max()).value // 10**6)
            df_of = fetch_funding_history_okx(okx_inst_id, start_ms=start_ms, end_ms=end_ms)
            if df_of is not None and not df_of.empty:
                s = df_of["funding_rate"].astype(float)
                s = s.ewm(span=max(1, int(fund_ema)), adjust=False).mean()
                s = s.reindex(ohlcv.index, method="ffill")
                fund_ema_series = s
                fund_ok = (s <= float(fund_thr))
        # Priority 2: user-provided local CSV
        if fund_ema_series.isna().all() and funding_csv:
            try:
                df_f = pd.read_csv(funding_csv)
            except Exception:
                df_f = None
            if df_f is not None and not df_f.empty:
                tcol = _find_time_col(df_f)
                if tcol is not None:
                    ts = pd.to_datetime(df_f[tcol], errors="coerce")
                    df_f = df_f.loc[ts.notna()].copy()
                    df_f["__ts__"] = pd.to_datetime(ts[ts.notna()])
                    scol = None
                    for c in df_f.columns:
                        if str(c).lower() == "symbol":
                            scol = c
                            break
                    if scol is not None:
                        df_f = df_f[df_f[scol].astype(str).str.upper() == symbol.upper()]
                    if not df_f.empty:
                        fcol = None
                        for name in ["funding_rate", "funding", "rate"]:
                            if name in df_f.columns:
                                fcol = name
                                break
                        if fcol is None:
                            ser = _numeric_series(df_f.drop(columns=["__ts__"] + ([scol] if scol else []), errors="ignore"), [])
                            if ser is not None:
                                df_f["__fund__"] = ser
                                fcol = "__fund__"
                        if fcol is not None:
                            g = df_f.sort_values("__ts__")[ ["__ts__", fcol] ]
                            g = g.dropna()
                            g = g.groupby("__ts__").last()
                            s = pd.to_numeric(g[fcol], errors="coerce").rename("funding")
                            s = s.ewm(span=max(1, int(fund_ema)), adjust=False).mean()
                            s = s.reindex(ohlcv.index, method="ffill")
                            fund_ema_series = s
                            fund_ok = (s <= float(fund_thr))
        # Priority 3: API (optional)
        if fund_ema_series.isna().all() and not no_api_fallback:
            df_f = api.get_funding_data()
            if df_f is not None and not df_f.empty:
                tcol = _find_time_col(df_f)
                if tcol is not None:
                    ts = pd.to_datetime(df_f[tcol], errors="coerce")
                    df_f = df_f.loc[ts.notna()].copy()
                    df_f["__ts__"] = pd.to_datetime(ts[ts.notna()])
                    scol = None
                    for c in df_f.columns:
                        if str(c).lower() == "symbol":
                            scol = c
                            break
                    if scol is not None:
                        df_f = df_f[df_f[scol].astype(str).str.upper() == symbol.upper()]
                    if not df_f.empty:
                        fcol = None
                        for name in ["funding_rate", "funding", "rate"]:
                            if name in df_f.columns:
                                fcol = name
                                break
                        if fcol is None:
                            ser = _numeric_series(df_f.drop(columns=["__ts__"] + ([scol] if scol else []), errors="ignore"), [])
                            if ser is not None:
                                df_f["__fund__"] = ser
                                fcol = "__fund__"
                        if fcol is not None:
                            g = df_f.sort_values("__ts__")[ ["__ts__", fcol] ]
                            g = g.dropna()
                            g = g.groupby("__ts__").last()
                            s = pd.to_numeric(g[fcol], errors="coerce").rename("funding")
                            s = s.ewm(span=max(1, int(fund_ema)), adjust=False).mean()
                            s = s.reindex(ohlcv.index, method="ffill")
                            fund_ema_series = s
                            fund_ok = (s <= float(fund_thr))
    except Exception:
        pass

    oi_ok = pd.Series(True, index=ohlcv.index)
    oi_ma_series = pd.Series(np.nan, index=ohlcv.index)
    oi_slope_series = pd.Series(np.nan, index=ohlcv.index)

    try:
        # Priority 0: Binance proxy
        if use_binance_proxy:
            if binance_symbol is None:
                binance_symbol = f"{symbol.upper()}USDT"
            start_ms = int(pd.to_datetime(ohlcv.index.min()).value // 10**6)
            end_ms = int(pd.to_datetime(ohlcv.index.max()).value // 10**6)
            period = binance_oi_period or infer_binance_period_from_index(pd.DatetimeIndex(ohlcv.index))
            df_boi = fetch_oi_history(binance_symbol, period=period, start_ms=start_ms, end_ms=end_ms)
            if df_boi is not None and not df_boi.empty:
                g = df_boi["open_interest"].astype(float)
                ma = g.rolling(window=max(1, int(oi_ma)), min_periods=max(1, int(oi_ma))).mean()
                ma = ma.reindex(ohlcv.index, method="ffill")
                slope = ma.diff()
                oi_ma_series = ma
                oi_slope_series = slope
                oi_ok = (slope <= float(oi_slope_thr))
        # Priority 1: user-provided local CSV
        if oi_ma_series.isna().all() and oi_csv:
            try:
                df_oi = pd.read_csv(oi_csv)
            except Exception:
                df_oi = None
            if df_oi is not None and not df_oi.empty:
                tcol = _find_time_col(df_oi)
                if tcol is not None:
                    ts = pd.to_datetime(df_oi[tcol], errors="coerce")
                    df_oi = df_oi.loc[ts.notna()].copy()
                    df_oi["__ts__"] = pd.to_datetime(ts[ts.notna()])
                    v = None
                    for name in ["open_interest", "oi", "total_oi", "openInterest"]:
                        if name in df_oi.columns:
                            v = pd.to_numeric(df_oi[name], errors="coerce")
                            break
                    if v is None:
                        v = _numeric_series(df_oi.drop(columns=["__ts__"], errors="ignore"), [])
                    if v is not None:
                        g = pd.DataFrame({"__ts__": df_oi["__ts__"], "v": v})
                        g = g.dropna().sort_values("__ts__").groupby("__ts__").last()["v"]
                        ma = g.rolling(window=max(1, int(oi_ma)), min_periods=max(1, int(oi_ma))).mean()
                        ma = ma.reindex(ohlcv.index, method="ffill")
                        slope = ma.diff()
                        oi_ma_series = ma
                        oi_slope_series = slope
                        oi_ok = (slope <= float(oi_slope_thr))
        # Priority 2: API (optional)
        if oi_ma_series.isna().all() and not no_api_fallback:
            df_oi = api.get_oi_data()
            if (df_oi is None) or df_oi.empty:
                df_oi = api.get_oi_total()
            if df_oi is not None and not df_oi.empty:
                tcol = _find_time_col(df_oi)
                if tcol is not None:
                    ts = pd.to_datetime(df_oi[tcol], errors="coerce")
                    df_oi = df_oi.loc[ts.notna()].copy()
                    df_oi["__ts__"] = pd.to_datetime(ts[ts.notna()])
                    v = None
                    for name in ["open_interest", "oi", "total_oi", "openInterest"]:
                        if name in df_oi.columns:
                            v = pd.to_numeric(df_oi[name], errors="coerce")
                            break
                    if v is None:
                        v = _numeric_series(df_oi.drop(columns=["__ts__"], errors="ignore"), [])
                    if v is not None:
                        g = pd.DataFrame({"__ts__": df_oi["__ts__"], "v": v})
                        g = g.dropna().sort_values("__ts__").groupby("__ts__").last()["v"]
                        ma = g.rolling(window=max(1, int(oi_ma)), min_periods=max(1, int(oi_ma))).mean()
                        ma = ma.reindex(ohlcv.index, method="ffill")
                        slope = ma.diff()
                        oi_ma_series = ma
                        oi_slope_series = slope
                        oi_ok = (slope <= float(oi_slope_thr))
    except Exception:
        pass

    flt = (fund_ok & oi_ok).shift(1).reindex(ohlcv.index).fillna(False)
    return pd.DataFrame({
        "filter": flt,
        "funding_ema": fund_ema_series,
        "oi_ma": oi_ma_series,
        "oi_slope": oi_slope_series,
    }, index=ohlcv.index)
