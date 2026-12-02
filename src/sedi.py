"""Scrape Canadian insider transactions disclosed to SEDI.

Canadian insiders (directors, officers, 10%+ holders, promoters) must report
trades to the System for Electronic Disclosure by Insiders (SEDI) under
National Instrument 55-104 within 5 to 10 days.  That data is the mandated,
public, real-time flow signal Canada has for ownership changes; there is no
Canadian equivalent of the US 13F institutional holdings regime.

The official SEDI search site (www.sedi.ca) is protected by a Radware bot
manager that issues a CAPTCHA even to headless browsers, so this module reads
the same SEDI records through TMX Money's public GraphQL API
(``getInsiderTransactions``), whose JSON rows carry ``form: "sedi"``.
Look up a company by any of its listings (``PNG``, ``PNG.V``, ``KRKNF:US``,
or a name fragment) through ``ticker_mapping``.

Example:
    python src/sedi.py Kraken --output data/kraken_sedi_insider_trades.csv
"""

from __future__ import annotations

import argparse
from pathlib import Path

import pandas as pd
import requests

try:
    from ticker_mapping import list_cross_listings
except ImportError:  # when run from the repo root
    from src.ticker_mapping import list_cross_listings

TMX_GRAPHQL_URL = 'https://app-money.tmx.com/graphql'
TMX_HEADERS = {
    'User-Agent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36',
    'Content-Type': 'application/json',
    'Referer': 'https://www.tmxmoney.com/',
}

INSIDER_QUERY = """
query getInsiderTransactions($symbol: String!) {
  getInsiderTransactions(symbol: $symbol)
}
"""

COLUMN_MAP = {
    'transactionid': 'transaction_id',
    'filingdate': 'filing_date',
    'date': 'transaction_date',
    'datefrom': 'transaction_date_from',
    'closingdate': 'closing_date',
    'filer': 'insider',
    'insiderNumber': 'insider_number',
    'relationship': 'relationship',
    'issuernumber': 'issuer_number',
    'generalremarks': 'remarks',
    'securitydesignation': 'security_designation',
    'amounttype': 'amount_type',
    'type': 'transaction_type',
    'transactionTypeCode': 'transaction_type_code',
    'amount': 'shares',
    'pricefrom': 'price',
    'pricefromcurrency': 'currency',
    'marketvalue': 'market_value',
    'amountowned': 'shares_owned_after',
    'underlyingsecuritydesignation': 'underlying_security_designation',
    'equivalentunderlying': 'equivalent_underlying_shares',
    'form': 'form',
}

# Public market trades are the clearest insider demand signal; options grants,
# exercises, opening balances and private placements are kept separate.
MARKET_TYPES = ('Acquisition or disposition in the public market',)


def get_insider_transactions(symbol: str) -> pd.DataFrame:
    """Fetch SEDI insider transactions for one TMX instrument symbol."""
    response = requests.post(
        TMX_GRAPHQL_URL,
        headers=TMX_HEADERS,
        json={
            'operationName': 'getInsiderTransactions',
            'variables': {'symbol': symbol},
            'query': INSIDER_QUERY,
        },
        timeout=30,
    )
    response.raise_for_status()
    rows = response.json()['data']['getInsiderTransactions']
    frame = pd.DataFrame(rows).rename(columns=COLUMN_MAP)
    for date_col in ('filing_date', 'transaction_date', 'transaction_date_from', 'closing_date'):
        if date_col in frame:
            frame[date_col] = pd.to_datetime(frame[date_col], errors='coerce')
    if 'shares' in frame:
        frame['shares'] = pd.to_numeric(frame['shares'], errors='coerce')
    if 'price' in frame:
        frame['price'] = pd.to_numeric(frame['price'], errors='coerce')
    return frame


def insider_flow(transactions: pd.DataFrame, freq: str = 'QE') -> pd.DataFrame:
    """Aggregate SEDI trades into net insider demand per period.

    ``freq`` follows pandas offset aliases, e.g. ``'QE'`` for quarters or
    ``'ME'`` for months.  Only open-market acquisitions/dispositions count as
    buys and sells; option grants, exercises, opening balances and similar are
    counted under ``other_trades``.
    """
    frame = transactions.dropna(subset=['transaction_date']).copy()
    frame = frame.set_index('transaction_date')
    grid = frame.resample(freq).size().index  # every period in the range
    market = frame['transaction_type'].isin(MARKET_TYPES)
    bought = frame[market & (frame['shares'] > 0)].resample(freq)['shares'].sum().reindex(grid).fillna(0)
    sold = frame[market & (frame['shares'] < 0)].resample(freq)['shares'].sum().abs().reindex(grid).fillna(0)
    trades = frame[market & frame['shares'].ne(0)].resample(freq).size().reindex(grid).fillna(0)
    other = frame[~market].resample(freq).size().reindex(grid).fillna(0)
    return pd.DataFrame(
        {
            'insider_buys': bought,
            'insider_sells': sold,
            'insider_net': bought - sold,
            'market_trades': trades,
            'other_trades': other,
        }
    )


