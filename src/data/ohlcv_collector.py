"""
🌙 Moon Dev's OHLCV Data Collector
Collects Open-High-Low-Close-Volume data for specified tokens
Built with love by Moon Dev 🚀
"""

from src.config import *
from src import nice_funcs as n
import pandas as pd
from datetime import datetime
import os
from termcolor import colored, cprint
import time
from typing import Optional

try:
    # Optional: Binance futures klines as alternative OHLCV source
    from src.userland.data.binance_proxy import fetch_klines, binance_interval_from_tf
except Exception:
    fetch_klines = None
    binance_interval_from_tf = None

try:
    # Optional: OKX klines as alternative OHLCV source / fallback
    from src.userland.data.okx_proxy import fetch_klines_okx, okx_bar_from_tf
except Exception:
    fetch_klines_okx = None
    okx_bar_from_tf = None

try:
    # Optional: Coinbase klines as US-friendly fallback
    from src.userland.data.coinbase_proxy import fetch_klines_coinbase
except Exception:
    fetch_klines_coinbase = None

def collect_token_data(token, days_back=DAYSBACK_4_DATA, timeframe=DATA_TIMEFRAME):
    """Collect OHLCV data for a single token"""
    cprint(f"\n🤖 Moon Dev's AI Agent fetching data for {token}...", "white", "on_blue")
    
    try:
<<<<<<< Updated upstream
        # Get data from Birdeye
        data = n.get_data(token, days_back, timeframe)
        
