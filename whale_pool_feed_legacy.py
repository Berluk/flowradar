import argparse
import datetime
import glob
import os
import shutil
import warnings
from datetime import timedelta
from pathlib import Path

import matplotlib.dates as mdates
import matplotlib.pyplot as plt
import pandas as pd
import polars as pl
import yfinance as yf

warnings.simplefilter(action="ignore", category=FutureWarning)

# ZMIANA: Nowa nazwa bazy dla danych z wagami
LAKE_FILE = "whale_pool_lake_legacy.parquet"


def clean_old_backups(backup_dir: str = "backups", retention_days: int = 30):
    print(
        f"🧹 [Garbage Collector] Sprawdzanie kopii zapasowych starszych niż {retention_days} dni..."
    )
    if not os.path.exists(backup_dir):
        return

    now = datetime.datetime.now()
    cutoff = now - timedelta(days=retention_days)

    for filepath in glob.glob(os.path.join(backup_dir, "*.parquet")):
        file_mtime = datetime.datetime.fromtimestamp(os.path.getmtime(filepath))
        if file_mtime < cutoff:
            try:
                os.remove(filepath)
                print(f"🗑️ Usunięto przestarzały backup: {os.path.basename(filepath)}")
            except Exception as e:
                print(f"⚠️ Nie można usunąć pliku {filepath}: {e}")


# --- 1. DATA LAKE: AKTUALIZACJA BAZY (NOWA LOGIKA WAGOWA) ---
def update_data_lake(csv_filepath: str, lake_filepath: str = LAKE_FILE):
    print(f"🌊 [Data Lake] Rozpoczynam agregację pliku z systemem wagowym: {csv_filepath}...")

    try:
        q = pl.scan_csv(csv_filepath)

        if "canceled" in q.collect_schema().names():
            q = q.filter(pl.col("canceled") != "t")

        # KROK 1: Obliczenie wartości transakcji (Premium) i nadanie WAG
        q = q.with_columns(
            (pl.col("price") * pl.col("size")).alias("trade_value"),
            pl.col("sale_cond_codes").fill_null(""),
        ).with_columns(
            pl.when(pl.col("trade_value") < 10_000)
            .then(0.1)  # Szum detaliczny (internalizacja)
            .when(pl.col("trade_value") < 100_000)
            .then(0.5)  # Szum algorytmiczny
            .when(pl.col("trade_value") < 1_000_000)
            .then(1.0)  # Standard instytucjonalny
            .when(pl.col("trade_value") < 5_000_000)
            .then(2.0)  # Bloki Premium
            .otherwise(5.0)
            .alias("weight")  # Wieloryby
        )

        # KROK 2: Klasyfikacja twardej agresji i izolacja bloków pasywnych
        q = q.with_columns(
            # Odrzucamy opóźnione raporty z CVD
            pl.when(pl.col("sale_cond_codes").str.contains("(?i)average_price_trade"))
            .then(0)
            # Zabezpieczenie przed brakami danych w NBBO
            .when((pl.col("nbbo_ask") <= 0) | (pl.col("nbbo_bid") <= 0))
            .then(0)
            # Twarde uderzenie w Ask (Agresywne Kupno)
            .when(pl.col("price") >= pl.col("nbbo_ask"))
            .then(1)
            # Twarde uderzenie w Bid (Agresywna Sprzedaż)
            .when(pl.col("price") <= pl.col("nbbo_bid"))
            .then(-1)
            # Wymiana wewnątrz arkusza (Midpoint) -> Pasywna
            .otherwise(0)
            .alias("direction")
        ).with_columns(
            (pl.col("size") * pl.col("direction") * pl.col("weight")).alias(
                "weighted_signed_volume"
            ),
            (pl.col("size") * pl.col("weight")).alias("weighted_size"),
        )

        # KROK 3: Agregacja
        daily_q = q.group_by(["ticker", "date"]).agg(
            pl.col("size").sum().alias("DP_Total_Vol_Raw"),  # Surowy wolumen do dominacji
            pl.col("weighted_signed_volume")
            .sum()
            .alias("DP_Weighted_Net_CVD"),  # Taktyczne uderzenia
            # Wolumen Pasywny (direction == 0) z uwzględnieniem wag (Cicha Akumulacja)
            pl.col("weighted_size")
            .filter(pl.col("direction") == 0)
            .sum()
            .alias("DP_Weighted_Passive_Vol"),
        )

        new_data = daily_q.collect()

        if os.path.exists(lake_filepath):
            backup_dir = "backups"
            os.makedirs(backup_dir, exist_ok=True)
            timestamp = datetime.datetime.now().strftime("%Y%m%d_%H%M%S")
            backup_path = os.path.join(backup_dir, f"lake_backup_{timestamp}.parquet")

            print(f"🛡️ [Backup] Tworzenie kopii przed fuzją: {backup_path}")
            shutil.copy2(lake_filepath, backup_path)

            existing_data = pl.read_parquet(lake_filepath)
            combined = pl.concat([existing_data, new_data]).unique(
                subset=["ticker", "date"], keep="last"
            )
        else:
            combined = new_data

        combined.write_parquet(lake_filepath)
        print(
            f"✅ [Data Lake] Zapisano. Nasza baza wielorybów zawiera {len(combined)} dziennych sesji."
        )

        clean_old_backups(retention_days=30)

    except Exception as e:
        print(f"❌ Błąd aktualizacji Data Lake: {e}")


