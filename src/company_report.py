"""Company-level results: merge US 13F institutional demand and CA SEDI insider flow.

Some companies trade on both sides of the border, e.g. Kraken Robotics on TSXV
as ``PNG`` (Yahoo ``PNG.V``) and on US OTC as ``KRKNF``, or Dye & Durham on TSX
as ``DND`` (Yahoo ``DND.TO``) and on US OTC as ``DYNDF``.  US Form 13F reports
institutional ownership under the US listing (when managers choose to file it),
and Canada's SEDI reports insider trades under the Canadian listing.  This
module resolves any identifier to the company and writes one merged results
folder:

- institutional demand from the 13F holdings CSV (``sec_13f.py`` output), when
  one exists -- some companies have no 13F filers at all, documented as such,
- insider flow from SEDI (``sedi.py``),
- a single price series and a combined chart for the whole company.

Example:
    uv run python src/company_report.py KRKNF --holdings data/krk_institutional_holdings.csv \\
        --output results/kraken_robotics --price-ticker PNG.V

    # company with no US 13F filers (e.g. Dye & Durham): insider-focused report
    uv run python src/company_report.py DND.TO --output results/dye_and_durham
"""

from __future__ import annotations

import argparse
from pathlib import Path

import matplotlib.dates as mdates
import matplotlib.pyplot as plt
import pandas as pd
from matplotlib.ticker import FuncFormatter

try:
    from institutional_holdings import calculate_holding_changes, chart_demand_vs_price, download_prices
    from sedi import chart_insider_flow, get_insider_transactions, insider_flow
    from ticker_mapping import list_cross_listings
except ImportError:  # when run from the repo root
    from src.institutional_holdings import calculate_holding_changes, chart_demand_vs_price, download_prices
    from src.sedi import chart_insider_flow, get_insider_transactions, insider_flow
    from src.ticker_mapping import list_cross_listings


def _pick_symbols(identifier: str) -> tuple[str, str, str | None, str]:
    """Resolve an identifier to (company, CA symbol, US symbol, CA market)."""
    listings = list_cross_listings(identifier)
    company = str(listings['company'].iloc[0]).title()
    primary = listings[~listings['symbol'].str.contains(':')]
    ca = primary.iloc[0]['symbol'] if not primary.empty else listings.iloc[0]['symbol']
    ca_market = primary.iloc[0]['market'] if not primary.empty else str(listings.iloc[0]['market'])
    us = listings[listings['market'].str.startswith('US-')]
    us_symbol = us.iloc[0]['symbol'] if not us.empty else None
    return company, ca, us_symbol, ca_market


def _yahoo_ticker(ca_symbol: str, us_symbol: str | None, ca_market: str, requested: str | None) -> str:
    """Turn a TMX symbol into a yfinance ticker, preferring the Canadian listing."""
    if requested:
        return requested
    suffix = '.TO' if ca_market == 'CA-TSX' else '.V'
    if ca_symbol and not ca_symbol.upper().endswith(('.V', '.TO', '.CN')):
        return f'{ca_symbol}{suffix}'
    return ca_symbol if us_symbol is None else (ca_symbol or us_symbol)


def _merged_table(metrics: pd.DataFrame | None, prices: pd.Series, flow: pd.DataFrame) -> pd.DataFrame:
    """Join quarterly institutional metrics, insider flow, and price."""
    rows = []
    if metrics is None:
        for dt, f in flow.iterrows():
            asof = prices.asof(dt) if any(prices.index <= dt) else prices.iloc[0]
            rows.append(
                {
                    'report_date': dt.date(),
                    'institutional_shares': float('nan'),
                    'insider_buys': f['insider_buys'],
                    'insider_sells': f['insider_sells'],
                    'insider_net': f['insider_net'],
                    'price': asof,
                }
            )
        return pd.DataFrame(rows)

    for dt, m in metrics.iterrows():
        asof = prices.asof(dt) if any(prices.index <= dt) else prices.iloc[0]
        f = flow.loc[dt] if dt in flow.index else None
        rows.append(
            {
                'report_date': dt.date(),
                'institutional_shares': round(m['total_shares']),
                'institutional_buy_pct': m['buy_demand_pct'],
                'institutional_sell_pct': m['sell_demand_pct'],
                'institutional_net_pct': m['net_demand_pct'],
                'insider_buys': f['insider_buys'] if f is not None else float('nan'),
                'insider_sells': f['insider_sells'] if f is not None else float('nan'),
                'insider_net': f['insider_net'] if f is not None else float('nan'),
                'price': asof,
            }
        )
    return pd.DataFrame(rows)


