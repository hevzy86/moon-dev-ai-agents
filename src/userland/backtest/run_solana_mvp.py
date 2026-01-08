import argparse
import json
from datetime import datetime
from pathlib import Path

import pandas as pd

from src.userland.config import (
    DEFAULT_TIMEFRAME,
    DEFAULT_DAYSBACK,
    CHANNEL_LEN,
    EXIT_LEN,
    ATR_PERIOD,
    FEE,
    SLIPPAGE,
    LONG_ONLY,
    RUNS_DIR,
)
from src.config import SOL_ADDRESS
from src.data.ohlcv_collector import collect_token_data
from src.userland.strategies.turtle_breakout import TurtleBreakout
from src.userland.backtest.metrics import summarize
from src.userland.overlays.trend_filter import compute_trend_filter
from src.userland.overlays.sd_zones import compute_sd_overlay
from src.userland.overlays.funding_oi import compute_funding_oi_overlay


TF_TO_PERIODS_PER_YEAR = {
    "1m": 1440 * 365,
    "3m": 480 * 365,
    "5m": 288 * 365,
    "15m": 96 * 365,
    "30m": 48 * 365,
    "1H": 24 * 365,
    "2H": 12 * 365,
    "4H": 6 * 365,
    "6H": 4 * 365,
    "8H": 3 * 365,
    "12H": 2 * 365,
    "1D": 365,
    "3D": int(365 / 3),
    "1W": 52,
    "1M": 12,
}


def periods_per_year(timeframe: str) -> int:
    return TF_TO_PERIODS_PER_YEAR.get(timeframe, 365)