# --- 2. ODCZYT Z BAZY I TŁO RYNKOWE ---
def get_data_from_lake(ticker: str, lake_filepath: str = LAKE_FILE) -> pd.DataFrame:
    if not os.path.exists(lake_filepath):
        return pd.DataFrame()

    try:
        df_dp = (
            pl.scan_parquet(lake_filepath).filter(pl.col("ticker") == ticker).collect().to_pandas()
        )
        if df_dp.empty:
            return pd.DataFrame()

        df_dp["Date"] = pd.to_datetime(df_dp["date"]).dt.tz_localize(None)
        df_dp = df_dp.drop(columns=["date", "ticker"]).sort_values("Date")
        return df_dp
    except Exception as e:
        print(f"❌ Błąd odczytu z bazy Parquet: {e}")
        return pd.DataFrame()


def get_public_market_context(
    ticker: str, start_date: datetime.datetime, end_date: datetime.datetime
) -> pd.DataFrame:
    start = start_date - timedelta(days=300)
    end = end_date + timedelta(days=5)

    print(
        f"📈 [Yahoo Finance] Pobieranie tła publicznego ({start.strftime('%Y-%m-%d')} do {end.strftime('%Y-%m-%d')})..."
    )

    df_yf = yf.download(ticker, start=start, end=end, progress=False, auto_adjust=False)
    if df_yf.empty:
        return pd.DataFrame()

    if isinstance(df_yf.columns, pd.MultiIndex):
        try:
            df_yf = df_yf.xs(ticker, axis=1, level=1)
        except Exception:
            pass
        if isinstance(df_yf.columns, pd.MultiIndex):
            df_yf.columns = ["_".join(col).strip() for col in df_yf.columns.values]
            df_yf = df_yf.rename(columns={c: c.split("_")[0] for c in df_yf.columns})

    df_yf = df_yf.reset_index()
    if "Adj Close" in df_yf.columns and "Close" not in df_yf.columns:
        df_yf = df_yf.rename(columns={"Adj Close": "Close"})

    df = df_yf[["Date", "Close", "Volume"]].rename(
        columns={"Close": "Price", "Volume": "Public_Total_Vol"}
    )
    df["Date"] = pd.to_datetime(df["Date"]).dt.tz_localize(None)

    for col in ["Price", "Public_Total_Vol"]:
        df[col] = pd.to_numeric(df[col], errors="coerce")

    return df


