# https://github.com/AaiyshaD/gold-vs-sp500-analysis
# https://github.com/vinodvidhole/gold_vs_sp500_eda_project
# SP500 data from: https://shillerdata.com/ (ie_data.xls)
# Gold prices data from macrotrends: https://www.macrotrends.net/1333/historical-gold-prices-100-year-chart
# You can also get more accurate Gold Price Data from https://www.gold.org/goldhub/data/gold-prices#registration-type=google&just-verified=1
# TODO: fill in missing gold data from 1975,1976,1977 in 2nd source from 1st source
# Inflation: https://www.usinflationcalculator.com/inflation/current-inflation-rates/
# Feds Fund rate: https://www.macrotrends.net/2015/fed-funds-rate-historical-chart

"""History of Gold vs SP500
Executive Order 6102 is an executive order signed on April 5, 1933,
    by US President Franklin D. Roosevelt forbidding "the hoarding of gold coin, gold bullion, and gold certificates within the continental United States"
The limitation on gold ownership in the United States was repealed after President Gerald Ford signed the International Development Association Appropriations Act of 1975,
    a rider to which legalized private ownership of gold coins, bars, and certificates, and that went into effect **December 31, 1974**

Therefore, we must compare the price of gold to SP500 (dividends reinvested) from January 1st, 1975 onwards.

Some interesting quotes just before I asked Grok to add time-period labels to my chart:

Alan Greenspan in his Speech "The Challenge of Central Banking in a Democratic Society" (1996-12-05):

    Clearly, sustained low inflation implies less uncertainty about the future,
    and lower risk premiums imply higher prices of stocks and other earning assets.
    We can see that in the inverse relationship exhibited by price/earnings ratios and the rate of inflation in the past.
    But how do we know when irrational exuberance has unduly escalated asset values,
    which then become subject to unexpected and prolonged contractions as they have in Japan over the past decade?

Franco Modigliani, Nobel Laureate, March 30, 2000, New York Times:

    I can show, really precisely, that there are two warranted prices for a share.
    The one I prefer is based on such fundamentals as earnings and growth rates, but the bubble is rational in a certain sense.
    The expectation of growth produces the growth, which confirms the expectation; people will buy it because it went up.
    But once you are convinced that it is not growing anymore, nobody wants to hold a stock because it is overvalued.
    Everybody wants to get out and it collapses, beyond the fundamentals.”

Robert Shiller in Irrational Exuberance (2000):

    Irrational exuberance is the psychological basis of a speculative bubble.
    I define a speculative bubble as a situation in which news of price increases spurs investor enthusiasm,
    which spreads by psychological contagion from person to person,
    in the process amplifying stories that might justify the price increases,
    and bringing in a larger and larger class of investors who,
    despite doubts about the real value of an investment,
    are drawn to it partly by envy of others' successes and partly through a gamblers' excitement

Analysis

Gold prices seem to be going up as a response to **losing faith** in The Fed's ability to tame inflation. What this means is that when the market expects interest rates to rise to combat inflation,
people may start holding cash instead of buying gold. However, when inflation is perceived to be out of control, gold will continue moving upwards as a hedge against inflation. When interest rates are
cut, the gold price will rise to reflect the perceived inflation risk, HOWEVER, note that interest rates usually get cut to bring back an economy out of recession, and so the perceived inflation risk won't take
affect within a year, but rather sometime down the future. When inflation does not show up in the data, gold does not seem to be hedging, and when inflation does start showing up, interest rates will rise,
making gold even less of a hedge due to the opportunity cost of earning interest on cash.

What does it mean to tame inflation? Inflation should be non-increasing month over month, and should be below 3%.
Gold prices are corresponding to when the previous month's inflation data can be calculated, sometimes live, but sometimes delayed.

The price of gold reflects Fisher's equation. When expected real interest rates (nominal interest rate - inflation rate) go down, gold prices will rise as people who want to preserve value, will not want to hold cash.

What exactly is the "real risk-free requried rate of return"? Based on the markets real interest rate of 1.25%, however I'd argue people's required rate of return is around 2%+, whereas institutions' have a requried rate of return that is sub 1%.
There is a variety of factors that go into determining this. For one, institiutuoins can be based out of anywhere in the world. There exist countries where tax rates on investments are 0%, so what we would expect
is that these tax-free instititions drive down the pre-tax real rate of return for everyone to their own post-tax expected real rate of return. This means that people have to look for assets where no single instititon
can drive prices higher for the asset. Commodoities are a good example of this, and so gold is a good example of a commodity that people can use to hedge against inflation.


Based on the second chart, I don't believe gold is going to be crashing.
Based on the first chart, we can see that the S&P500 is not in a speculative bubble according to the TR CAPE excess yield metric.
The TR CAPE excess yield metric is the difference between the yield of the SP500 Total Return Cyclically Adjusted Price to Earnings (TR CAPE) ratio and compared to the 10-year Treasury yield adjusted for inflation.

TR CAPE:

- CAPE takes into account the business cycle and TR takes into account the various method of returning cash to shareholders (dividends, buybacks, etc)

TODO: https://www.clevelandfed.org/indicators-and-data/inflation-expectations
https://www.federalreserve.gov/aboutthefed/fedexplained/monetary-policy.htm
"""

