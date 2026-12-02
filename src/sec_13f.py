"""Fetch real institutional holdings from SEC Form 13F filings via EDGAR.

This module turns SEC EDGAR 13F data into the normalized
``manager, ticker, report_date, filed_date, shares`` CSV consumed by
``institutional_holdings.py``.  It is US-only: Form 13F covers US securities
held by US institutional managers, so Canadian-only listings (e.g. TSXV
companies such as PNG.V) are not covered and will not be found here.

Example:
    python src/sec_13f.py 98980L101 ZM --start 2024-12-31 --end 2025-06-30
        --max-managers 150 --output data/zm_institutional_holdings.csv

Rate limits: the SEC's EDGAR fair-access policy asks for no more than 10
requests per second, so the fetcher deliberately throttles.  Fetched rows are
appended to ``<output>.partial.csv`` so an interrupted run resumes instead of
restarting.
"""

from __future__ import annotations

import argparse
import re
import time
from pathlib import Path

import pandas as pd
import requests
from lxml import etree

EDGAR_SEARCH_URL = 'https://efts.sec.gov/LATEST/search-index'


class _EDGARSearchLimit(Exception):
    """Raised when EDGAR's full-text search hits its deep-pagination cap."""


EDGAR_ARCHIVES_URL = 'https://www.sec.gov/Archives/edgar/data'
USER_AGENT = 'python-finance-library research (contact: user@example.com)'
HEADERS = {'User-Agent': USER_AGENT}
REQUEST_DELAY = 0.2  # seconds between EDGAR requests (<= 10 req/s policy)


def _search_13f_filings(cusip: str, start_file_date: str, end_file_date: str):
    """Yield 13F filing hits from the EDGAR full-text search API.

    Searches the full text of 13F-HR filings for the CUSIP within a filing-date
    window.  The API caps a query at 100 hits and paginates with ``from``;
    passing more than one value to ``forms`` is silently ignored, so only
    ``13F-HR`` is requested (amendments are not covered by this search).
    """
    params = {
        'q': f'"{cusip}"',
        'forms': '13F-HR',
        'dateRange': 'custom',
        'startdt': start_file_date,
        'enddt': end_file_date,
    }
    offset = 0
    try:
        while True:
            hits = _search_page_hits(params, offset)
            for hit in hits:
                yield hit['_source']
            if len(hits) < 100:
                break
            offset += 100
            time.sleep(REQUEST_DELAY)
    except _EDGARSearchLimit:
        print('...stopping search: reached EDGAR deep-pagination limit for this window', flush=True)


def _search_page_hits(params: dict, offset: int) -> list[dict]:
    """Fetch one search page, retrying transient EDGAR 5xx / malformed errors."""
    for attempt in range(4):
        response = requests.get(EDGAR_SEARCH_URL, params={**params, 'from': offset}, headers=HEADERS, timeout=60)
        if response.status_code >= 500:
            time.sleep(2 * (attempt + 1))
            continue
        response.raise_for_status()
        data = response.json()
        if isinstance(data, dict) and 'hits' in data:
            return data['hits']['hits']
        time.sleep(2 * (attempt + 1))
    raise _EDGARSearchLimit('EDGAR search deep-pagination limit reached')


def _quarter_windows(start: pd.Timestamp, end: pd.Timestamp) -> list[tuple[pd.Timestamp, pd.Timestamp]]:
    """Split a report-period range into one sub-window per quarter.

    Very widely-held names (e.g. GOOGL) generate more than the EDGAR full-text
    API's ~10k deep-pagination limit in a single window, which returns HTTP 500.
    Querying one quarter at a time keeps each request far below that limit.
    """
    windows = []
    cursor = start
    while cursor <= end:
        quarter_end = min(cursor + pd.offsets.QuarterEnd(0), end)
        windows.append((cursor, quarter_end))
        cursor = quarter_end + pd.Timedelta(days=1)
    return windows


def _fetch_document(cik_plain: str, accession: str, filename: str) -> str | None:
    response = requests.get(f'{EDGAR_ARCHIVES_URL}/{cik_plain}/{accession}/{filename}', headers=HEADERS, timeout=30)
    return response.text if response.status_code == 200 else None


def _info_table_document(cik_plain: str, accession: str) -> str | tuple[str, str]:
    """Return the XML text of the filing's information table.

    The table usually lives in its own XML document; older filings embed it in
    the primary document.
    """
    index = requests.get(f'{EDGAR_ARCHIVES_URL}/{cik_plain}/{accession}/index.json', headers=HEADERS, timeout=30)
    if index.status_code != 200:
        return ''
    names = [item['name'] for item in index.json()['directory']['item']]
    infotable = next((name for name in names if 'infotable' in name.lower()), None)
    if infotable is not None:
        text = _fetch_document(cik_plain, accession, infotable)
        if text:
            return text
    primary = next(
        (name for name in names if name.lower().endswith('.xml') and 'index' not in name.lower()),
        None,
    )
    if primary is not None:
        text = _fetch_document(cik_plain, accession, primary)
        return text or ''
    return ''


def fetch_shares_for_cusip(cik_plain: str, accession: str, cusip: str) -> float | None:
    """Return total shares of ``cusip`` held per the filing's info table."""
    cusip = cusip.upper()
    try:
        text = _info_table_document(cik_plain, accession)
        if not text:
            return None
        table = etree.fromstring(text.encode())
    except (etree.XMLSyntaxError, ValueError):
        return None

    total = 0.0
    for row in table.xpath('.//*[local-name()="infoTable"]'):
        match = row.xpath('.//*[local-name()="cusip"]/text()')
        if not match or match[0].strip().upper() != cusip:
            continue
        amounts = row.xpath('.//*[local-name()="sshPrnamt"]/text()')
        if amounts:
            total += float(re.sub(r'[^\d.]', '', amounts[0]).replace(',', ''))
    return total or None


