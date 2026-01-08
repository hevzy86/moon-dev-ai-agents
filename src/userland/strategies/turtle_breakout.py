import pandas as pd
import numpy as np

class TurtleBreakout:
    def __init__(self, channel_len=55, exit_len=10, atr_period=14, stop_n=2.0, fee=0.0005, slippage=0.0, long_only=True):
        self.channel_len = int(channel_len)
        self.exit_len = int(exit_len)
        self.atr_period = int(atr_period)
        self.stop_n = float(stop_n)
        self.fee = float(fee)
        self.slippage = float(slippage)
        self.long_only = bool(long_only)

    @staticmethod
    def _atr(h, l, c, n):
        prev_close = c.shift(1)
        tr = pd.concat([(h - l), (h - prev_close).abs(), (l - prev_close).abs()], axis=1).max(axis=1)
        return tr.rolling(n, min_periods=n).mean()

    @staticmethod
    def _donchian_high(h, n):
        return h.rolling(n, min_periods=n).max()

    @staticmethod
    def _donchian_low(l, n):
        return l.rolling(n, min_periods=n).min()

    def run(self, df: pd.DataFrame, entry_filter: pd.Series = None) -> pd.DataFrame:
        x = df.copy()
        cols = {c.lower(): c for c in x.columns}
        o = x[cols.get("open", "open")] if "open" in cols else x["open"]
        h = x[cols.get("high", "high")] if "high" in cols else x["high"]
        l = x[cols.get("low", "low")] if "low" in cols else x["low"]
        c = x[cols.get("close", "close")] if "close" in cols else x["close"]
        v = x[cols.get("volume", "volume")] if "volume" in cols else x["volume"]

        atr = self._atr(h, l, c, self.atr_period)
        dc_hi = self._donchian_high(h, self.channel_len)
        dc_lo = self._donchian_low(l, self.channel_len)
        ex_lo = self._donchian_low(l, self.exit_len)
        ex_hi = self._donchian_high(h, self.exit_len)

        # Use prior-bar Donchian levels for signal generation to avoid look-ahead
        dc_hi_prev = dc_hi.shift(1)
        dc_lo_prev = dc_lo.shift(1)
        long_entry = (c.shift(1) <= dc_hi_prev) & (c > dc_hi_prev)
        short_entry = (c.shift(1) >= dc_lo_prev) & (c < dc_lo_prev)

        if self.long_only:
            short_entry = pd.Series(False, index=c.index)

        # Apply optional external entry filter (already time-shifted by caller to avoid look-ahead)
        if entry_filter is not None:
            ef = pd.Series(entry_filter).reindex(c.index).fillna(False)
            long_entry_allowed = long_entry & ef
        else:
            long_entry_allowed = long_entry

        # Exits also reference prior-bar Donchian levels
        long_exit = (c < ex_lo.shift(1))
        short_exit = (c > ex_hi.shift(1))

        pos = pd.Series(0, index=c.index, dtype=int)
        entry_price = pd.Series(np.nan, index=c.index, dtype=float)
        stop_price = pd.Series(np.nan, index=c.index, dtype=float)
        stop_hit_flag = pd.Series(0, index=c.index, dtype=int)

        pos_prev = 0
        cur_entry = np.nan
        cur_stop = np.nan

        for i in range(len(c)):
            price = float(c.iat[i])
            a = float(atr.iat[i]) if not pd.isna(atr.iat[i]) else np.nan

            if pos_prev == 0:
                # Flat -> evaluate entries
                if long_entry_allowed.iat[i] and not np.isnan(a):
                    pos_prev = 1
                    cur_entry = price
                    cur_stop = price - self.stop_n * a
                elif (not self.long_only) and short_entry.iat[i] and not np.isnan(a):
                    pos_prev = -1
                    cur_entry = price
                    cur_stop = price + self.stop_n * a
            elif pos_prev == 1:
                # Long -> check ATR stop or Donchian exit
                hit_stop = (not np.isnan(cur_stop)) and (price <= cur_stop)
                if hit_stop or long_exit.iat[i]:
                    if hit_stop:
                        stop_hit_flag.iat[i] = 1
                    pos_prev = 0
                    cur_entry = np.nan
                    cur_stop = np.nan
                else:
                    # keep long; optional trailing could be added later
                    pass
            else:
                # Short -> check ATR stop or Donchian exit
                hit_stop = (not np.isnan(cur_stop)) and (price >= cur_stop)
                if hit_stop or short_exit.iat[i]:
                    if hit_stop:
                        stop_hit_flag.iat[i] = 1
                    pos_prev = 0
                    cur_entry = np.nan
                    cur_stop = np.nan
                else:
                    pass

            pos.iat[i] = pos_prev
            entry_price.iat[i] = cur_entry
            stop_price.iat[i] = cur_stop

        ret = c.pct_change().fillna(0)
        trade = pos.diff().abs().fillna(0)
        tx_cost = trade * (self.fee + self.slippage)
        strat = ret * pos.shift(1).fillna(0) - tx_cost

        out = pd.DataFrame(index=x.index)
        out["open"], out["high"], out["low"], out["close"], out["volume"] = o, h, l, c, v
        out["atr"] = atr
        out["dc_high"] = dc_hi
        out["dc_low"] = dc_lo
        out["exit_low"] = ex_lo
        out["exit_high"] = ex_hi
        out["signal_long"] = long_entry_allowed.astype(int)
        out["signal_short"] = short_entry.astype(int)
        out["position"] = pos
        out["entry_price"] = entry_price
        out["stop_price"] = stop_price
        out["stop_hit"] = stop_hit_flag
        out["returns"] = strat
        out["equity"] = (1 + strat).cumprod()
        return out
