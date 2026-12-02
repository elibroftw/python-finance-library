# Python Finance Library

Lots of different functions in this library. This used to be a gist, but I'll start documenting
it as a repo on github since I need version control now.

## Development

The project uses [uv](https://docs.astral.sh/uv/) for Python and dependency management.
Install the locked dependencies and run the checks with:

```sh
uv sync
uv run ruff format --check .
uv run ruff check .
uv run pytest
```

Apply formatting with `uv run ruff format .`. Ruff is configured in `pyproject.toml` to use
single-quoted strings. Add or remove dependencies with `uv add` and `uv remove`; commit the
resulting `pyproject.toml` and `uv.lock` changes.

## Institutional holdings

`institutional_holdings.py` turns manager-level holdings snapshots (typically from SEC Form
13F information tables) into quarter-over-quarter institutional demand. It computes gross
buys and gross sells, net change in shares, demand as a percentage of prior reported shares,
and how many managers opened, closed, increased, or decreased positions. It then charts the
reported ownership and buy/sell demand against the share price.

A holdings CSV has at least these columns (add `filed_date` to chart at the public filing
date instead of the quarter-end report date to avoid look-ahead):

```csv
manager,ticker,report_date,filed_date,shares
North Rock Capital,PNG.V,2025-03-31,2025-05-15,180000
```

Run it for one or more tickers:

```sh
uv run python src/institutional_holdings.py data/example_holdings.csv PNG.V ZM --output results
# chart by public filing date instead of quarter end:
uv run python src/institutional_holdings.py data/example_holdings.csv PNG.V ZM --date-basis filed
# rebase reported shares to 100 at the first report and overlay them on the price axis:
uv run python src/institutional_holdings.py data/zm_institutional_holdings.csv ZM \
    --shares-scale indexed --output results/zm_real_indexed
# use a local price CSV instead of downloading from yfinance:
uv run python src/institutional_holdings.py data/example_holdings.csv PNG.V --price-csv prices.csv
```

TSXV/Canadian symbols keep their exchange suffix for yfinance, e.g. `PNG.V`. `data/example_holdings.csv`
contains synthetic manager data so the pipeline can be exercised without real filings.

### Mapping Canadian and US listings of the same company

A company like Kraken Robotics trades on TSXV as `PNG` (Yahoo `PNG.V`) and on US OTC as `KRKNF`.
`ticker_mapping.py` resolves any of these identifiers to one company using a curated seed list
(`data/ticker_aliases.csv`) plus TMX Money's instrument search, so holdings/prices can merge
instead of being split per venue:

```sh
uv run python src/ticker_mapping.py PNG    # or KRKNF, PNG.V, PNGA:US
uv run python src/sedi.py PNG --output data/kraken_sedi_insider_trades.csv \
    --chart results/kraken_sedi_insider_flow.png --price-ticker PNG.V
```

`merge_holdings(holdings)` adds a `company` column so CA/US ticker pairs (e.g. `PNG.V` and
`KRKNF`) group under one key.

### Canadian insider disclosures (SEDI)

Canada has no equivalent of the US 13F regime: fund managers are not required to disclose
quarterly holdings.  What Canadian securities law *does* mandate is insider reporting:
National Instrument 55-104 requires directors, officers, 10%+ holders and promoters to report
trades to SEDI within 5-10 days.  `sedi.py` scrapes those filings (per-venue via TMX Money's
GraphQL feed of SEDI records; the official sedi.ca search is CAPTCHA-walled by Radware):

```sh
uv run python src/sedi.py PNG
uv run python src/sedi.py Kraken --output data/kraken_sedi_insider_trades.csv
```

### Company-level results (merging US and Canadian listings)

A company such as Kraken Robotics reports its US institutional ownership on 13F under the
US OTC ticker (`KRKNF`, CUSIP 50077N102) and its insider trades on SEDI under the Canadian
listing (`PNG`/`PNG.V`).  `company_report.py` resolves any identifier to the company and
writes one results folder combining both signals on a single price timeline:

```sh
uv run python src/company_report.py KRKNF --holdings data/krk_institutional_holdings.csv \
    --output results/kraken_robotics --price-ticker PNG.V
```

Also works with `PNG.V`, `Kraken`, or the CUSIP `50077N102`, and emits
`institutional_demand.*`, `insider_trades.csv`, `insider_flow_quarterly.csv`,
`combined_demand.csv`, and a three-panel `combined_demand.png`.

Some companies have no US 13F filers at all (e.g. Dye & Durham, TSX `DND.TO` /
US OTC `DYNDF` -- pink-sheet, so not 13F-reportable).  In that case run without
`--holdings`; the report documents the absence and still produces the SEDI
insider analysis with a two-panel chart:

```sh
uv run python src/company_report.py DND.TO --output results/dye_and_durham --price-ticker DND.TO
```

### Getting real holdings from SEC 13F filings

`sec_13f.py` pulls real manager-level holdings from SEC EDGAR for US-listed stocks and writes
the same normalized CSV. It searches 13F info tables for a CUSIP, fetches each manager's
position, and saves to a cache that resumes if interrupted:

```sh
# ZM = Zoom Video Communications (CUSIP 98980L101)
uv run python src/sec_13f.py 98980L101 ZM --start 2024-12-31 --end 2025-06-30 \
    --max-managers 150 --output data/zm_institutional_holdings.csv

uv run python src/institutional_holdings.py data/zm_institutional_holdings.csv ZM --output results
```

Data source caveats: Form 13F only covers US securities held by US institutional managers, so
it will not cover a Canadian-only TSXV listing such as PNG.V; Canadian institutional ownership
requires a different source (e.g. SEDI). 13F filings are quarterly, may be filed up to 45 days
late, and do not report short positions.

## Equities

investing.py

### get_ticker_info(query: str, round_values=True)

WARNING: function has not been tested for over a year

Use the Wall Street Journal API to get the latest stock information on either
a ticker or a search query (for example Tesla would result in information on TSLA).
This is useful for integrating in a user side application. For example, my now archived Discord bot
was using this function to make rich embeds.

```py
# return for IBM (example from February 2021)
{'annualized_dividend': 6.52,
'api_url': 'https://www.wsj.com/market-data/quotes/IBM?id={"ticker":"IBM","countryCode":"US","path":"IBM"}&type=quotes_chart',
'change': -0.15,
'change_percent': -0.12,
'close_price': 120.71,
'dividend_yield': 5.40,
'eps_ttm': 6.24,
'pe': 19.34,
'extended_hours': True,
'last_dividend': 1.63,
'latest_change': -0.01,
'latest_change_percent': -0.01,
'name': 'International Business Machines Corp.',
'previous_close_price': 120.86,
'price': 120.7,
'source': 'https://www.marketwatch.com/investing/stock/IBM?countrycode=US',
'symbol': 'IBM',
'timestamp': datetime.datetime(2021, 2, 23, 19, 59, 49, 906000, tzinfo=<StaticTzInfo 'GMT'>),
'volume': 4531464}
```

### get_tickers(category) -> dict

24 hour memory cached function that returns tickers for a category specified.
Categories are usually index names such as S&P 500, NASDAQ. Industry values
would be accepted in an ideal world, however there wasn't any time to implement such
smartness. NASDAQ-100 is not supported, but can be calculated using other functions.

Returns a dictionary of ticker to symbol and corresponding corporation name.

```py
{'MMM': {'symbol': 'MMM', 'name': '3M'}, ... }
```

### get_data

```py
get_data(tickers: list | dict | Iterator, start_date=None, end_date=None, period='3mo', group_by='ticker', interval='1d', show_progress=True, threads: int | bool = 3)
```

This helper gets the raw data for a collection of tickers. The raw data
for a ticker is its starting and closing prices.

### parse_data

```py
parse_data(_data=None, tickers: list | dict | Iterator | None = None, market='ALL', sort_key=lambda x: x['percent_change'], of='day', start_date: date | None = None, end_date: date | None = None, sort_dec=True)
```

This helper gets the processed data for a collection of tickers. The processing happens in `parse_info`.

```py
{'ticker': ticker, 'start_price': round(start_price, 3), 'end_price': round(end_price, 3), 'change': round(change, 3), 'percent_change': percent_change, 'open_volume': start_volume, 'close_volume': end_volume}
```

- Average volume is incorrect
- Beta is missing
- Variation is also missing
- Assumes user will remember start and end date

### pretty_info(ticker_info)

You usually run this function on a collection of infos from the previous function when you
want information to be human readable.

The argument is one of the info dictionaries created from `parse_info` and the output is

```py
{
    'Ticker': ticker_info['ticker'],
    'Change %': round(ticker_info['percent_change'] * 100, 3),
    'First Price': ticker_info['start_price'],
    'Last Price': ticker_info['end_price'],
    'Change': ticker_info['change'],
    'Position': ticker_info.get('position', 0),
}
```

It was created to help me rebalance a portfolio based on a criteria.
It's very lack luster and would benefit from a `ignore_keys` argument.

### Other Comments

- options related functions need to be looked over
- not going to be maintained as much

## Time Value of Money

tvm.py

## Cryptocurrency

mining_profitability.py

### xmr_mining

User facing function. Prints the following. Note probably broken since not using coingecko API.

```txt
Revenue (per hr): X XMR (US$Y)
Cost (per hr):    $Z
Profit (per hr):  $W
```
