import pandas_datareader.data as web
import matplotlib.pyplot as plt
import pandas as pd

# Pobieranie danych ze Stooq
try:
    # 10PLY.B - polskie obligacje skarbowe 10-letnie
    yield_10y = web.DataReader('10PLY.B', 'stooq')
    # 2PLY.B - polskie obligacje skarbowe 2-letnie (lepsze rynkowe proxy niż 3M)
    yield_2y = web.DataReader('2PLY.B', 'stooq')

    # Łączenie i obliczanie spreadu
    data = pd.DataFrame({
        '10Y': yield_10y['Close'],
        '2Y': yield_2y['Close']
    }).dropna()

    data['Spread'] = data['10Y'] - data['2Y']

    # Ograniczenie czasu na wykresie - styl jak na FRED (mid-2021 do początku 2026)
    # Stooq ma indeks czasowy malejący, format rrrr-mm-dd
    data = data.loc['2026-03-05':'2021-06-01']

    # Rysowanie wykresu
    plt.figure(figsize=(12, 6))
    plt.plot(data.index, data['Spread'], color='#1f77b4', linewidth=2)
    plt.axhline(0, color='black', linewidth=1.5) # Linia zero - granica inwersji
    plt.title('Polska: Spread Rentowności Obligacji 10Y minus 2Y', fontsize=14, fontweight='bold')
    plt.ylabel('Procent (%)', fontsize=12)
    plt.grid(axis='y', linestyle='-', alpha=0.5)
    plt.tight_layout()
    plt.show()

except Exception as e:
    print(f"Pojawił się problem z pobraniem danych ze Stooq: {e}")