def _chart_combined(
    metrics: pd.DataFrame | None,
    prices: pd.Series,
    flow: pd.DataFrame,
    title: str,
    output: str | Path,
) -> Path:
    """One chart per company: price, optional institutional demand, insider flow."""
    if metrics is None:
        fig, (price_ax, ins_ax) = plt.subplots(
            2, 1, figsize=(12, 8), sharex=True, gridspec_kw={'height_ratios': [3, 2]}
        )
        price_ax.plot(prices.index, prices.values, color='black', linewidth=1.5, label='Adjusted close')
        price_ax.set_ylabel('Price')
        price_ax.grid(alpha=0.2)
        price_ax.legend(loc='best')
        _mark_last_report(price_ax, flow.index.max())
        price_ax.set_title(f'{title}: price + SEDI insider flow (no US 13F filers)')
        _plot_insider_panel(ins_ax, flow)
        ins_ax.set_xlabel('Quarter end')
        fig.tight_layout()
        out = Path(output)
        out.parent.mkdir(parents=True, exist_ok=True)
        fig.savefig(out, dpi=160, bbox_inches='tight')
        plt.close(fig)
        return out

    x = metrics.index
    fig, (price_ax, inst_ax, ins_ax) = plt.subplots(
        3, 1, figsize=(12, 10), sharex=True, gridspec_kw={'height_ratios': [3, 2, 2]}
    )
    price_ax.plot(prices.index, prices.values, color='black', linewidth=1.5, label='Adjusted close')
    price_ax.set_ylabel('Price')
    price_ax.grid(alpha=0.2)

    first = float(metrics['total_shares'].iloc[0])
    if first > 0:
        indexed = metrics['total_shares'] / first * 100
        price_ax.plot(
            x,
            indexed,
            color='#3366cc',
            linewidth=2,
            marker='o',
            markersize=4,
            label='13F institutional shares (first report = 100)',
        )
    price_ax.legend(loc='best')
    _mark_last_report(price_ax, x[-1])
    price_ax.set_title(f'{title}: price + institutional demand + insider flow')

    inst_ax.bar(x, metrics['buy_demand_pct'], width=25, color='#2ca02c', label='13F gross buys')
    inst_ax.bar(x, -metrics['sell_demand_pct'], width=25, color='#d62728', label='13F gross sells')
    inst_ax.plot(x, metrics['net_demand_pct'], color='#1f77b4', marker='o', label='13F net')
    inst_ax.axhline(0, color='black', linewidth=0.8)
    inst_ax.set_ylabel('% of prior 13F shares')
    inst_ax.grid(axis='y', alpha=0.2)
    inst_ax.legend(ncol=3, loc='best')

    _plot_insider_panel(ins_ax, flow)
    ins_ax.set_xlabel('Quarter end')

    fig.tight_layout()
    out = Path(output)
    out.parent.mkdir(parents=True, exist_ok=True)
    fig.savefig(out, dpi=160, bbox_inches='tight')
    plt.close(fig)
    return out


def _mark_last_report(ax, last_date) -> None:
    """Dashed vertical marker separating reported quarters from post-report price."""
    ax.axvline(last_date, color='#777777', linestyle='--', linewidth=1)
    ax.annotate(
        ' last report',
        xy=(last_date, 1.0),
        xycoords=('data', 'axes fraction'),
        color='#777777',
        ha='left',
        va='top',
        fontsize=9,
    )


