"""Measure institutional share demand from reported holdings and compare it to price.

The most common US source is the SEC Form 13F information table.  A practical data
pipeline is:

    SEC 13F XML -> normalize manager/CUSIP/date/shares -> map CUSIP to ticker
                -> this module -> quarterly metrics and charts

The SEC information table does not contain a reliable ticker, so CUSIP-to-ticker
mapping must happen before using this module.  Inputs should contain complete
manager-level snapshots, not only managers that still own the requested stock.
A position absent from the next complete snapshot is treated as an exit.

Required CSV columns:
    manager, ticker, report_date, shares

Optional columns:
    filed_date       Date on which the holding became public.  When present, the
                     chart can use this instead of report_date to avoid look-ahead.

Example input:
    manager,ticker,report_date,filed_date,shares
    Fund A,AAPL,2024-03-31,2024-05-10,100000
    Fund B,AAPL,2024-03-31,2024-05-14,50000
    Fund A,AAPL,2024-06-30,2024-08-09,125000
    Fund B,AAPL,2024-06-30,2024-08-13,0

Example:
    python src/institutional_holdings.py holdings.csv AAPL MSFT --output results

This measures *reported changes in ownership*, which are a proxy for demand, not
actual trade volume.  Form 13F is quarterly, can be filed up to 45 days late, does
not report short positions, and may contain amendments or confidential treatment.
Do not interpret a positive flow as a real-time trading signal.
"""

from __future__ import annotations

import argparse
from pathlib import Path
from typing import Iterable

import pandas as pd

REQUIRED_COLUMNS = {'manager', 'ticker', 'report_date', 'shares'}


def load_holdings(path: str | Path) -> pd.DataFrame:
    """Load and validate normalized manager-level holdings from a CSV file."""
    holdings = pd.read_csv(path)
    missing = REQUIRED_COLUMNS.difference(holdings.columns)
    if missing:
        raise ValueError(f'Holdings file is missing columns: {", ".join(sorted(missing))}')

    holdings = holdings.copy()
    holdings['ticker'] = holdings['ticker'].astype(str).str.strip().str.upper()
    holdings['manager'] = holdings['manager'].astype(str).str.strip()
    holdings['report_date'] = pd.to_datetime(holdings['report_date'], errors='raise')
    holdings['shares'] = pd.to_numeric(holdings['shares'], errors='raise')

    if 'filed_date' in holdings:
        holdings['filed_date'] = pd.to_datetime(holdings['filed_date'], errors='coerce')
    if holdings['manager'].eq('').any():
        raise ValueError('manager cannot be empty')
    if (holdings['shares'] < 0).any():
        raise ValueError('shares cannot be negative; 13F short positions are not reported')

    return holdings


def calculate_holding_changes(holdings: pd.DataFrame, ticker: str) -> pd.DataFrame:
    """Calculate reported institutional demand for one ticker.

    Changes are calculated manager by manager and then aggregated.  This is better
    than only subtracting total ownership because it exposes simultaneous buying
    and selling.  For example, gross buys and gross sells can both be large while
    net ownership barely changes.

    Missing positions in either adjacent snapshot are interpreted as zero.  The
    caller must therefore provide complete snapshots so a missing manager does not
    accidentally look like a sale.
    """
    ticker = ticker.strip().upper()
    stock = holdings.loc[holdings['ticker'] == ticker].copy()
    if stock.empty:
        raise ValueError(f'No holdings found for ticker {ticker}')

    # Multiple rows can occur when source files split voting authority or security
    # sub-records.  Consolidate them before calculating each manager's change.
    positions = stock.pivot_table(
        index='manager',
        columns='report_date',
        values='shares',
        aggfunc='sum',
        fill_value=0.0,
    ).sort_index(axis=1)

    dates = list(positions.columns)
    filed_dates = (
        stock.groupby('report_date')['filed_date'].max()
        if 'filed_date' in stock.columns
        else pd.Series(dtype='datetime64[ns]')
    )
    rows: list[dict] = []

    for index, report_date in enumerate(dates):
        current = positions[report_date].astype(float)
        row = {
            'ticker': ticker,
            'report_date': report_date,
            'filed_date': filed_dates.get(report_date, pd.NaT),
            'total_shares': current.sum(),
            'manager_count': int(current.gt(0).sum()),
            'gross_bought_shares': float('nan'),
            'gross_sold_shares': float('nan'),
            'net_change_shares': float('nan'),
            'buy_demand_pct': float('nan'),
            'sell_demand_pct': float('nan'),
            'net_demand_pct': float('nan'),
            'opened_positions': 0,
            'closed_positions': 0,
            'increased_positions': 0,
            'decreased_positions': 0,
        }

        if index:
            previous = positions[dates[index - 1]].astype(float)
            change = current - previous
            bought = change.clip(lower=0)
            sold = -change.clip(upper=0)
            previous_total = previous.sum()

            row.update(
                gross_bought_shares=bought.sum(),
                gross_sold_shares=sold.sum(),
                net_change_shares=change.sum(),
                opened_positions=int(((previous == 0) & (current > 0)).sum()),
                closed_positions=int(((previous > 0) & (current == 0)).sum()),
                increased_positions=int(((previous > 0) & (change > 0)).sum()),
                decreased_positions=int(((current > 0) & (change < 0)).sum()),
            )
            if previous_total > 0:
                row.update(
                    buy_demand_pct=100 * bought.sum() / previous_total,
                    sell_demand_pct=100 * sold.sum() / previous_total,
                    net_demand_pct=100 * change.sum() / previous_total,
                )

        rows.append(row)

    return pd.DataFrame(rows).set_index('report_date')