=======
        # Calculate number of bars based on timeframe and days
        bars_per_day = {
            '1m': 1440, '3m': 480, '5m': 288, '15m': 96, '30m': 48,
            '1H': 24, '2H': 12, '4H': 6, '6H': 4, '8H': 3, '12H': 2,
            '1h': 24, '2h': 12, '4h': 6, '6h': 4, '8h': 3, '12h': 2,  # lowercase versions
            '1D': 1, '3D': 1/3, '1W': 1/7, '1M': 1/30,
            '1d': 1, '3d': 1/3, '1w': 1/7, '1month': 1/30  # lowercase versions
        }

        bars_needed = int(days_back * bars_per_day.get(timeframe, 24))  # Default to hourly if unknown
        cprint(f"📊 Calculating bars: {days_back} days × {timeframe} = {bars_needed} bars", "cyan")

        # Convert timeframe to HyperLiquid format (lowercase h for hours)
        hl_timeframe = timeframe.replace('H', 'h').replace('D', 'd').replace('W', 'w').replace('M', 'month')
        if hl_timeframe != timeframe:
            cprint(f"🔄 Converting timeframe: {timeframe} → {hl_timeframe} (for HyperLiquid)", "yellow")

        # Route to appropriate data source based on exchange
        if exchange == "HYPERLIQUID":
            # Use HyperLiquid API
            from src import nice_funcs_hyperliquid as hl  # lazy import
            cprint(f"🏦 Using HyperLiquid API for {token}", "cyan")
            data = hl.get_data(symbol=token, timeframe=hl_timeframe, bars=bars_needed, add_indicators=True, since_days=int(days_back))
        elif exchange == "ASTER":
            # Use HyperLiquid API for Aster symbols too (same symbols, same data)
            from src import nice_funcs_hyperliquid as hl  # lazy import
            cprint(f"🏦 Using HyperLiquid API for {token} (Aster symbols)", "cyan")
            data = hl.get_data(symbol=token, timeframe=hl_timeframe, bars=bars_needed, add_indicators=True, since_days=int(days_back))
        elif exchange == "EXTENDED":
            # Use HyperLiquid API for Extended symbols (same data source)
            from src import nice_funcs_hyperliquid as hl  # lazy import
            cprint(f"🏦 Using HyperLiquid API for {token} (Extended symbols)", "cyan")
            data = hl.get_data(symbol=token, timeframe=hl_timeframe, bars=bars_needed, add_indicators=True, since_days=int(days_back))
        elif exchange == "BINANCE":
            # Use Binance Futures klines for OHLCV
            if fetch_klines is None or binance_interval_from_tf is None:
                cprint("❌ Binance client not available", "white", "on_red")
                return None
            cprint(f"🏦 Using Binance Futures klines for {token}", "cyan")
            interval = binance_interval_from_tf(timeframe)
            # Time range in ms
            now_ms = int(time.time() * 1000)
            start_ms = now_ms - int(float(days_back) * 24 * 60 * 60 * 1000)
            # Fetch klines and conform schema
            df_bn = fetch_klines(symbol=str(token), interval=interval, start_ms=start_ms, end_ms=now_ms)
            # If empty and requesting 2H, try 1h and resample to 2H
            if (df_bn is None or df_bn.empty) and interval == "2h":
                cprint("⚠️ 2h klines empty; trying 1h and resampling to 2h", "yellow")
                df_1h = fetch_klines(symbol=str(token), interval="1h", start_ms=start_ms, end_ms=now_ms)
                if df_1h is not None and not df_1h.empty:
                    df_1h = df_1h.copy()
                    # Resample to 2H OHLCV
                    rs = df_1h.resample("2H").agg({
                        "open": "first",
                        "high": "max",
                        "low": "min",
                        "close": "last",
                        "volume": "sum",
                    }).dropna()
                    df_bn = rs
            # If still empty, fallback to OKX
            if (df_bn is None or df_bn.empty) and fetch_klines_okx is not None:
                try:
                    cprint("⚠️ Binance klines empty; falling back to OKX", "yellow")
                    # Map SOLUSDT -> SOL-USDT for OKX
                    inst_id = str(token)
                    if inst_id.endswith("USDT") and '-' not in inst_id:
                        base = inst_id[:-4]
                        inst_id = f"{base}-USDT"
                    bar = okx_bar_from_tf(timeframe) if okx_bar_from_tf else "2H"
                    df_okx = fetch_klines_okx(inst_id=inst_id, bar=bar, start_ms=start_ms, end_ms=now_ms)
                    if (df_okx is None or df_okx.empty) and bar == "2H":
                        # try 1H and resample
                        df1 = fetch_klines_okx(inst_id=inst_id, bar="1H", start_ms=start_ms, end_ms=now_ms)
                        if df1 is not None and not df1.empty:
                            rs = df1.resample("2H").agg({
                                "open": "first",
                                "high": "max",
                                "low": "min",
                                "close": "last",
                                "volume": "sum",
                            }).dropna()
                            df_okx = rs
                    if df_okx is not None and not df_okx.empty:
                        df_bn = df_okx
                except Exception as e:
                    cprint(f"⚠️ OKX fallback failed: {e}", "white", "on_red")
            # If still empty, fallback to Coinbase (fetch 1h and resample to requested H-freq when needed)
            if (df_bn is None or df_bn.empty) and fetch_klines_coinbase is not None:
                try:
                    cprint("⚠️ OKX empty; falling back to Coinbase", "yellow")
                    product = str(token)
                    if product.endswith("USDT") and '-' not in product:
                        base = product[:-4]
                        product = f"{base}-USD"
                    elif product.upper() == "SOL":
                        product = "SOL-USD"
                    df_cb = fetch_klines_coinbase(product_id=product, granularity_sec=3600, start_ms=start_ms, end_ms=now_ms)
                    if df_cb is not None and not df_cb.empty:
                        if interval == "2h":
                            rs = df_cb.resample("2H").agg({
                                "open": "first",
                                "high": "max",
                                "low": "min",
                                "close": "last",
                                "volume": "sum",
                            }).dropna()
                            df_bn = rs
                        else:
                            df_bn = df_cb
                except Exception as e:
                    cprint(f"⚠️ Coinbase fallback failed: {e}", "white", "on_red")
            if df_bn is None or df_bn.empty:
                cprint(f"❌ Binance returned no klines for {token}", "white", "on_red")
                return None
            data = df_bn.copy()
            data = data.rename_axis("timestamp").reset_index().set_index("timestamp")
        elif exchange == "COINBASE":
            if fetch_klines_coinbase is None:
                cprint("❌ Coinbase client not available", "white", "on_red")
                return None
            cprint(f"🏦 Using Coinbase klines for {token}", "cyan")
            now_ms = int(time.time() * 1000)
            start_ms = now_ms - int(float(days_back) * 24 * 60 * 60 * 1000)
            product = str(token)
            if product.endswith("USDT") and '-' not in product:
                base = product[:-4]
                product = f"{base}-USD"
            elif product.upper() == "SOL":
                product = "SOL-USD"
            df_cb = fetch_klines_coinbase(product_id=product, granularity_sec=3600, start_ms=start_ms, end_ms=now_ms)
            if df_cb is None or df_cb.empty:
                cprint(f"❌ Coinbase returned no klines for {token}", "white", "on_red")
                return None
            # Resample to requested timeframe if needed
            hl_timeframe = timeframe.replace('H', 'h').replace('D', 'd').replace('W', 'w').replace('M', 'month')
            if hl_timeframe.lower() == "2h":
                df_cb = df_cb.resample("2H").agg({
                    "open": "first",
                    "high": "max",
                    "low": "min",
                    "close": "last",
                    "volume": "sum",
                }).dropna()
            data = df_cb.copy().rename_axis("timestamp").reset_index().set_index("timestamp")
        elif exchange == "OKX":
            if fetch_klines_okx is None or okx_bar_from_tf is None:
                cprint("❌ OKX client not available", "white", "on_red")
                return None
            cprint(f"🏦 Using OKX klines for {token}", "cyan")
            bar = okx_bar_from_tf(timeframe)
            now_ms = int(time.time() * 1000)
            start_ms = now_ms - int(float(days_back) * 24 * 60 * 60 * 1000)
            inst_id = str(token)
            if inst_id.endswith("USDT") and '-' not in inst_id:
                base = inst_id[:-4]
                inst_id = f"{base}-USDT"
            df_okx = fetch_klines_okx(inst_id=inst_id, bar=bar, start_ms=start_ms, end_ms=now_ms)
            if (df_okx is None or df_okx.empty) and bar == "2H":
                cprint("⚠️ 2H empty on OKX; trying 1H and resampling to 2H", "yellow")
                df1 = fetch_klines_okx(inst_id=inst_id, bar="1H", start_ms=start_ms, end_ms=now_ms)
                if df1 is not None and not df1.empty:
                    df_okx = df1.resample("2H").agg({
                        "open": "first",
                        "high": "max",
                        "low": "min",
                        "close": "last",
                        "volume": "sum",
                    }).dropna()
            if df_okx is None or df_okx.empty:
                cprint(f"❌ OKX returned no klines for {token}", "white", "on_red")
                return None
            data = df_okx.copy()
            data = data.rename_axis("timestamp").reset_index().set_index("timestamp")
        else:
            # Default: Use Solana/Birdeye API
            try:
                from src import nice_funcs as n  # lazy import (may require 'solders')
            except Exception as e:
                cprint(
                    f"❌ Missing Solana dependency for nice_funcs (likely 'solders'). "
                    f"Install with: pip install solders solana\nError: {e}",
                    "white", "on_red"
                )
                return None
            cprint(f"🏦 Using Solana/Birdeye API for {token}", "cyan")
            data = n.get_data(token, days_back, timeframe)

