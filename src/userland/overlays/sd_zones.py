import pandas as pd
import numpy as np


def _atr(high: pd.Series, low: pd.Series, close: pd.Series, n: int) -> pd.Series:
    prev_close = close.shift(1)
    tr = pd.concat([(high - low), (high - prev_close).abs(), (low - prev_close).abs()], axis=1).max(axis=1)
    return tr.rolling(n, min_periods=n).mean()


def compute_sd_overlay(
    ohlcv: pd.DataFrame,
    atr_period: int = 14,
    pivot_k: int = 3,
    zone_width_atr: float = 0.5,
    touch_thr_atr: float = 1.0,
) -> pd.DataFrame:
    """
    Supply/Demand overlay (fractal-based, no look-ahead at entry).

    - Pivots are detected with a centered window (2*k+1) and ACTIVATED only after k bars (shift+ k),
      so the entry-side filter references only known information.
    - Distances are computed to last confirmed supply (pivot high) and demand (pivot low) anchors in ATR units.
    - Filter for longs: avoid entering near supply.

    Returns DataFrame columns:
      - supply_anchor, demand_anchor
      - dist_to_supply_atr, dist_to_demand_atr
      - near_supply, near_demand
      - filter (bool), shifted by 1 bar to avoid look-ahead in caller
    """
    x = ohlcv.copy()
    h = x['high'].astype(float)
    l = x['low'].astype(float)
    c = x['close'].astype(float)

    atr = _atr(h, l, c, int(atr_period))

    # Centered pivots; activation delayed by k bars to avoid look-ahead
    win = int(2 * pivot_k + 1)
    if win < 3:
        win = 3
    roll_hi = h.rolling(window=win, center=True, min_periods=win).max()
    roll_lo = l.rolling(window=win, center=True, min_periods=win).min()

    pivot_hi = (h == roll_hi)
    pivot_lo = (l == roll_lo)

    # Activate after k bars (information becomes known)
    conf_hi = pivot_hi.shift(pivot_k).fillna(False)
    conf_lo = pivot_lo.shift(pivot_k).fillna(False)

    supply_anchor = h.where(conf_hi)
    demand_anchor = l.where(conf_lo)

    supply_anchor = supply_anchor.ffill()
    demand_anchor = demand_anchor.ffill()

    # Distances in ATR units with direction awareness
    # Only consider supply if anchor >= price; demand if anchor <= price
    atr_safe = atr.replace(0, np.nan)
    sup_delta = supply_anchor - c
    dem_delta = c - demand_anchor
    dist_to_supply_atr = (sup_delta / atr_safe).where(sup_delta >= 0, np.inf)
    dist_to_demand_atr = (dem_delta / atr_safe).where(dem_delta >= 0, np.inf)

    # Proximity including zone width cushion
    thr = float(touch_thr_atr) + float(zone_width_atr)
    near_supply = dist_to_supply_atr <= thr
    near_demand = dist_to_demand_atr <= thr

    # Long filter: avoid supply overhead; do not require being near demand to keep sample size
    filt = (~near_supply)
    filt = filt.shift(1).fillna(False)  # shift for safety (no look-ahead at decision bar)

    out = pd.DataFrame(index=x.index)
    out['supply_anchor'] = supply_anchor
    out['demand_anchor'] = demand_anchor
    out['dist_to_supply_atr'] = dist_to_supply_atr
    out['dist_to_demand_atr'] = dist_to_demand_atr
    out['near_supply'] = near_supply
    out['near_demand'] = near_demand
    out['filter'] = filt
    return out