def build_holdings_csv(
    cusip: str,
    ticker: str,
    start_period: str,
    end_period: str,
    max_managers: int,
    output: str | Path,
) -> Path:
    """Query EDGAR and write normalized manager-level holdings to a CSV.

    Rows are appended to ``<output>.partial.csv`` as they are fetched so an
    interrupted run (EDGAR is slow) can simply be re-invoked to resume.
    """
    cusip = cusip.strip().upper()
    ticker = ticker.strip().upper()
    start = pd.Timestamp(start_period)
    end = pd.Timestamp(end_period)
    search_windows = _quarter_windows(start, end)  # keep each query under EDGAR depth limits
    out = Path(output)
    partial = Path(str(out) + '.partial.csv')

    cached: dict[str, dict] = {}
    if partial.exists():
        prior = pd.read_csv(partial, dtype={'adsh': str})
        cached = {str(row.adsh): row.to_dict() for row in prior.itertuples()}
        print(f'Resuming: {len(cached)} positions already cached', flush=True)

    if not cached:
        print(
            f'Searching EDGAR for 13F filings mentioning CUSIP {cusip} '
            f'across {len(search_windows)} report-quarter windows...',
            flush=True,
        )
        hits = []
        for quarter_start, quarter_end in search_windows:
            fs = (quarter_start - pd.Timedelta(days=60)).strftime('%Y-%m-%d')
            fe = (quarter_end + pd.Timedelta(days=75)).strftime('%Y-%m-%d')
            hits.extend(list(_search_13f_filings(cusip, fs, fe)))
        print(f'{len(hits)} filing hits', flush=True)

        rows: list[dict] = []
        seen: set[tuple[str, str]] = set()
        for hit in hits:
            period = hit.get('period_ending')
            form = hit.get('form')
            if not period or form not in {'13F-HR', '13F-HR/A'}:
                continue
            if not (start <= pd.Timestamp(period) <= end):
                continue
            key = (hit['ciks'][0], period)
            if key in seen:
                continue  # prefer the first hit for a manager-quarter
            seen.add(key)
            rows.append(
                {
                    'manager': re.sub(r'\s*\(CIK \d+\)$', '', hit['display_names'][0]),
                    'manager_cik': hit['ciks'][0],
                    'report_date': period,
                    'filed_date': hit['file_date'],
                    'adsh': hit['adsh'],
                }
            )

        rows.sort(key=lambda row: row['manager_cik'])
        distinct = sorted({row['manager_cik'] for row in rows})
        print(
            f'{len(rows)} manager-quarters across {len(distinct)} distinct managers; '
            f'fetching the first {max_managers} managers',
            flush=True,
        )
    else:
        rows = []
        distinct = []

    chosen = set(distinct[:max_managers]) if distinct else set()
    if not chosen and rows:
        raise SystemExit('Nothing to fetch; drop <output>.partial.csv to restart the search.')

    records: dict[str, dict] = dict(cached)
    progress = 0
    for row in rows:
        if row['manager_cik'] not in chosen:
            continue
        adsh = row['adsh']
        if adsh in records:
            continue
        cik_plain = row['manager_cik'].lstrip('0')
        shares = fetch_shares_for_cusip(cik_plain, adsh.replace('-', ''), cusip)
        time.sleep(REQUEST_DELAY)
        if shares is None:
            continue  # matched in text but not in the info table
        record = {
            'manager': row['manager'],
            'ticker': ticker,
            'report_date': row['report_date'],
            'filed_date': row['filed_date'],
            'shares': shares,
        }
        records[adsh] = record
        progress += 1
        header = not partial.exists()
        pd.DataFrame([record]).to_csv(partial, mode='a', header=header, index=False)
        if progress % 10 == 0:
            print(
                f'...fetched {progress}/{sum(1 for r in rows if r["adsh"] not in records and r["manager_cik"] in chosen) + progress} positions',
                flush=True,
            )

    if not records:
        raise SystemExit('No holdings found; check the CUSIP and date window.')

    result = pd.DataFrame(list(records.values()))
    result = result.sort_values(['manager', 'report_date', 'filed_date']).reset_index(drop=True)
    out.parent.mkdir(parents=True, exist_ok=True)
    result.to_csv(out, index=False)
    partial.unlink(missing_ok=True)
    print(f'Wrote {len(result)} real 13F holdings rows to {out}', flush=True)
    return out


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('cusip', help='CUSIP of the security, e.g. 98980L101 for ZM')
    parser.add_argument('ticker', help='Ticker to store in the output CSV')
    parser.add_argument('--start', default='2024-12-31', help='Earliest report period (default 2024-12-31)')
    parser.add_argument('--end', default='2025-06-30', help='Latest report period (default 2025-06-30)')
    parser.add_argument('--max-managers', type=int, default=150, help='Cap on distinct managers fetched')
    parser.add_argument('--output', default='data/holdings.csv', help='Output CSV path')
    return parser


def main() -> None:
    args = build_parser().parse_args()
    build_holdings_csv(args.cusip, args.ticker, args.start, args.end, args.max_managers, args.output)


if __name__ == '__main__':
    main()
