import pandas as pd
import numpy as np


def _true_range(high: pd.Series, low: pd.Series, close: pd.Series) -> pd.Series:
    prev_close = close.shift(1)
    tr = pd.concat([(high - low), (high - prev_close).abs(), (low - prev_close).abs()], axis=1).max(axis=1)
    return tr


def _smoothed(series: pd.Series, n: int) -> pd.Series:
    # Wilder's smoothing approximation using EMA(alpha=1/n)
    return series.ewm(alpha=1.0 / float(n), adjust=False, min_periods=n).mean()


def _di_plus_minus(high: pd.Series, low: pd.Series, n: int):
    up_move = high.diff()
    down_move = -low.diff()

    plus_dm = ((up_move > down_move) & (up_move > 0)).astype(float) * up_move.clip(lower=0)
    minus_dm = ((down_move > up_move) & (down_move > 0)).astype(float) * down_move.clip(lower=0)

    tr = _true_range(high, low, high)  # close not used for TR comp in DI; we pass high as placeholder for shape
    atr = _smoothed(tr, n)

    plus_di = 100.0 * _smoothed(plus_dm, n) / atr
    minus_di = 100.0 * _smoothed(minus_dm, n) / atr
    return plus_di, minus_di


def compute_trend_filter(ohlcv: pd.DataFrame, ma_len: int = 200, adx_len: int = 14, adx_thr: float = 20.0) -> pd.DataFrame:
    """
    Compute simple trend filter overlay using MA and ADX.

    Returns DataFrame with columns:
      - ma: moving average of close
      - plus_di, minus_di, dx, adx
      - in_trend: bool, True if close > ma and adx >= adx_thr
      - filter: same as in_trend shifted by 1 bar (to avoid look-ahead)
    """
    x = ohlcv.copy()
    c = x['close'].astype(float)
    h = x['high'].astype(float)
    l = x['low'].astype(float)

    ma = c.rolling(int(ma_len), min_periods=int(ma_len)).mean()

    # DI and ADX
    tr = _true_range(h, l, c)
    atr = _smoothed(tr, int(adx_len))

    up_move = h.diff()
    down_move = -l.diff()
    plus_dm = ((up_move > down_move) & (up_move > 0)).astype(float) * up_move.clip(lower=0)
    minus_dm = ((down_move > up_move) & (down_move > 0)).astype(float) * down_move.clip(lower=0)

    plus_di = 100.0 * _smoothed(plus_dm, int(adx_len)) / atr
    minus_di = 100.0 * _smoothed(minus_dm, int(adx_len)) / atr

    dx = (100.0 * (plus_di - minus_di).abs() / (plus_di + minus_di)).replace([np.inf, -np.inf], np.nan)
    adx = _smoothed(dx, int(adx_len))

    in_trend = (c > ma) & (adx >= float(adx_thr))
    entry_filter = in_trend.shift(1).fillna(False)

    out = pd.DataFrame(index=x.index)
    out['ma'] = ma
    out['plus_di'] = plus_di
    out['minus_di'] = minus_di
    out['dx'] = dx
    out['adx'] = adx
    out['in_trend'] = in_trend
    out['filter'] = entry_filter
    return out