import pandas as pd
import numpy as np
import matplotlib.pyplot as plt
from matplotlib.ticker import FuncFormatter
import os

# Expected date ranges for data validation
END_DATE = '2025-09-01'
# see preamble for why this is the earliest date we can reasonably use
START_DATE = '1975-01-01'
WINDOW_YEARS = 10  # for rolling annualized return difference

# Toggle to show rolling plot instead of year-over-year plot
SHOW_ROLLING_PLOT = True
# Toggle to show ratio plot (Gold price vs S&P 500 total return price at start of investment year)
SHOW_RATIO_PLOT = True


def load_sp500_data(file_path):
    """Load S&P 500 data from Excel file (Shiller data)."""
    df = pd.read_excel(file_path, sheet_name='Data', skiprows=7)

    def to_date(x):
        if pd.isna(x):
            return pd.NaT
        year = int(x)
        month = int(round((x - year) * 100))
        return f'{year}-{month:02d}-01'

    df['Date'] = df['Date'].apply(to_date)
    df['Date'] = pd.to_datetime(df['Date'], errors='coerce')
    df = df.dropna(subset=['Date'])
    df.set_index('Date', inplace=True)

    # Construct the S&P 500 total return index manually
    p = df['P']
    d = df['D']
    cumulative_factor = [1.0]
    for i in range(1, len(p)):
        return_rate = ((p.iloc[i] / p.iloc[i - 1]) - 1) + (d.iloc[i] / 12 / p.iloc[i - 1])
        cumulative_factor.append(cumulative_factor[-1] * (1 + return_rate))
    sp500_index = pd.Series(cumulative_factor, index=df.index) * df['P'].iloc[0]
    sp500_index = sp500_index[sp500_index.index >= pd.to_datetime(START_DATE)]
    sp500_index = sp500_index[sp500_index.index <= pd.to_datetime(END_DATE)]
    sp500_index = sp500_index.sort_index()

    # Test key index values against Excel data
    # In Excel, create a new column E "Total Return Price". Here are some formulas to reproduce for any newer dataset
    # E9: `=B9`
    # E1865: `=(B1865+C1865/12)/B1864*E1864`
    assert abs(sp500_index.loc['1975-01-01'] - 12700.93) < 0.01, (
        f'S&P 500 index at 1975-01-01 mismatch: {sp500_index.loc["1975-01-01"]}'
    )
    assert abs(sp500_index.loc['2025-09-01'] - 4452598.19) < 0.01, (
        f'S&P 500 index at 2025-09-01 mismatch: {sp500_index.loc["2025-09-01"]}'
    )

    # Compute Excess Yield for charting
    # Filter df to the date range first

    tr_cape = df['TR CAPE']
    # CPI 10 years ago (approximately 120 months)
    cpi = df['CPI']
    cpi_10ago = cpi.shift(120)
    # Inflation rate: ((CPI / CPI_10years_ago)^(1/10) - 1)
    inflation_rate = (cpi / cpi_10ago) ** (1 / 10) - 1
    # Rate GS10 / 100
    rate_gs10_pct = df['Rate GS10'] / 100
    excess_yield = (1 / tr_cape) - (rate_gs10_pct - inflation_rate)
    excess_yield = excess_yield.dropna()
    excess_yield = excess_yield[excess_yield.index >= pd.to_datetime(START_DATE)]
    excess_yield = excess_yield[excess_yield.index <= pd.to_datetime(END_DATE)].sort_index()

    tr_cape = df['TR CAPE']
    tr_cape = tr_cape.dropna()
    tr_cape = tr_cape[tr_cape.index >= pd.to_datetime(START_DATE)]
    tr_cape = tr_cape[tr_cape.index <= pd.to_datetime(END_DATE)].sort_index()

    return pd.DataFrame({'SP500': sp500_index, 'Yield': excess_yield, 'TR_Cape': tr_cape})