def _plot_insider_panel(ax, flow: pd.DataFrame) -> None:
    ax.bar(flow.index, flow['insider_buys'], width=30, color='#2ca02c', label='SEDI insider buys')
    ax.bar(flow.index, -flow['insider_sells'], width=30, color='#d62728', label='SEDI insider sells')
    ax.plot(flow.index, flow['insider_net'], color='#1f77b4', marker='o', label='SEDI net')
    ax.axhline(0, color='black', linewidth=0.8)
    ax.set_ylabel('Insider shares')
    ax.yaxis.set_major_formatter(FuncFormatter(lambda value, _: f'{value:,.0f}'))
    ax.grid(axis='y', alpha=0.2)
    ax.legend(ncol=3, loc='best')
    ax.xaxis.set_major_locator(mdates.AutoDateLocator())
    ax.xaxis.set_major_formatter(mdates.ConciseDateFormatter(ax.xaxis.get_major_locator()))


def build_company_report(
    identifier: str,
    output_dir: str | Path,
    institutional_csv: str | Path | None = None,
    price_ticker: str | None = None,
) -> dict:
    """Combine 13F institutional demand and SEDI insider flow for one company."""
    company, ca_symbol, us_symbol, ca_market = _pick_symbols(identifier)
    out = Path(output_dir)
    out.mkdir(parents=True, exist_ok=True)
    yahoo_ticker = _yahoo_ticker(ca_symbol, us_symbol, ca_market, price_ticker)
    label = f'{company} ({ca_symbol}/{us_symbol})'

    # 1. Institutional demand -- only when real 13F data exists.
    metrics = None
    if institutional_csv:
        holdings = pd.read_csv(institutional_csv, parse_dates=['report_date', 'filed_date'])
        if holdings.empty or 'ticker' not in holdings:
            print(f'NOTE: no usable 13F holdings in {institutional_csv}; skipping institutional panel.')
        else:
            inst_ticker = str(holdings['ticker'].iloc[0]).upper()
            metrics = calculate_holding_changes(holdings, inst_ticker)
            metrics.to_csv(out / 'institutional_demand.csv')
            chart_metrics = metrics.copy()
            chart_metrics['ticker'] = label
    else:
        print('NOTE: no 13F holdings CSV supplied; institutional panel will be omitted.')

    # 2. Insider flow (real SEDI, fetched live for the Canadian listing).
    trades = get_insider_transactions(ca_symbol)
    flow = insider_flow(trades, 'QE')
    trades.to_csv(out / 'insider_trades.csv', index=False)
    flow.reset_index().to_csv(out / 'insider_flow_quarterly.csv', index=False)

    # 3. One price series for the whole company.
    start = metrics.index.min() if metrics is not None else flow.index.min()
    # Extend price to the present so post-report action is visible on every panel.
    prices = download_prices(yahoo_ticker, start)

    # 4. Charts and the merged table.
    if metrics is not None:
        chart_demand_vs_price(chart_metrics, prices, out / 'institutional_demand.png')
    chart_insider_flow(flow, yahoo_ticker, out / 'insider_flow.png')
    combined = _merged_table(metrics, prices, flow)
    combined.to_csv(out / 'combined_demand.csv', index=False)
    chart_path = _chart_combined(metrics, prices, flow, label, out / 'combined_demand.png')

    return {
        'company': company,
        'ca_symbol': ca_symbol,
        'us_symbol': us_symbol,
        'price_ticker': yahoo_ticker,
        'metrics': metrics,
        'flow': flow,
        'combined': combined,
        'output_dir': out,
        'chart': chart_path,
    }


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('identifier', help='Any company identifier: KRKNF, PNG.V, DND.TO, Kraken, 50077N102')
    parser.add_argument('--holdings', help='13F holdings CSV from sec_13f.py (omit if none exist)')
    parser.add_argument('--output', required=True, help='Output directory (one per company)')
    parser.add_argument('--price-ticker', help='yfinance ticker for the price line (default: Canadian listing)')
    return parser


def main() -> None:
    args = build_parser().parse_args()
    build_company_report(args.identifier, args.output, args.holdings, args.price_ticker)


if __name__ == '__main__':
    main()