def load_price_csv(path: str | Path, ticker: str) -> pd.Series:
    """Load prices from a CSV containing date/close and optionally ticker columns."""
    prices = pd.read_csv(path)
    lookup = {column.lower(): column for column in prices.columns}
    if 'date' not in lookup or 'close' not in lookup:
        raise ValueError('Price CSV must contain Date and Close columns')
    if 'ticker' in lookup:
        mask = prices[lookup['ticker']].astype(str).str.upper() == ticker.upper()
        prices = prices.loc[mask]
    dates = pd.to_datetime(prices[lookup['date']], errors='raise')
    close = pd.to_numeric(prices[lookup['close']], errors='raise')
    result = pd.Series(close.to_numpy(), index=dates, name='Close').sort_index()
    if result.empty:
        raise ValueError(f'No prices found for ticker {ticker}')
    return result[~result.index.duplicated(keep='last')]


def download_prices(ticker: str, start: pd.Timestamp, end: pd.Timestamp | None = None) -> pd.Series:
    """Download split-adjusted daily close prices using yfinance.

    ``end`` defaults to the present day so the chart shows the price up to
    today, including the price action after the most recent filing.
    """
    import yfinance as yf

    if end is None:
        end = pd.Timestamp.today()

    data = yf.download(
        ticker,
        start=(start - pd.Timedelta(days=10)).date(),
        end=(end + pd.Timedelta(days=10)).date(),
        auto_adjust=True,
        progress=False,
    )
    if data.empty:
        raise ValueError(f'No price history returned for ticker {ticker}')
    close = data['Close']
    # Newer yfinance versions return a one-column DataFrame for one ticker.
    if isinstance(close, pd.DataFrame):
        close = close.iloc[:, 0]
    close.index = pd.to_datetime(close.index).tz_localize(None)
    return close.astype(float).rename('Close')


def chart_demand_vs_price(
    metrics: pd.DataFrame,
    prices: pd.Series,
    output_path: str | Path,
    date_basis: str = 'report',
    shares_scale: str = 'absolute',
) -> Path:
    """Create a price/ownership chart and a gross buy/sell demand chart.

    ``shares_scale`` controls how reported institutional shares are drawn:
    ``'absolute'`` plots them as a line with one point per reported date on a
    twin axis, while ``'indexed'`` rebases them to 100 at the first report and
    draws them on the price axis so the ownership trend directly overlaps the
    price line.
    """
    import matplotlib.pyplot as plt
    import matplotlib.dates as mdates
    from matplotlib.ticker import FuncFormatter

    if shares_scale not in {'absolute', 'indexed'}:
        raise ValueError("shares_scale must be 'absolute' or 'indexed'")

    if date_basis not in {'report', 'filed'}:
        raise ValueError("date_basis must be 'report' or 'filed'")

    plot_metrics = metrics.reset_index()
    if date_basis == 'filed':
        if plot_metrics['filed_date'].isna().any():
            raise ValueError('filed date basis requested, but some filed_date values are missing')
        x = plot_metrics['filed_date']
        date_label = 'Public filing date'
    else:
        x = plot_metrics['report_date']
        date_label = 'Quarter-end report date'

    ticker = str(plot_metrics['ticker'].iloc[0])
    fig, (price_ax, flow_ax) = plt.subplots(2, 1, figsize=(12, 8), sharex=True, gridspec_kw={'height_ratios': [3, 2]})

    price_ax.plot(prices.index, prices.values, color='black', linewidth=1.5, label='Adjusted close')
    price_ax.set_ylabel('Adjusted close')
    price_ax.grid(alpha=0.2)

    # Mark the latest disclosure so the post-filing price action is clear.
    last_disclosure = x.iloc[-1]
    price_ax.axvline(last_disclosure, color='#777777', linestyle='--', linewidth=1)
    price_ax.annotate(
        ' last report',
        xy=(last_disclosure, 1.0),
        xycoords=('data', 'axes fraction'),
        color='#777777',
        ha='left',
        va='top',
        fontsize=9,
    )

    if shares_scale == 'indexed':
        # Rebase reported shares to 100 at the first report date and draw on the
        # price axis so the ownership trend overlays the price line directly.
        first = float(plot_metrics['total_shares'].iloc[0])
        if first <= 0:
            raise ValueError('cannot index shares: first report has no reported shares')
        indexed = plot_metrics['total_shares'] / first * 100
        price_ax.plot(
            x,
            indexed,
            color='#3366cc',
            linewidth=2,
            marker='o',
            markersize=5,
            label='Reported institutional shares (first report = 100)',
        )
        price_ax.legend(loc='best')
        price_ax.set_title(f'{ticker}: reported institutional ownership trend vs. price')
    else:
        ownership_ax = price_ax.twinx()
        ownership_ax.plot(
            x,
            plot_metrics['total_shares'],
            color='#3366cc',
            linewidth=2,
            marker='o',
            markersize=5,
            label='Reported institutional shares',
        )
        ownership_ax.set_ylabel('Reported shares', color='#3366cc')
        ownership_ax.tick_params(axis='y', labelcolor='#3366cc')
        ownership_ax.yaxis.set_major_formatter(FuncFormatter(lambda value, _: f'{value:,.0f}'))

        price_lines, price_labels = price_ax.get_legend_handles_labels()
        own_lines, own_labels = ownership_ax.get_legend_handles_labels()
        price_ax.legend(price_lines + own_lines, price_labels + own_labels, loc='best')
        price_ax.set_title(f'{ticker}: reported institutional ownership vs. price')

    width_days = 20
    flow_ax.bar(
        x,
        plot_metrics['buy_demand_pct'],
        width=width_days,
        color='#2ca02c',
        label='Gross buys',
    )
    flow_ax.bar(
        x,
        -plot_metrics['sell_demand_pct'],
        width=width_days,
        color='#d62728',
        label='Gross sells',
    )
    flow_ax.plot(
        x,
        plot_metrics['net_demand_pct'],
        color='#1f77b4',
        marker='o',
        linewidth=1.5,
        label='Net change',
    )
    flow_ax.axhline(0, color='black', linewidth=0.8)
    flow_ax.set_ylabel('% of prior reported shares')
    flow_ax.set_xlabel(date_label)
    flow_ax.grid(axis='y', alpha=0.2)
    flow_ax.legend(ncol=3, loc='best')
    flow_ax.xaxis.set_major_locator(mdates.AutoDateLocator())
    flow_ax.xaxis.set_major_formatter(mdates.ConciseDateFormatter(flow_ax.xaxis.get_major_locator()))

    fig.tight_layout()
    output = Path(output_path)
    output.parent.mkdir(parents=True, exist_ok=True)
    fig.savefig(output, dpi=160, bbox_inches='tight')
    plt.close(fig)
    return output