def load_gold_data(file_path):
    """Load gold prices from CSV file."""
    df = pd.read_csv(file_path)
    df['Date'] = pd.to_datetime(df['Date'], format='%m/%d/%Y')
    df.set_index('Date', inplace=True)
    df.columns = ['Gold']
    df = df[df.index >= pd.to_datetime(START_DATE)]
    df = df[df.index <= pd.to_datetime(END_DATE)]
    df = df.sort_index()
    return df['Gold']


def calculate_returns_by_investment_year(prices):
    """
    Calculate total returns for investments made at each available price point.
    Uses every available price point as investment date.
    Returns a dictionary with date as key and total return as value.
    """
    final_price = prices.iloc[-1]
    total_returns = ((final_price - prices) / prices.replace(0, np.nan)) * 100
    return total_returns.dropna()


def calculate_rolling_annualized_diff(df, end_date, window_years=10):
    """
    Calculate forward-looking annualized return differences over specified window.
    Starts from start_date and works forwards towards end_date.
    For years with less than window_years data, uses the available data.
    Returns a dictionary with evaluation year (start year of period) as key and difference as value.
    """
    rolling_annualized_diff = {}
    max_end_date = pd.to_datetime(end_date)
    for year in range(df.index.min().year, df.index.max().year + 1):
        sp500_year_data = df['SP500'][df['SP500'].index.year == year]
        gold_year_data = df['Gold'][df['Gold'].index.year == year]

        if len(sp500_year_data) == 0 or len(gold_year_data) == 0:
            continue

        initial_date = sp500_year_data.index[0]
        initial_sp500 = sp500_year_data.iloc[0]
        initial_gold = gold_year_data.iloc[0]

        # Get price of min(10 years later, end_date)
        target_year_end = year + window_years
        end_year_used = min(target_year_end, df.index.max().year)
        end_date_year = pd.to_datetime(f'{end_year_used}-{12}-{31}')
        actual_end_date = df.index.asof(min(end_date_year, max_end_date))

        final_sp500 = df['SP500'].loc[actual_end_date]
        final_gold = df['Gold'].loc[actual_end_date]

        # Calculate total return and annualized return
        years_held = (actual_end_date - initial_date).days / 365.25
        total_return_sp500 = (final_sp500 / initial_sp500 - 1) * 100
        total_return_gold = (final_gold / initial_gold - 1) * 100

        ann_return_sp500 = (
            ((1 + total_return_sp500 / 100) ** (1 / years_held) - 1) * 100 if total_return_sp500 != -100 else -100
        )
        ann_return_gold = (
            ((1 + total_return_gold / 100) ** (1 / years_held) - 1) * 100 if total_return_gold != -100 else -100
        )

        rolling_annualized_diff[year] = ann_return_sp500 - ann_return_gold

    return rolling_annualized_diff


