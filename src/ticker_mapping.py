"""Map Canadian-listed and US-listed tickers of the same company.

Many Canadian companies trade on multiple venues: on a Canadian exchange
(TSX, TSXV, NEO, CSE) and on a US venue (NYSE/Nasdaq for big caps, OTC for
most others).  For example Kraken Robotics trades on TSXV as ``PNG`` (Yahoo:
``PNG.V``) and on US OTC as ``KRKNF``.  This module resolves any of those
identifiers to a single company so holdings, prices, and SEDI insider data can
be merged instead of being split per listing.

Lookup order:
1. ``data/ticker_aliases.csv`` (curated; seed rows included)
2. TMX Money's instrument search (matches by name across venues)

Example:
    python src/ticker_mapping.py PNG       # -> all listings of Kraken Robotics
    python src/ticker_mapping.py KRKNF     # -> same company, US listing
"""

from __future__ import annotations

import argparse
import re
from pathlib import Path

import pandas as pd
import requests

TMX_GRAPHQL_URL = 'https://app-money.tmx.com/graphql'
TMX_HEADERS = {
    'User-Agent': 'Mozilla/5.0',
    'Content-Type': 'application/json',
    'Referer': 'https://www.tmxmoney.com/',
}
DEFAULT_ALIASES = Path(__file__).resolve().parent.parent / 'data' / 'ticker_aliases.csv'

SEARCH_QUERY = """
query searchInstruments($keywords: String) {
  searchInstruments(keywords: $keywords) {
    symbol
    name
    exchange
    __typename
  }
}
"""

CUSIP_RE = re.compile(r'^\d[A-Z0-9]{8}$')

# Map TMX venue codes to broad market categories.
VENUE_MARKET: dict[str, str] = {
    'TSX': 'CA-TSX',
    'TSXV': 'CA-TSXV',
    'TSXVC': 'CA-TSXV',
    'ALPHA': 'CA-NEO',
    'NEO': 'CA-NEO',
    'CSE': 'CA-CSE',
    'LQN': 'CA-LT',
    'OTCQB': 'US-OTC',
    'OTO': 'US-OTC',
    'OTCMKTS': 'US-OTC',
    'NASDAQ': 'US-NASDAQ',
    'NYSE': 'US-NYSE',
    'AMEX': 'US-AMEX',
}


def tmx_search(keywords: str) -> pd.DataFrame:
    """Search TMX Money instruments by name or symbol fragment."""
    response = requests.post(
        TMX_GRAPHQL_URL,
        headers=TMX_HEADERS,
        json={'operationName': 'searchInstruments', 'variables': {'keywords': keywords}, 'query': SEARCH_QUERY},
        timeout=30,
    )
    response.raise_for_status()
    rows = response.json()['data']['searchInstruments']
    return pd.DataFrame(rows)


def load_aliases(path: str | Path = DEFAULT_ALIASES) -> dict[str, tuple[str, str]]:
    """Load ``identifier -> (company, market)`` pairs from the seed CSV.

    Identifiers include market tickers (``PNG.V``, ``KRKNF``) and, when present,
    the CUSIP (``50077N102``) so a 13F CUSIP resolves to the same company.
    """
    table = pd.read_csv(path, dtype={'cusip': str})
    result: dict[str, tuple[str, str]] = {}
    for ticker, company, market, cusip in table[['ticker', 'company', 'market', 'cusip']].itertuples(index=False):
        result[str(ticker).strip().upper()] = (str(company).strip(), str(market).strip())
        cusip = str(cusip or '').strip().upper()
        if cusip and cusip != 'NAN':
            result[cusip] = (str(company).strip(), str(market).strip())
    return result


def list_cross_listings(identifier: str, use_network: bool = True) -> pd.DataFrame:
    """Return every venue listing that belongs to the same company as ``identifier``.

    ``identifier`` may be any known ticker (``PNG.V``, ``KRKNF``, ``KRKNF:US``)
    or a company name fragment (``Kraken Robotics``).
    """
    identifier = identifier.strip().upper()
    aliases = load_aliases()

    company = None
    if identifier in aliases:
        company = aliases[identifier][0]
    elif identifier.rstrip('.V') in aliases:  # PNG.V -> PNG for lookup
        company = aliases[identifier.rstrip('.V')][0]

    frames = []
    if company is not None:
        seed = {
            ticker: entry for ticker, entry in aliases.items() if entry[0] == company and not CUSIP_RE.match(ticker)
        }
        frames.append(
            pd.DataFrame(
                [{'symbol': ticker, 'company': company, 'market': market} for ticker, (_, market) in seed.items()]
            )
        )
    if use_network:
        results = tmx_search(identifier) if company is None else tmx_search(company)
        if not results.empty:
            if company is None:
                names = results['name'].str.upper().value_counts()
                if len(names) == 1:
                    company = names.index[0]
                else:
                    # Prefer the group whose name contains the identifier text.
                    match = results[results['name'].str.upper().str.contains(identifier)]
                    if match.empty:
                        match = results
                    company = match.iloc[0]['name'].upper()
            results = results.assign(company=company).rename(columns={'name': 'listing_name'})
            results['market'] = results['exchange'].map(VENUE_MARKET).fillna(results['exchange'])
            frames.append(results[['symbol', 'company', 'market', 'listing_name', 'exchange']])

    if not frames:
        raise ValueError(f'Could not resolve {identifier!r} to a company; try a company name.')
    merged = pd.concat(frames, ignore_index=True).drop_duplicates(subset=['symbol', 'market'])
    return merged.sort_values('market').reset_index(drop=True)


def merge_holdings(holdings: pd.DataFrame, ticker_col: str = 'ticker', add_prefix: bool = True) -> pd.DataFrame:
    """Add a ``company`` column so CA and US tickers of one company unify.

    Without the aliases file every US/CA pair of tickers stays separate; with
    it, rows for ``PNG.V`` and ``KRKNF`` (Kraken Robotics) get the same company
    key.  Optionally re-key ``ticker`` to ``COMPANY:TICKER`` to keep the venue
    visible while making grouping unambiguous.
    """
    aliases = load_aliases()
    result = holdings.copy()
    companies = (
        result[ticker_col]
        .astype(str)
        .str.strip()
        .str.upper()
        .map(lambda ticker: aliases.get(ticker, aliases.get(ticker.rstrip('.V'), (None, None)))[0])
    )
    result['company'] = companies
    if add_prefix:
        result[ticker_col] = result['company'] + ':' + result[ticker_col]
    return result


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('identifier', help='Ticker (PNG.V, KRKNF) or company name fragment')
    return parser


def main() -> None:
    args = build_parser().parse_args()
    print(list_cross_listings(args.identifier).to_string(index=False))


if __name__ == '__main__':
    main()
