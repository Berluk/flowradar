import time

import polars as pl


def process_dark_pool_file(filepath: str) -> pl.DataFrame:
    print(f"📥 Scanning file: {filepath}...")
    start_time = time.time()

    # Lazy loading — Polars optimises the query before loading into RAM
    q = pl.scan_csv(filepath)

    # 1. Filter cancelled trades ('t' means 'true')
    # Assumes vendor uses 't' or 'f' based on CSV convention
    q = q.filter(pl.col("canceled") != "t")

    # 2. Lee-Ready algorithm (Tick Test)
    q = (
        q.with_columns(
            # A. Calculate midpoint of the spread
            ((pl.col("nbbo_ask") + pl.col("nbbo_bid")) / 2).alias("midpoint")
        )
        .with_columns(
            # B. Classify direction: 1 (Aggressive Buy), -1 (Sell), 0 (Exact Midpoint)
            pl.when(pl.col("price") > pl.col("midpoint"))
            .then(1)
            .when(pl.col("price") < pl.col("midpoint"))
            .then(-1)
            .otherwise(0)
            .alias("direction")
        )
        .with_columns(
            # C. Sign the volume (Trade Size * Direction)
            (pl.col("size") * pl.col("direction")).alias("signed_volume")
        )
    )

    # 3. Aggregation — collapse millions of ticks into one daily row per Ticker
    result = (
        q.group_by(["ticker", "date"])
        .agg(
            pl.col("size").sum().alias("Total_DP_Volume"),
            pl.col("signed_volume").sum().alias("Net_CVD_Flow"),
            (pl.col("direction") == 1).sum().alias("Buy_Trades"),
            (pl.col("direction") == -1).sum().alias("Sell_Trades"),
            (pl.col("direction") == 0).sum().alias("Midpoint_Trades"),
        )
        .sort("Total_DP_Volume", descending=True)
    )

    # 4. Launch the multi-threaded engine (data materialisation)
    df = result.collect()

    end_time = time.time()
    print(f"✅ Quantisation complete in {end_time - start_time:.2f} seconds!")

    return df


if __name__ == "__main__":
    file_name = "dark_pool_feed_example.csv"

    try:
        df_cvd = process_dark_pool_file(file_name)

        # Console display options
        pl.Config.set_tbl_rows(15)
        print("\n📊 TOP 15 assets by market CVD volume:")
        print(df_cvd.head(15))

        # Optional: save aggregated output so downstream scripts can read it easily
        # df_cvd.write_csv("daily_cvd_summary.csv")
    except Exception as e:
        print(f"❌ Parsing error: {e}")