def chart_insider_flow(
    flow: pd.DataFrame,
    price_symbol: str,
    output: str | Path,
    start: str | None = None,
) -> Path:
    """Plot quarterly net insider purchases as bars against the share price."""
    import matplotlib.pyplot as plt
    from matplotlib.ticker import FuncFormatter

    from institutional_holdings import download_prices

    prices = download_prices(price_symbol, start or flow.index.min())
    fig, (price_ax, flow_ax) = plt.subplots(2, 1, figsize=(12, 7), sharex=True, gridspec_kw={'height_ratios': [2, 3]})
    price_ax.plot(prices.index, prices.values, color='black', linewidth=1.5, label=price_symbol)
    price_ax.set_ylabel('Adjusted close')
    price_ax.grid(alpha=0.2)
    price_ax.legend(loc='best')
    # Mark the last insider-reporting quarter so post-report price action is visible.
    price_ax.axvline(flow.index.max(), color='#777777', linestyle='--', linewidth=1)
    price_ax.annotate(
        ' last report',
        xy=(flow.index.max(), 1.0),
        xycoords=('data', 'axes fraction'),
        color='#777777',
        ha='left',
        va='top',
        fontsize=9,
    )
    price_ax.set_title(f'{price_symbol}: share price vs. SEDI quarterly net insider purchases')

    flow_ax.bar(flow.index, flow['insider_buys'], width=30, color='#2ca02c', label='Insider buys')
    flow_ax.bar(flow.index, -flow['insider_sells'], width=30, color='#d62728', label='Insider sells')
    flow_ax.plot(flow.index, flow['insider_net'], color='#1f77b4', marker='o', label='Net')
    flow_ax.axhline(0, color='black', linewidth=0.8)
    flow_ax.set_ylabel('Shares')
    flow_ax.yaxis.set_major_formatter(FuncFormatter(lambda value, _: f'{value:,.0f}'))
    flow_ax.grid(axis='y', alpha=0.2)
    flow_ax.legend(ncol=3, loc='best')

    fig.tight_layout()
    out = Path(output)
    out.parent.mkdir(parents=True, exist_ok=True)
    fig.savefig(out, dpi=160, bbox_inches='tight')
    plt.close(fig)
    return out


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('identifier', help='Company ticker or name, e.g. PNG, PNG.V, KRKNF, Kraken')
    parser.add_argument('--listing', help='Specific TMX listing to query, e.g. PNG:APH')
    parser.add_argument('--output', help='CSV output path for the raw transactions')
    parser.add_argument('--freq', default='QE', help='Aggregation frequency (default QE quarters)')
    parser.add_argument('--chart', help='Write a price-vs-insider-flow PNG to this path (uses --price-ticker)')
    parser.add_argument(
        '--price-ticker',
        help='Ticker for the price series, e.g. PNG.V or KRKNF (default: first CA listing)',
    )
    return parser


def main() -> None:
    args = build_parser().parse_args()
    listings, primary = _resolve_listings(args.identifier)
    print(listings.to_string(index=False))
    print()
    symbol = args.listing or primary
    print(f'Fetching SEDI insider transactions for {symbol}...', flush=True)

    transactions = get_insider_transactions(symbol)
    if transactions.empty:
        raise SystemExit(f'No SEDI insider transactions found for {symbol}.')
    flow = insider_flow(transactions, args.freq)

    if args.output:
        out = Path(args.output)
        out.parent.mkdir(parents=True, exist_ok=True)
        transactions.to_csv(out, index=False)
        print(f'Wrote {len(transactions)} SEDI transactions to {out}', flush=True)

    print(flow.to_string())

    if args.chart:
        price_ticker = args.price_ticker or _infer_price_ticker(symbol)
        chart = chart_insider_flow(flow, price_ticker, args.chart)
        print(f'Chart saved to {chart}', flush=True)


def _resolve_listings(identifier: str) -> tuple[pd.DataFrame, str]:
    """Resolve an identifier to its listings and the primary CA symbol."""
    listings = list_cross_listings(identifier)
    primary = listings[~listings['symbol'].str.contains(':')]
    symbol = primary.iloc[0]['symbol'] if not primary.empty else listings.iloc[0]['symbol']
    return listings, symbol


def _infer_price_ticker(symbol: str) -> str:
    """Pick a yfinance-style price ticker for a TMX symbol."""
    if symbol == 'PNG':
        return 'PNG.V'
    plain = symbol.split(':', 1)[0]
    return f'{plain}.V' if plain == symbol else plain


if __name__ == '__main__':
    main()