>>>>>>> Stashed changes
        if data is None or data.empty:
            cprint(f"❌ Moon Dev's AI Agent couldn't fetch data for {token}", "white", "on_red")
            return None
            
        cprint(f"📊 Moon Dev's AI Agent processed {len(data)} candles for analysis", "white", "on_blue")
        
        # Save data if configured
        if SAVE_OHLCV_DATA:
            save_path = f"data/{token}_latest.csv"
        else:
            save_path = f"temp_data/{token}_latest.csv"
            
        # Ensure directory exists
        os.makedirs(os.path.dirname(save_path), exist_ok=True)
        
        # Save to CSV
        data.to_csv(save_path)
        cprint(f"💾 Moon Dev's AI Agent cached data for {token[:4]}", "white", "on_green")
        
        return data
        
    except Exception as e:
        cprint(f"❌ Moon Dev's AI Agent encountered an error: {str(e)}", "white", "on_red")
        return None

def collect_all_tokens():
    """Collect OHLCV data for all monitored tokens"""
    market_data = {}
    
    cprint("\n🔍 Moon Dev's AI Agent starting market data collection...", "white", "on_blue")
    
    for token in MONITORED_TOKENS:
        data = collect_token_data(token)
        if data is not None:
            market_data[token] = data
            
    cprint("\n✨ Moon Dev's AI Agent completed market data collection!", "white", "on_green")
    
    return market_data

if __name__ == "__main__":
    try:
        collect_all_tokens()
    except KeyboardInterrupt:
        print("\n👋 Moon Dev OHLCV Collector shutting down gracefully...")
    except Exception as e:
        print(f"❌ Error: {str(e)}")
        print("🔧 Moon Dev suggests checking the logs and trying again!") 