# --- 3. ANALIZA I WIZUALIZACJA ---
def apply_institutional_regimes(df: pd.DataFrame, min_dom: float = 15.0) -> pd.DataFrame:
    swing_regimes = []

    for _idx, row in df.iterrows():
        current_min_dom = row.get("Dynamic_Dom_Threshold", min_dom)
        if pd.isna(current_min_dom):
            current_min_dom = min_dom

        extreme_dom = current_min_dom + 3.0

        is_overbought = row.get("Price_vs_EMA200", 0) > 0.20
        is_oversold = row.get("Price_vs_EMA200", 0) < -0.15

        roll_cvd = row.get("Rolling_5D_Weighted_CVD", 0)
        roll_dom = row.get("Rolling_5D_Dominance", 0)

        signal = "NEUTRAL / NOISE ⚖️"

        if roll_cvd > 0 and roll_dom > extreme_dom and is_oversold:
            signal = "🕵️‍♂️ TACTICAL ENTRY (Swing Bottom)"
        elif roll_cvd < 0 and roll_dom > extreme_dom and is_overbought:
            signal = "🌋 TOP PROXIMITY (Swing Dist)"
        elif roll_cvd > 0 and roll_dom > current_min_dom:
            signal = "SWING ACCUMULATION 🟢"
        elif roll_cvd < 0 and roll_dom > current_min_dom:
            signal = "SWING DISTRIBUTION 🔴"

        swing_regimes.append(signal)

    df["Swing_Regime"] = swing_regimes
    return df


def analyze_quantamental_flow(ticker: str, min_dom: float = 15.0):
    print(f"\n🔍 ROZPOCZĘCIE ANALIZY WIELORYBÓW: {ticker} (Próg Dominacji: {min_dom}%)")
    print("-" * 110)

    df_dp = get_data_from_lake(ticker)
    if df_dp.empty:
        print(f"❌ Brak danych dla tickera {ticker}. Załaduj paczki uzywając --update_file.")
        return

    min_date = df_dp["Date"].min()
    max_date = df_dp["Date"].max()

    df_public = get_public_market_context(ticker, min_date, max_date)
    if df_public.empty:
        return

    df_public["EMA200"] = df_public["Price"].ewm(span=200, adjust=False).mean()
    df = pd.merge(df_public, df_dp, on="Date", how="inner").sort_values("Date")

    if df.empty:
        print("❌ Błąd: Brak pokrywających się dat między Dark Poolem a rynkiem publicznym!")
        return

    # Skumulowane twarde CVD z wagami
    df["Cumulative_Weighted_CVD"] = df["DP_Weighted_Net_CVD"].cumsum()
    # Dominacja obliczana z czystego wolumenu (aby procenty były prawdziwe)
    df["DP_Dominance_Pct"] = (df["DP_Total_Vol_Raw"] / df["Public_Total_Vol"]) * 100

    df["Price_vs_EMA200"] = (df["Price"] - df["EMA200"]) / df["EMA200"]

    df["Rolling_5D_Weighted_CVD"] = df["DP_Weighted_Net_CVD"].rolling(window=5, min_periods=1).sum()
    df["Rolling_5D_Total_Vol_Raw"] = df["DP_Total_Vol_Raw"].rolling(window=5, min_periods=1).sum()
    df["Rolling_5D_Public_Vol"] = df["Public_Total_Vol"].rolling(window=5, min_periods=1).sum()
    df["Rolling_5D_Dominance"] = (
        df["Rolling_5D_Total_Vol_Raw"] / df["Rolling_5D_Public_Vol"]
    ) * 100
    df["Rolling_5D_Passive_Vol"] = (
        df["DP_Weighted_Passive_Vol"].rolling(window=5, min_periods=1).sum()
    )

    df["Rolling_30D_Avg_Dom"] = df["DP_Dominance_Pct"].rolling(window=30, min_periods=5).mean()
    df["Dynamic_Dom_Threshold"] = (df["Rolling_30D_Avg_Dom"] * 0.9).clip(lower=10.0)

    df = apply_institutional_regimes(df, min_dom=min_dom)

    recent_20d = df.tail(20)
    current_regime = df["Swing_Regime"].iloc[-1]

    regime_duration = 0
    for regime in reversed(df["Swing_Regime"].tolist()):
        if regime == current_regime:
            regime_duration += 1
        else:
            break

    price_change_20d = (recent_20d["Price"].iloc[-1] / recent_20d["Price"].iloc[0] - 1) * 100
    cvd_sum_20d = recent_20d["DP_Weighted_Net_CVD"].sum()
    passive_vol_20d = recent_20d["DP_Weighted_Passive_Vol"].sum()

    avg_dom_20d = recent_20d["DP_Dominance_Pct"].mean()
    current_dom_5d = df["Rolling_5D_Dominance"].iloc[-1]

    print("\n" + "=" * 125)
    print(f"🎯 STRATEGICZNE PODSUMOWANIE WIELORYBÓW (20 SESJI): {ticker}")
    print("=" * 125)
    print(f"🔹 Aktualny reżim:         {current_regime} (od {regime_duration} sesji)")
    print(f"🔹 Zmiana Ceny (20D):      {price_change_20d:+.2f}%")
    print(
        f"🔹 Wolumen Pasywny (20D):  {passive_vol_20d:,.0f} pkt. presji (Cicha akumulacja/dystrybucja)"
    )
    print(f"🔹 Skumulowane Twarde CVD: {cvd_sum_20d:+,.0f} pkt. presji (Taktyczna agresja)")
    print(
        f"🔹 Śr. Dominacja DP:       {avg_dom_20d:.1f}% (20D) vs {current_dom_5d:.1f}% (obecne 5D)"
    )

    print("\n" + "=" * 125)
    print(f"📊 RAPORT SZCZEGÓŁOWY (OSTATNIE 10 SESJI): {ticker}")
    print("=" * 125)

    latest = df.tail(10).copy().sort_values("Date", ascending=False)
    latest["Date_Fmt"] = latest["Date"].dt.strftime("%Y-%m-%d")
    latest["Price_Fmt"] = latest["Price"].apply(lambda x: f"${x:.2f}")
    latest["Pass_Vol_Fmt"] = latest["DP_Weighted_Passive_Vol"].apply(lambda x: f"{x:,.0f}")
    latest["CVD_Fmt"] = latest["DP_Weighted_Net_CVD"].apply(lambda x: f"{x:+,.0f}")
    latest["Roll_Dom_Fmt"] = latest["Rolling_5D_Dominance"].apply(lambda x: f"{x:.1f}%")

    view_df = latest[
        ["Date_Fmt", "Price_Fmt", "Pass_Vol_Fmt", "CVD_Fmt", "Roll_Dom_Fmt", "Swing_Regime"]
    ]
    view_df.columns = ["Sesja", "Cena", "Ważony Pasywny", "Ważone CVD", "Dominacja 5D", "REŻIM"]

    print(view_df.to_string(index=False, justify="right"))
    print("-" * 125)

    plot_hard_cvd(df, ticker)


