#!/usr/bin/env python3
import pandas as pd

df = pd.read_feather("user_data/data/binanceus/BTC_USDT-5m.feather")
df["datetime"] = pd.to_datetime(df["date"], unit="ms")
print(f"Date range: {df['datetime'].min()} to {df['datetime'].max()}")
print(f"Rows: {len(df)}")