def main():
    print('Loading data from local files...')
    print('Note: Using S&P 500 Nominal Total Return (computed) from Shiller data')
    print('      Using gold prices from Macrotrends CSV\n')

    sp500 = load_sp500_data('data/sp500_data.xls')
    gold = load_gold_data('data/gold_prices_macrotrends_20251008T223912.csv')

    # Test that first and last dates are as expected
    expected_sp500_start = pd.to_datetime(START_DATE)
    expected_gold_start = pd.to_datetime(START_DATE)
    expected_sp500_end = pd.to_datetime(END_DATE)
    expected_gold_end = pd.to_datetime(END_DATE)

    assert sp500.index.min() == expected_sp500_start, (
        f'S&P 500 start date mismatch: expected {expected_sp500_start}, got {sp500.index.min()}'
    )
    assert sp500.index.max() == expected_sp500_end, (
        f'S&P 500 end date mismatch: expected {expected_sp500_end}, got {sp500.index.max()}'
    )

    assert gold.index.min() == expected_gold_start, (
        f'Gold start date mismatch: expected {expected_gold_start}, got {gold.index.min()}'
    )
    assert gold.index.max() == expected_gold_end, (
        f'Gold end date mismatch: expected {expected_gold_end}, got {gold.index.max()}'
    )

    # Align the data (use common dates for total returns)
    sp500_monthly = sp500['SP500'].resample('ME').first()
    real_pe_excess_yield_monthly = sp500['Yield'].resample('ME').first()
    gold_monthly = gold.resample('ME').first()
    df = pd.DataFrame({'SP500': sp500_monthly, 'Gold': gold_monthly, 'Yield': real_pe_excess_yield_monthly})

    if len(df) == 0:
        print('Error: No overlapping data found')
        return

    print(f'Data range: {df.index.min().date()} to {df.index.max().date()}')

    # Calculate returns by investment month
    start_year = df.index.min().year
    end_year = df.index.max().year

    sp500_returns = calculate_returns_by_investment_year(df['SP500'])
    gold_returns = calculate_returns_by_investment_year(df['Gold'])

    # Create results directory
    results_dir = 'results/gold-vs-sp500'
    os.makedirs(results_dir, exist_ok=True)

    # Create results DataFrame
    results = pd.DataFrame(
        {
            'Investment_Date': list(sp500_returns.keys()),
            'SP500_Return_%': [sp500_returns[year] for year in sp500_returns.keys()],
            'Gold_Return_%': [gold_returns[year] for year in gold_returns.keys()],
        }
    )

    # Calculate annualized returns
    results['Years_Held'] = (df.index.max() - results['Investment_Date']).dt.days / 365.25
    results['SP500_Annualized_%'] = np.where(
        results['Years_Held'] > 0,
        ((1 + results['SP500_Return_%'] / 100) ** (1 / results['Years_Held']) - 1) * 100,
        np.nan,
    )
    results['Gold_Annualized_%'] = np.where(
        results['Years_Held'] > 0,
        ((1 + results['Gold_Return_%'] / 100) ** (1 / results['Years_Held']) - 1) * 100,
        np.nan,
    )

    results['SP500_Beats_Gold'] = results['SP500_Return_%'] > results['Gold_Return_%']
    results['Difference_%'] = results['SP500_Return_%'] - results['Gold_Return_%']
    results['Difference_Annualized_%'] = results['SP500_Annualized_%'] - results['Gold_Annualized_%']

    # Use annualized returns, dropping NaN for current year
    annualized_sp500 = results['SP500_Annualized_%'].dropna()
    annualized_gold = results['Gold_Annualized_%'].dropna()
    # Geometric mean for overall annualized return all time
    sp500_ann_since_start = (
        (np.exp(np.log(1 + annualized_sp500 / 100).mean()) - 1) * 100 if len(annualized_sp500) > 0 else np.nan
    )
    gold_ann_since_start = (
        (np.exp(np.log(1 + annualized_gold / 100).mean()) - 1) * 100 if len(annualized_gold) > 0 else np.nan
    )

    # Calculate beats using annualized variables
    beats_count_annualized = (annualized_sp500 > annualized_gold).sum()
    print(f'S&P 500 beats gold in {beats_count_annualized}/{len(annualized_sp500)} annualized y/y comparisons')

    # Calculate year-over-year returns using full data for each
    sp500_yoy = (
        sp500['SP500']
        .groupby(sp500.index.year)
        .agg(lambda x: (x.iloc[-1] / x.iloc[0] - 1) * 100 if len(x) > 0 else np.nan)
        .dropna()
    )
    gold_yoy = (
        gold.groupby(gold.index.year)
        .agg(lambda x: (x.iloc[-1] / x.iloc[0] - 1) * 100 if len(x) > 0 else np.nan)
        .dropna()
    )

    # Calculate yoy beats count
    years_sp500_yoy_beats = (sp500_yoy > gold_yoy).sum()
    total_years_yoy = len(sp500_yoy)

    stats_text = f"""Summary Statistics:
Years S&P 500 beat Gold: {years_sp500_yoy_beats}/{total_years_yoy}
Annualized return S&P 500 since {start_year}: {sp500_ann_since_start:.1f}%
Annualized return Gold since {start_year}: {gold_ann_since_start:.1f}%
Median Annualized S&P 500: {annualized_sp500.median():.1f}%
Median Annualized Gold: {annualized_gold.median():.1f}%"""

    # Save results to Excel
    with pd.ExcelWriter(f'{results_dir}/gold_vs_sp500_results.xlsx', engine='openpyxl') as writer:
        results.to_excel(writer, sheet_name='Results', index=False)
        # Calculate monthly ratio
        monthly_ratio = df['Gold'] / df['SP500']
        monthly_ratio.to_frame('Gold_SP500_Ratio').to_excel(writer, sheet_name='Monthly_Ratio')
        # Save TR Cape and Excess Yield
        sp500[['TR_Cape', 'Yield']].reset_index().to_excel(writer, sheet_name='TR_Cape_Excess_Yield', index=False)
    print(f"Results saved as '{results_dir}/gold_vs_sp500_results.xlsx'")

    # Summary statistics (using annualized returns)
    print('\n' + '=' * 80)
    print('SUMMARY STATISTICS')
    print('=' * 80)
    print(stats_text)

    # Calculate WINDOW_YEARS rolling annualized return differences
    rolling_annualized_diff = calculate_rolling_annualized_diff(df, END_DATE, window_years=WINDOW_YEARS)

    # Visualization
    # Helper function for period label styling
    def create_bbox(facecolor, alpha=0.5):
        return dict(boxstyle='round,pad=0.3', facecolor=facecolor, alpha=alpha)

    # Add period shadings to both graphs
    def add_period_shades_datetime():
        # Greenspan line
        plt.axvline(x=pd.to_datetime('1996-01-01'), color='#075582', linestyle='--', linewidth=1.5)
        # Dot Com Bubble
        plt.axvspan(pd.to_datetime('1997-01-01'), pd.to_datetime('2002-12-31'), color='blue', alpha=0.3)
        # Modigliani line
        plt.axvline(x=pd.to_datetime('2000-01-01'), color='#075582', linestyle='--', linewidth=1.5)
        # GFC period
        plt.axvspan(pd.to_datetime('2007-01-01'), pd.to_datetime('2009-12-31'), color='purple', alpha=0.3)
        # COVID ZIRP period
        plt.axvspan(pd.to_datetime('2020-01-01'), pd.to_datetime('2022-12-31'), color='green', alpha=0.3)
        # Inflation rise line
        plt.axvline(x=pd.to_datetime('2021-01-01'), color='orange', linestyle='--', linewidth=1.5)
        # Inflation drop and final hike
        plt.axvline(x=pd.to_datetime('2023-01-01'), color='orange', linestyle='--', linewidth=1.5)

    def add_period_shades():
        # Greenspan line
        plt.axvline(x=1996, color='#075582', linestyle='--', linewidth=1.5)
        # Dot Com Bubble
        plt.axvspan(1997, 2002, color='blue', alpha=0.3)
        # Modigliani line
        plt.axvline(x=2000, color='#075582', linestyle='--', linewidth=1.5)
        # GFC period
        plt.axvspan(2007, 2009, color='purple', alpha=0.3)
        # COVID ZIRP period
        plt.axvspan(2020, 2022, color='green', alpha=0.3)
        # Inflation rise line
        plt.axvline(x=2021, color='orange', linestyle='--', linewidth=1.5)
        # Inflation drop and final hike
        plt.axvline(x=2023, color='orange', linestyle='--', linewidth=1.5)

    plt.figure(figsize=(14, 8))
    plt.suptitle('Gold vs S&P 500 Total Return Price', fontsize=16, fontweight='bold')

    # Plot 1: Year-over-year returns as bar chart
    plt.subplot(2, 1, 1)
    width = 0.35
    years = sp500_yoy.index
    plt.bar(years - width / 2, sp500_yoy.values, width=width, label='S&P 500', alpha=0.8)
    plt.bar(years + width / 2, gold_yoy.values, width=width, label='Gold', alpha=0.8)

    add_period_shades()

    plt.xlabel('Year')
    plt.ylabel('Year-over-Year Return (%)')
    plt.title('Year-over-Year Returns for S&P 500 and Gold\n(Based on Investing at the Start of Each Year)')
    plt.legend()
    plt.xticks(years, rotation=45)
    plt.xlim(left=1974.5, right=2025.5)
    plt.grid(True, alpha=0.3)

    # Plot 2: Annualized Difference
    plt.subplot(2, 1, 2)
    # For current year (2025), use total % if annualized is NaN
    display_col = results['Difference_Annualized_%'].where(
        results['Difference_Annualized_%'].notna(), results['Difference_%']
    )
    colors = ['green' if x > 0 else 'red' for x in display_col]
    # Convert years to datetime for alignment, centering bars
    min_year = results['Investment_Date'].min().year
    max_year = results['Investment_Date'].max().year
    year_center_dates = pd.to_datetime([f'{y}-07-02' for y in range(min_year, max_year + 1)])
    ax1 = plt.gca()
    ax1.set_xlim(left=pd.to_datetime(f'{min_year}-01-01'), right=pd.to_datetime(f'{max_year + 1}-01-01'))
    ax1.bar(results['Investment_Date'], display_col, color=colors, alpha=0.6, width=365.25 / 12)
    ax1.set_xlabel('Investment Date')
    ax1.set_ylabel('Annualized Return Difference (S&P 500 - Gold) %')
    ax1.set_title('Annualized S&P 500 Outperformance vs Gold by Investment Month')
    ax1.set_xticks(year_center_dates)
    ax1.set_xticklabels([y for y in range(min_year, max_year + 1)], rotation=45)
    ax1.axhline(y=0, color='black', linestyle='-', linewidth=0.5)
    ax1.grid(True, alpha=0.3)
    ax1.set_ylim(-50, 30)
    ax1.set_yticks(np.arange(-50, 30, 10))

    # Add real PE excess yield line (monthly data)
    ax2 = ax1.twinx()
    ax2.plot(df.index, df['Yield'], 'b-', linewidth=2, alpha=0.7, label='Excess TR CAPE Yield')
    ax2.set_ylabel('Excess TR CAPE Yield (%)', color='blue', fontsize=12)
    ax2.yaxis.set_major_formatter(FuncFormatter(lambda x, pos: f'{x * 100:.0f}'))
    ax2.tick_params(axis='y', labelcolor='blue')

    add_period_shades_datetime()

    fig = plt.gcf()

    plt.figtext(
        0.1,
        0.45,
        stats_text,
        fontsize=9,
        ha='left',
        va='center',
        bbox=dict(boxstyle='round,pad=0.4', facecolor='lightgray', alpha=0.8),
    )
    fig.text(
        0.5,
        0.53,
        "Greenspan 'Irrational Exuberance' (Dec 1996)",
        ha='center',
        va='center',
        fontsize=9,
        color='white',
        bbox=create_bbox('#075582', 0.8),
    )
    fig.text(
        0.49, 0.49, 'Dot Com Bubble (1997 - 2002)', ha='center', va='center', fontsize=9, bbox=create_bbox('blue', 0.5)
    )
    fig.text(
        0.58,
        0.45,
        "Modigliani 'the bubble' (Mar 2000)",
        ha='center',
        va='center',
        fontsize=9,
        color='white',
        bbox=create_bbox('#075582', 0.8),
    )
    fig.text(
        0.67,
        0.49,
        'Great Financial Crisis (Oct 2007 - Mar 2009)',
        ha='center',
        va='center',
        fontsize=9,
        bbox=create_bbox('purple', 0.5),
    )
    fig.text(
        0.76,
        0.45,
        'COVID ZIRP (Mar 2020 - Mar 2022)',
        ha='center',
        va='center',
        fontsize=9,
        bbox=create_bbox('green', 0.5),
    )
    fig.text(
        0.8,
        0.53,
        'Inflation Rise (Apr 2021: 4.2% y/y, May 5%)',
        ha='center',
        va='center',
        fontsize=9,
        bbox=create_bbox('orange', 0.5),
    )
    fig.text(
        0.88,
        0.49,
        'Inflation Drop & Final Fed Hike (Jun - Aug 2023)',
        ha='center',
        va='center',
        fontsize=9,
        bbox=create_bbox('orange', 0.5),
    )

    plt.subplots_adjust(bottom=0.1, hspace=0.8)

    # Add note for YTD data
    plt.figtext(
        0.5,
        0.01,
        f'Note: {end_year} is based on year-to-date returns and may not represent full year performance.',
        ha='center',
        va='center',
        fontsize=7,
        style='italic',
    )

    # plt.tight_layout()
    plt.savefig(f'{results_dir}/gold_vs_sp500_plot.png', dpi=300, bbox_inches='tight')
    print(f"\nChart saved as '{results_dir}/gold_vs_sp500_plot.png'")
    plt.show()

    if SHOW_RATIO_PLOT:
        # TODO: show 10yr yield vs inflation rate (real interest rate) on the same chart
        years_to_show = 35
        end_time = df.index.max()
        start_time = end_time - pd.DateOffset(years=years_to_show)

        # Calculate monthly ratio
        monthly_ratio = df['Gold'] / df['SP500']
        monthly_ratio = monthly_ratio[monthly_ratio.index >= start_time]

        plt.figure(figsize=(14, 8))
        plt.plot(monthly_ratio.index, monthly_ratio.values, linestyle='-', alpha=0.7)
        plt.xlabel('Date')
        plt.ylabel('Gold Price / SP500 Total Return Price')
        plt.title(f'Gold Price to S&P 500 Total Return Price Ratio (Last {years_to_show} Years)')
        # Set xticks to yearly intervals
        year_locs = pd.date_range(start=monthly_ratio.index.min(), end=monthly_ratio.index.max(), freq='YS')
        plt.xticks(year_locs, [d.year for d in year_locs], rotation=45)
        plt.grid(True, alpha=0.3)

        add_period_shades_datetime()

        plt.tight_layout()
        plt.savefig(f'{results_dir}/gold_sp500_ratio_plot_{years_to_show}_years.png', dpi=300, bbox_inches='tight')
        print(f"\nRatio chart saved as '{results_dir}/gold_sp500_ratio_plot.png'")
        plt.show()
    if SHOW_ROLLING_PLOT:
        plt.figure(figsize=(14, 8))
        plt.suptitle('Gold vs S&P 500 Total Return Price - Rolling View', fontsize=16, fontweight='bold')

        # Plot: Rolling
        rolling_years = list(rolling_annualized_diff.keys())
        rolling_values = list(rolling_annualized_diff.values())
        colors_rolling = ['green' if x > 0 else 'red' for x in rolling_values]
        plt.bar(rolling_years, rolling_values, color=colors_rolling, alpha=0.6)

        add_period_shades()

        plt.xlabel(f'Investment Year (Start of {WINDOW_YEARS}-Year Period)')
        plt.ylabel(f'{WINDOW_YEARS}-Year Annualized Return Difference %')
        plt.title(f'{WINDOW_YEARS}-Year Rolling Annualized S&P 500 Outperformance vs Gold')

        # Include all possible investment years, even if missing data
        all_investment_years = list(range(df.index.min().year, df.index.max().year + 1))
        plt.xticks(all_investment_years, rotation=45)
        plt.xlim(left=all_investment_years[0] - 0.5, right=all_investment_years[-1] + 0.5)
        plt.axhline(y=0, color='black', linestyle='-', linewidth=0.5)
        plt.grid(True, alpha=0.3)

        # Add note for rolling view
        plt.figtext(
            0.5,
            0.04,
            f'Rolling {WINDOW_YEARS}-year annualized differences over the last 50 years.',
            ha='center',
            va='center',
            fontsize=8,
            style='italic',
            bbox=dict(boxstyle='round,pad=0.2', facecolor='whitesmoke', alpha=1.0),
        )
        plt.savefig(f'{results_dir}/gold_{WINDOW_YEARS}yr_rolling.png', dpi=300, bbox_inches='tight')
        plt.show()


if __name__ == '__main__':
    main()