def plot_hard_cvd(df: pd.DataFrame, ticker: str):
    try:
        from matplotlib.gridspec import GridSpec

        from services.volume_profile_service import _compute as _compute_vp

        # ── Volume Profile (best-effort) ────────────────────────────────────
        vp_bars, vp_poc = None, None
        try:
            payload = _compute_vp(ticker, 30, 1.0, feed_dir=Path("dark_pool_feed"))
            vp_bars, vp_poc = payload["bars"], payload["poc_price"]
        except Exception as exc:
            print(f"⚠️  Volume Profile skipped: {exc}")

        has_vp = vp_bars is not None and len(vp_bars) > 0

        plt.style.use("dark_background")

        ax_vp = None  # assigned below only when has_vp is True

        if has_vp:
            fig = plt.figure(figsize=(17, 9), constrained_layout=True)
            gs = GridSpec(
                2,
                2,
                figure=fig,
                height_ratios=[3, 1],
                width_ratios=[5, 1],
                hspace=0.05,
                wspace=0.04,
            )
            ax1 = fig.add_subplot(gs[0, 0])
            ax3 = fig.add_subplot(gs[1, 0], sharex=ax1)
            ax_vp = fig.add_subplot(gs[:, 1])
        else:
            fig, (ax1, ax3) = plt.subplots(
                2,
                1,
                figsize=(14, 9),
                gridspec_kw={"height_ratios": [3, 1]},
                sharex=True,
                constrained_layout=True,
            )
            ax_vp = None

        dates = df["Date"]
        df["CVD_Zeroed"] = df["Cumulative_Weighted_CVD"] - df["Cumulative_Weighted_CVD"].iloc[0]

        ax1.plot(
            dates, df["CVD_Zeroed"], color="#00ffcc", linewidth=2, label="Skumulowane Ważone CVD"
        )
        ax1.fill_between(
            dates, df["CVD_Zeroed"], 0, where=(df["CVD_Zeroed"] > 0), color="#00ffcc", alpha=0.15
        )
        ax1.fill_between(
            dates, df["CVD_Zeroed"], 0, where=(df["CVD_Zeroed"] < 0), color="#ff0044", alpha=0.15
        )
        ax1.set_ylabel("Presja Kierunkowa Wielorybów", color="#00ffcc")
        ax1.axhline(0, color="white", linewidth=0.8, linestyle="--")

        ax2 = ax1.twinx()
        ax2.plot(
            dates, df["Price"], color="white", linewidth=1.5, alpha=0.9, label="Cena Publiczna"
        )
        ax2.set_ylabel("Cena na giełdzie ($)", color="white")
        ax1.set_title(f"{ticker} - Aktywność Wielorybów vs Cena (Tylko rynki USA)", fontsize=14)

        lines_1, labels_1 = ax1.get_legend_handles_labels()
        lines_2, labels_2 = ax2.get_legend_handles_labels()
        ax1.legend(lines_1 + lines_2, labels_1 + labels_2, loc="upper left", framealpha=0.2)

        colors = ["#00ffcc" if val > 0 else "#ff0044" for val in df["DP_Weighted_Net_CVD"]]
        ax3.bar(dates, df["DP_Weighted_Net_CVD"], color=colors, alpha=0.7)
        ax3.set_ylabel("Dzienne Ważone CVD", color="white")
        ax3.axhline(0, color="white", linewidth=0.5, linestyle="--")

        ax3.xaxis.set_major_formatter(mdates.DateFormatter("%Y-%m-%d"))
        plt.xticks(rotation=45)

        # ── Volume Profile panel ─────────────────────────────────────────────
        if has_vp and ax_vp is not None and vp_bars is not None:
            from whale_pool_feed import _draw_vp_panel

            _ax_vp = ax_vp
            _bars = list(vp_bars)
            _current_price = float(df["Price"].iloc[-1]) if not df.empty else None
            _draw_vp_panel(
                _ax_vp, _bars, vp_poc, bucket=1.0, price_ax=ax2, current_price=_current_price
            )

        os.makedirs("charts_whale_legacy", exist_ok=True)
        current_time = datetime.datetime.now().strftime("%Y-%m-%d")
        filename = f"charts_whale_legacy/{ticker}_WHALE_CVD_legacy_{current_time}.png"
        plt.savefig(filename, dpi=300, bbox_inches="tight")
        print(f"✅ Zapisano wykres do pliku: {filename}")

        plt.show()
    except Exception as e:
        print(f"Błąd wykresu: {e}")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Twardy Skaner Wielorybów Dark Pool (Polars Lake)")
    parser.add_argument("ticker", nargs="?", help="Ticker do analizy z bazy Parquet")
    parser.add_argument("--update_file", help="Ścieżka do nowego dziennego pliku CSV")
    parser.add_argument(
        "--min_dom", type=float, default=15.0, help="Minimalny próg dominacji DP (domyślnie 15%)"
    )

    args = parser.parse_args()

    if args.update_file:
        update_data_lake(args.update_file)

    if args.ticker:
        # Sanitize common input mistakes: "TICKER=NOW" → "NOW", "ticker=now" → "NOW"
        raw = args.ticker.strip()
        if "=" in raw:
            raw = raw.split("=", 1)[-1]
        analyze_quantamental_flow(raw.upper(), min_dom=args.min_dom)