def main():
    p = argparse.ArgumentParser(description="Run SOL Turtle MVP backtest (spot long-only)")
    p.add_argument("--tf", default=DEFAULT_TIMEFRAME, help="Timeframe (e.g. 15m, 1H, 4H, 1D)")
    p.add_argument("--days", type=float, default=DEFAULT_DAYSBACK, help="Days back of history")
    p.add_argument("--channel", type=int, default=CHANNEL_LEN, help="Donchian channel length (default 55)")
    p.add_argument("--exit", dest="exit_len", type=int, default=EXIT_LEN, help="Exit Donchian length (default 10)")
    p.add_argument("--atr", dest="atr_period", type=int, default=ATR_PERIOD, help="ATR period (default 14)")
    p.add_argument("--stop_n", type=float, default=2.0, help="ATR multiple for stop (default 2.0)")
    p.add_argument("--fee", type=float, default=FEE, help="Fee per trade side (fraction)")
    p.add_argument("--slip", type=float, default=SLIPPAGE, help="Slippage (fraction)")
    p.add_argument("--token", default=None, help="Token identifier: SOL address for Solana, symbol for HL (e.g., SOL)")
    p.add_argument("--src", dest="source", default="SOLANA", choices=["SOLANA", "HYPERLIQUID", "ASTER", "EXTENDED", "BINANCE", "COINBASE", "OKX"], help="Data source/exchange")
    p.add_argument("--outdir", default=RUNS_DIR, help="Output directory for CSV/JSON (default: userland runs dir)")
    p.add_argument("--tag", default=None, help="Optional tag to prefix output filenames (e.g., exp1)")
    # Overlay flags
    p.add_argument("--trend_filter", action="store_true", help="Enable MA+ADX trend filter overlay")
    p.add_argument("--ma", type=int, default=200, help="MA length for trend filter (default 200)")
    p.add_argument("--adx_len", type=int, default=14, help="ADX length (default 14)")
    p.add_argument("--adx_thr", type=float, default=20.0, help="ADX threshold (default 20.0)")
    # Snapshots
    p.add_argument("--snapshots", action="store_true", help="Save daily snapshots in run folder")
    # Supply/Demand Zones overlay
    p.add_argument("--zones_filter", action="store_true", help="Enable Supply/Demand zones filter overlay")
    p.add_argument("--pivot_k", type=int, default=3, help="Fractal half-window k (default 3)")
    p.add_argument("--zone_width_atr", type=float, default=0.5, help="Zone width cushion in ATR (default 0.5)")
    p.add_argument("--touch_thr_atr", type=float, default=1.0, help="Touch proximity threshold in ATR (default 1.0)")
    # Funding/OI overlay
    p.add_argument("--funding_filter", action="store_true", help="Enable Funding/OI overlay filter")
    p.add_argument("--fund_ema", type=int, default=24, help="EMA length for funding rate (default 24)")
    p.add_argument("--fund_thr", type=float, default=0.0, help="Max allowed funding EMA (<= thr) to allow longs (default 0.0)")
    p.add_argument("--oi_ma", type=int, default=24, help="MA length for Open Interest (default 24)")
    p.add_argument("--oi_slope_thr", type=float, default=0.0, help="Max allowed OI MA slope (<= thr) to allow longs (default 0.0)")
    p.add_argument("--funding_csv", type=str, default=None, help="Optional local CSV path for funding data (fallback)")
    p.add_argument("--oi_csv", type=str, default=None, help="Optional local CSV path for open interest data (fallback)")
    p.add_argument("--binance_proxy", action="store_true", help="Use Binance futures proxy for funding/OI")
    p.add_argument("--binance_symbol", type=str, default=None, help="Binance symbol for proxy (default <SYMBOL>USDT)")
    p.add_argument("--binance_oi_period", type=str, default=None, help="Binance OI period (5m,15m,30m,1h,2h,4h,6h,12h). Default inferred from TF")
    p.add_argument("--no_api_fallback", action="store_true", help="Disable MoonDev API fallback for funding/OI (use only Binance/CSV)")
    p.add_argument("--okx_funding_proxy", action="store_true", help="Use OKX public API for funding rates (fallback/US friendly)")
    p.add_argument("--okx_inst_id", type=str, default=None, help="OKX instrument id for funding (e.g., SOL-USDT-SWAP)")
    # Presets and slicing
    p.add_argument("--preset", type=str, default=None, choices=["prod"], help="Quick preset of overlays/params (e.g., 'prod')")
    p.add_argument("--slice_days", type=float, default=None, help="Optional: slice to last N days within loaded data")
    p.add_argument("--slice_offset_days", type=float, default=0.0, help="Optional: offset end of slice by M days from latest (for previous windows)")
    args = p.parse_args()

    # Optional preset overrides (apply after parsing args)
    if args.preset == "prod":
        # Zones
        args.zones_filter = True
        args.pivot_k = 3
        args.zone_width_atr = 0.5
        args.touch_thr_atr = 1.0
        # Funding/OI via Binance (no API fallback)
        args.funding_filter = True
        args.fund_ema = 24
        args.fund_thr = -0.00005
        args.oi_ma = 24
        args.oi_slope_thr = 0.0
        args.binance_proxy = True
        if args.binance_symbol is None:
            args.binance_symbol = "SOLUSDT"
        if not args.binance_oi_period:
            args.binance_oi_period = "4h"
        args.no_api_fallback = True
        if not args.tag:
            args.tag = "prod_zones_fund_bnb_noapi_fe24_ft-5e-5_om24"

    tf = args.tf
    days = args.days
    source = args.source

    # Determine token default based on data source
    if args.token:
        token = args.token
    else:
        if source == "SOLANA":
            token = SOL_ADDRESS
        elif source == "BINANCE":
            token = "SOLUSDT"
        elif source == "COINBASE":
            token = "SOL-USD"
        elif source == "OKX":
            token = "SOL-USDT"
        else:
            token = "SOL"

    print(f"\n🔍 Loading data: source={source}, token={token[:8]}..., timeframe={tf}, days={days}")
    df = collect_token_data(token=token, days_back=days, timeframe=tf, exchange=source)
    if df is None or len(df) == 0:
        print("❌ No data returned")
        return

    # Optional slicing window inside the loaded data (e.g., previous 180d)
    if args.slice_days is not None:
        try:
            # Prefer explicit timestamp column if present
            ts_series = None
            if "timestamp" in df.columns:
                ts_try = pd.to_datetime(df["timestamp"], errors="coerce")
                if ts_try.notna().sum() > 0:
                    ts_series = ts_try
            if ts_series is None:
                # Fallback: try interpreting index as datetime or epoch ms
                ts_try = pd.to_datetime(df.index, errors="coerce")
                if ts_try.notna().sum() == 0:
                    ts_try = pd.to_datetime(df.index, errors="coerce", unit="ms")
                if ts_try.notna().sum() > 0:
                    ts_series = ts_try

            if ts_series is None or ts_series.notna().sum() == 0:
                print("⚠️ Skipping slicing: no valid datetime timestamps detected")
            else:
                end_time = ts_series.max() - pd.Timedelta(days=float(args.slice_offset_days or 0.0))
                start_time = end_time - pd.Timedelta(days=float(args.slice_days))
                before = len(df)
                mask = (ts_series > start_time) & (ts_series <= end_time)
                df = df.loc[mask]
                after = len(df)
                print(f"🪚 Sliced data to window [{start_time} .. {end_time}] rows: {before} -> {after}")
                if after == 0:
                    print("❌ Slice produced empty dataset")
                    return
        except Exception as e:
            print(f"⚠️ Failed to slice data window: {e}")
            return

    # Ensure required columns
    lower_cols = {c.lower(): c for c in df.columns}
    required = ["open", "high", "low", "close", "volume"]
    if not all(c in lower_cols for c in required):
        print(f"❌ Data is missing required OHLCV columns; got {list(df.columns)}")
        return

    # Keep OHLCV only for the strategy input
    ohlcv = pd.DataFrame({
        "open": df[lower_cols["open"]].astype(float),
        "high": df[lower_cols["high"]].astype(float),
        "low": df[lower_cols["low"]].astype(float),
        "close": df[lower_cols["close"]].astype(float),
        "volume": df[lower_cols["volume"]].astype(float),
    }, index=df.index)

    strat = TurtleBreakout(
        channel_len=args.channel,
        exit_len=args.exit_len,
        atr_period=args.atr_period,
        stop_n=args.stop_n,
        fee=args.fee,
        slippage=args.slip,
        long_only=LONG_ONLY,
    )

    # Optional overlay: trend filter
    entry_filters = []
    overlay_meta = {}
    if args.trend_filter:
        tf_overlay = compute_trend_filter(ohlcv, ma_len=args.ma, adx_len=args.adx_len, adx_thr=args.adx_thr)
        entry_filters.append(tf_overlay["filter"])
        overlay_meta["trend_filter"] = {
            "enabled": True,
            "ma": args.ma,
            "adx_len": args.adx_len,
            "adx_thr": args.adx_thr,
        }
    if args.zones_filter:
        sd_overlay = compute_sd_overlay(
            ohlcv,
            atr_period=args.atr_period,
            pivot_k=args.pivot_k,
            zone_width_atr=args.zone_width_atr,
            touch_thr_atr=args.touch_thr_atr,
        )
        entry_filters.append(sd_overlay["filter"])
        overlay_meta["zones_filter"] = {
            "enabled": True,
            "pivot_k": args.pivot_k,
            "zone_width_atr": args.zone_width_atr,
            "touch_thr_atr": args.touch_thr_atr,
        }
    if args.funding_filter:
        fo_overlay = compute_funding_oi_overlay(
            ohlcv,
            symbol="SOL",
            fund_ema=args.fund_ema,
            fund_thr=args.fund_thr,
            oi_ma=args.oi_ma,
            oi_slope_thr=args.oi_slope_thr,
            funding_csv=args.funding_csv,
            oi_csv=args.oi_csv,
            use_binance_proxy=args.binance_proxy,
            binance_symbol=args.binance_symbol,
            binance_oi_period=args.binance_oi_period,
            no_api_fallback=args.no_api_fallback,
            use_okx_proxy_funding=args.okx_funding_proxy,
            okx_inst_id=args.okx_inst_id,
        )
        entry_filters.append(fo_overlay["filter"])
        overlay_meta["funding_oi"] = {
            "enabled": True,
            "symbol": "SOL",
            "fund_ema": args.fund_ema,
            "fund_thr": args.fund_thr,
            "oi_ma": args.oi_ma,
            "oi_slope_thr": args.oi_slope_thr,
            "funding_csv": args.funding_csv,
            "oi_csv": args.oi_csv,
            "binance_proxy": args.binance_proxy,
            "binance_symbol": args.binance_symbol,
            "binance_oi_period": args.binance_oi_period,
            "no_api_fallback": args.no_api_fallback,
            "okx_funding_proxy": args.okx_funding_proxy,
            "okx_inst_id": args.okx_inst_id,
        }
    entry_filter = None
    if entry_filters:
        # Intersect all filters (AND)
        entry_filter = entry_filters[0]
        for f in entry_filters[1:]:
            entry_filter = entry_filter & f.reindex(entry_filter.index).fillna(False)

    print("🚀 Running TurtleBackout...")
    res = strat.run(ohlcv, entry_filter=entry_filter)

    # Summarize performance
    ppy = periods_per_year(tf)
    stats = summarize(res, periods_per_year=ppy)

    # Save results into timestamped subfolder by default
    base_out_dir = Path(args.outdir)
    ts_base = datetime.now().strftime("%Y%m%d_%H%M")
    out_dir = base_out_dir / ts_base
    # If exists (second run within a minute), add seconds
    if out_dir.exists():
        ts_base = datetime.now().strftime("%Y%m%d_%H%M%S")
        out_dir = base_out_dir / ts_base
    out_dir.mkdir(parents=True, exist_ok=True)
    base_stem = f"sol_turtle_{tf}_{args.channel}_{args.exit_len}_{args.atr_period}"
    stem = f"{args.tag}_{base_stem}" if args.tag else base_stem
    csv_path = out_dir / f"{stem}.csv"
    json_path = out_dir / f"{stem}.json"

    res.to_csv(csv_path)
    with open(json_path, "w") as f:
        json.dump({
            "token": token,
            "timeframe": tf,
            "exchange": source,
            "days_back": days,
            "run_timestamp": ts_base,
            "outdir": str(base_out_dir),
            "run_dir": str(out_dir),
            "tag": args.tag,
            "params": {
                "channel_len": args.channel,
                "exit_len": args.exit_len,
                "atr_period": args.atr_period,
                "stop_n": args.stop_n,
                "fee": args.fee,
                "slippage": args.slip,
                "long_only": LONG_ONLY,
            },
            "overlays": overlay_meta,
            "stats": stats,
        }, f, indent=2)

    print("\n📊 Backtest summary:")
    for k, v in stats.items():
        print(f" - {k}: {v}")
    print(f"\n💾 Saved: {csv_path}")
    print(f"💾 Saved: {json_path}")

    # Optional daily snapshots
    if args.snapshots:
        snap_dir = out_dir / "snapshots"
        snap_dir.mkdir(parents=True, exist_ok=True)
        # Determine timestamps for grouping
        ts_col = None
        if "timestamp" in df.columns and pd.api.types.is_datetime64_any_dtype(df["timestamp"]):
            ts_col = df["timestamp"]
        else:
            try:
                ts_col = pd.to_datetime(df.index)
            except Exception:
                ts_col = None
        if ts_col is not None:
            res_idx = pd.DatetimeIndex(ts_col)
            daily = pd.DataFrame({
                "equity": res["equity"].values,
                "position": res["position"].values,
            }, index=res_idx)
            # trades as position changes
            daily["trades"] = daily["position"].diff().abs().fillna(0)
            grp = daily.groupby(daily.index.date)
            for day, g in grp:
                payload = {
                    "date": str(day),
                    "equity_last": float(g["equity"].iloc[-1]),
                    "trades": int(g["trades"].sum()),
                }
                with open(snap_dir / f"{day}.json", "w") as sf:
                    json.dump(payload, sf, indent=2)
            print(f"📸 Daily snapshots saved to {snap_dir}")
        else:
            print("⚠️ Skipping snapshots: no datetime index/column detected")


if __name__ == "__main__":
    main()