def analyze_tickers(
    holdings: pd.DataFrame,
    tickers: Iterable[str],
    output_dir: str | Path,
    price_csv: str | Path | None = None,
    date_basis: str = 'report',
    shares_scale: str = 'absolute',
) -> list[Path]:
    """Calculate metrics and create a CSV and PNG for every requested ticker."""
    output_dir = Path(output_dir)
    output_dir.mkdir(parents=True, exist_ok=True)
    outputs: list[Path] = []

    for ticker_value in tickers:
        ticker = ticker_value.strip().upper()
        metrics = calculate_holding_changes(holdings, ticker)
        metrics_path = output_dir / f'{ticker}_institutional_demand.csv'
        metrics.to_csv(metrics_path)

        if price_csv:
            prices = load_price_csv(price_csv, ticker)
        else:
            date_values = metrics.index
            if date_basis == 'filed':
                date_values = pd.DatetimeIndex(metrics['filed_date'].dropna())
                if date_values.empty:
                    raise ValueError(f'No filed dates available for {ticker}')
            # Extend to the present day so the chart shows price after the last filing.
            prices = download_prices(ticker, date_values.min())

        chart_path = chart_demand_vs_price(
            metrics,
            prices,
            output_dir / f'{ticker}_institutional_demand.png',
            date_basis=date_basis,
            shares_scale=shares_scale,
        )
        outputs.extend((metrics_path, chart_path))

    return outputs


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('holdings_csv', help='Normalized manager-level holdings CSV')
    parser.add_argument('tickers', nargs='+', help='One or more company tickers')
    parser.add_argument('--output', default='results', help='Output directory (default: results)')
    parser.add_argument('--price-csv', help='Optional Date/Close/Ticker price CSV; otherwise use yfinance')
    parser.add_argument(
        '--date-basis',
        choices=('report', 'filed'),
        default='report',
        help='Plot at quarter end or public filing date (default: report)',
    )
    parser.add_argument(
        '--shares-scale',
        choices=('absolute', 'indexed'),
        default='absolute',
        help='Draw reported shares as a line on a twin axis (default) or rebased to 100 and overlayed on the price axis',
    )
    return parser


def main() -> None:
    args = build_parser().parse_args()
    holdings = load_holdings(args.holdings_csv)
    outputs = analyze_tickers(
        holdings,
        args.tickers,
        args.output,
        price_csv=args.price_csv,
        date_basis=args.date_basis,
        shares_scale=args.shares_scale,
    )
    for output in outputs:
        print(output)


if __name__ == '__main__':
    main()
