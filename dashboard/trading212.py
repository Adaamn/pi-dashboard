import html
import os
import re
import time
from datetime import timedelta

import requests
import yfinance as yf

from .config import BASE_DIR, STATE_DIR
from .util import (
    BROWSER_HEADERS, SourceError, log, now_local, parse_iso, read_json,
    today_local, write_json_atomic,
)


API_PREFIX = '/api/v0'
API_BASE = 'https://live.trading212.com' + API_PREFIX

SNAPSHOT_FILE = os.path.join(STATE_DIR, 't212_midnight.json')
SECTOR_CACHE_FILE = os.path.join(STATE_DIR, 't212_sector_cache.json')
INSTRUMENTS_CACHE_FILE = os.path.join(STATE_DIR, 't212_instruments_cache.json')

INSTRUMENTS_MAX_AGE = timedelta(hours=24)
INSTRUMENT_FIELDS = ('name', 'shortName', 'isin', 'type')
SECTOR_MISS_RETRY = timedelta(hours=24)
SECTOR_LOOKUP_BUDGET_SECONDS = 30
DIVIDENDS_PAGE_LIMIT = 50
DIVIDENDS_MAX_PAGES = 10

ETF_LABEL = 'ETF / fondy'
UNCLASSIFIED_LABEL = 'Nezařazeno'

T212_EXCHANGE_YAHOO = {
    'US': '', 'UK': '.L', 'GB': '.L', 'LSE': '.L', 'DE': '.DE', 'NL': '.AS',
    'FR': '.PA', 'IT': '.MI', 'ES': '.MC', 'BE': '.BR', 'PT': '.LS',
    'IE': '.IR', 'CH': '.SW', 'AT': '.VI', 'SE': '.ST', 'NO': '.OL',
    'DK': '.CO', 'FI': '.HE', 'PL': '.WA', 'CZ': '.PR', 'AU': '.AX',
    'CA': '.TO', 'JP': '.T', 'HK': '.HK', 'SG': '.SI',
}


NAME_STOPWORDS = {
    'inc', 'corp', 'corporation', 'ltd', 'limited', 'plc', 'sa', 'ag', 'nv',
    'se', 'class', 'ordinary', 'shs', 'shares', 'share', 'stock', 'common',
    'the', 'co', 'company', 'holdings', 'holding', 'group', 'adr', 'ads',
}


ETF_TYPES = {
    'ETF', 'ETFS', 'ETC', 'ETN', 'FUND', 'FUNDS', 'MUTUALFUND',
    'MUTUAL_FUND', 'INVESTMENTTRUST', 'INVESTMENT_TRUST',
}


SECTOR_NAMES = {
    'Technology': 'Technologie',
    'Communication Services': 'Komunikace',
    'Consumer Cyclical': 'Spotřební zboží',
    'Consumer Defensive': 'Základní spotřeba',
    'Healthcare': 'Zdravotnictví',
    'Financial Services': 'Finance',
    'Financial': 'Finance',
    'Industrials': 'Průmysl',
    'Industrial': 'Průmysl',
    'Basic Materials': 'Základní materiály',
    'Energy': 'Energetika',
    'Real Estate': 'Nemovitosti',
    'Utilities': 'Veřejné služby',
}


def _migrate_legacy_files():
    for path in (SNAPSHOT_FILE, SECTOR_CACHE_FILE, INSTRUMENTS_CACHE_FILE):
        legacy = os.path.join(BASE_DIR, os.path.basename(path))
        if os.path.exists(legacy) and not os.path.exists(path):
            try:
                os.makedirs(STATE_DIR, exist_ok=True)
                os.replace(legacy, path)
                log.info('Přesunuto %s -> %s', legacy, path)
            except OSError as e:
                log.warning('Nelze přesunout %s: %s', legacy, e)


_migrate_legacy_files()


def _auth():
    key = os.getenv('TRADING212_API_KEY', '').strip()
    secret = os.getenv('TRADING212_API_SECRET', '').strip()
    if not key or not secret:
        raise SourceError('Chybí TRADING212_API_KEY / TRADING212_API_SECRET v .env')
    return key, secret


def _get_json(path, timeout=10):
    response = requests.get(API_BASE + path, auth=_auth(), timeout=timeout)
    if response.status_code == 401:
        raise SourceError('Trading 212 odmítl API klíč (HTTP 401)')
    if response.status_code == 403:
        raise SourceError('Trading 212: API klíč nemá potřebné oprávnění (HTTP 403)')
    if response.status_code == 429:
        raise SourceError('Trading 212: překročen limit požadavků')
    response.raise_for_status()
    return response.json()


def _num(value):
    try:
        return float(value or 0)
    except (TypeError, ValueError):
        return 0.0


def fetch_summary():
    investments = (_get_json('/equity/account/summary', timeout=8) or {}).get('investments') or {}

    invested = _num(investments.get('totalCost'))
    current = _num(investments.get('currentValue'))
    unrealized = _num(investments.get('unrealizedProfitLoss'))
    realized = _num(investments.get('realizedProfitLoss'))

    today = today_local().isoformat()
    snapshot = read_json(SNAPSHOT_FILE)
    if not isinstance(snapshot, dict) or snapshot.get('date') != today:
        snapshot = {
            'date': today,
            'profit': unrealized,
            'realized': realized,
            'current': current,
        }
        write_json_atomic(SNAPSHOT_FILE, snapshot)

    base = _num(snapshot.get('current'))
    pnl_today = (unrealized + realized) - (
        _num(snapshot.get('profit')) + _num(snapshot.get('realized', realized))
    )

    return {
        'alltime_percent': unrealized / invested * 100 if invested else 0.0,
        'today_percent': pnl_today / base * 100 if base else 0.0,
    }


def _year_start(now):
    return now.replace(month=1, day=1, hour=0, minute=0, second=0, microsecond=0)


def _api_path(path):
    return path[len(API_PREFIX):] if path.startswith(API_PREFIX) else path


def fetch_dividend_items(since):
    items = []
    path = f'/equity/history/dividends?limit={DIVIDENDS_PAGE_LIMIT}'
    for _ in range(DIVIDENDS_MAX_PAGES):
        payload = _get_json(path) or {}
        page = [item for item in payload.get('items') or [] if isinstance(item, dict)]
        items.extend(page)
        dates = [d for d in (parse_iso(item.get('paidOn')) for item in page) if d]
        next_path = payload.get('nextPagePath')
        if not page or not next_path or (dates and min(dates) < since):
            break
        path = _api_path(next_path)
    return items


def dividend_label(item, instruments_map):
    instrument = item.get('instrument') if isinstance(item.get('instrument'), dict) else {}
    ticker = instrument.get('ticker') or item.get('ticker') or ''
    short = (instruments_map.get(ticker) or {}).get('shortName')
    return short or ticker.split('_')[0] or instrument.get('name') or '?'


def summarize_dividends(items, now, label=lambda item: item.get('ticker') or '?'):
    year_start = _year_start(now)
    year_ago = now - timedelta(days=365)
    year_total = last_12m = 0.0
    year_count = 0
    latest = None
    currency = None

    for item in items:
        paid = parse_iso(item.get('paidOn'))
        amount = _num(item.get('amount'))
        if paid is None or not amount:
            continue
        currency = currency or item.get('currency')
        if paid >= year_start:
            year_total += amount
            year_count += 1
        if paid >= year_ago:
            last_12m += amount
        if amount > 0 and (latest is None or paid > latest[0]):
            latest = (paid, item, amount)

    last = None
    if latest:
        paid, item, amount = latest
        last = {'ticker': label(item), 'amount': round(amount, 2), 'date': paid.date().isoformat()}

    return {
        'currency': currency,
        'year': year_start.year,
        'year_total': round(year_total, 2),
        'year_count': year_count,
        'last_12m': round(last_12m, 2),
        'last': last,
    }


def fetch_dividends():
    now = now_local()
    items = fetch_dividend_items(min(_year_start(now), now - timedelta(days=365)))
    instruments = get_instruments_map() if items else {}
    return summarize_dividends(items, now, lambda item: dividend_label(item, instruments))


_instruments = {'data': None, 'loaded_at': None}


def _slim(mapping):
    return {
        ticker: {k: item.get(k) for k in INSTRUMENT_FIELDS if item.get(k)}
        for ticker, item in mapping.items()
        if isinstance(item, dict)
    }


def _download_instruments():
    payload = _get_json('/equity/metadata/instruments', timeout=30)
    if isinstance(payload, dict):
        payload = payload.get('items') or payload.get('instruments') or payload.get('data') or []
    if not isinstance(payload, list):
        raise SourceError('Neočekávaný formát seznamu instrumentů')
    return _slim({item['ticker']: item for item in payload if isinstance(item, dict) and item.get('ticker')})


def get_instruments_map():
    now = now_local()
    if _instruments['data'] is not None and now - _instruments['loaded_at'] < INSTRUMENTS_MAX_AGE:
        return _instruments['data']

    cached = read_json(INSTRUMENTS_CACHE_FILE)
    cached_data = cached.get('data') if isinstance(cached, dict) else None
    cached_at = parse_iso(cached.get('last_updated')) if isinstance(cached, dict) else None

    if isinstance(cached_data, dict) and cached_at and now - cached_at < INSTRUMENTS_MAX_AGE:
        data = _slim(cached_data)
        if data != cached_data:
            write_json_atomic(INSTRUMENTS_CACHE_FILE, {'last_updated': cached['last_updated'], 'data': data})
        _instruments.update(data=data, loaded_at=cached_at)
        return data

    try:
        data = _download_instruments()
        write_json_atomic(INSTRUMENTS_CACHE_FILE, {
            'last_updated': now.isoformat(timespec='seconds'),
            'data': data,
        })
        _instruments.update(data=data, loaded_at=now)
        return data
    except Exception as e:
        log.warning('Trading 212 instrumenty: %s', type(e).__name__)

    data = _slim(cached_data) if isinstance(cached_data, dict) else {}
    _instruments.update(data=data, loaded_at=now - INSTRUMENTS_MAX_AGE + timedelta(hours=1))
    return data


def fetch_positions():
    last_error = None
    for path in ('/equity/positions', '/equity/portfolio'):
        try:
            payload = _get_json(path)
        except SourceError:
            raise
        except Exception as e:
            last_error = e
            log.warning('Trading 212 pozice (%s): %s', path, type(e).__name__)
            continue

        if isinstance(payload, dict):
            payload = (
                payload.get('positions') or payload.get('items')
                or payload.get('data') or payload.get('portfolio')
            )
        if isinstance(payload, list):
            return payload

    if last_error is not None:
        raise SourceError('Nelze načíst pozice z Trading 212') from last_error
    raise SourceError('Trading 212 vrátil pozice v neznámém formátu')


def position_market_value(position):
    for key in ('currentValue', 'value', 'marketValue'):
        if position.get(key) not in (None, ''):
            return _num(position.get(key))

    wallet = position.get('walletImpact')
    if isinstance(wallet, dict) and wallet.get('currentValue') not in (None, ''):
        return _num(wallet.get('currentValue'))

    return _num(position.get('quantity')) * _num(position.get('currentPrice'))


def extract_position_instrument(position, instruments_map):
    instrument = position.get('instrument') if isinstance(position.get('instrument'), dict) else {}
    ticker = (
        position.get('ticker') or instrument.get('ticker')
        or position.get('code') or instrument.get('code')
    )
    meta = instruments_map.get(ticker, {}) if ticker else {}

    def pick(*keys):
        for source in (instrument, position, meta):
            for key in keys:
                if source.get(key):
                    return source[key]
        return ''

    return ticker, pick('name', 'shortName'), pick('isin'), pick('type')


def normalize_name(value):
    if not value:
        return ''
    value = re.sub(r'[^a-z0-9]+', ' ', html.unescape(str(value)).lower())
    return ' '.join(t for t in value.split() if t not in NAME_STOPWORDS)


def names_compatible(left, right):
    a, b = normalize_name(left), normalize_name(right)
    if not a or not b:
        return False
    if a == b or a in b or b in a:
        return True
    tokens_a, tokens_b = set(a.split()), set(b.split())
    return len(tokens_a & tokens_b) / min(len(tokens_a), len(tokens_b)) >= 0.5


def _clean_isin(value):
    return (value or '').replace(' ', '').upper()


def unique_keep_order(items):
    seen = set()
    return [x for x in items if x and not (x in seen or seen.add(x))]


def yahoo_symbols_from_t212(ticker):
    if not ticker:
        return []
    core = re.sub(r'(_EQ)+$', '', str(ticker).strip(), flags=re.IGNORECASE)
    exchange = None
    if '_' in core:
        symbol, maybe_exchange = core.rsplit('_', 1)
        if maybe_exchange.upper() in T212_EXCHANGE_YAHOO:
            exchange, core = maybe_exchange.upper(), symbol

    suffix = T212_EXCHANGE_YAHOO.get(exchange, '')
    symbols = []
    for base in (core.replace('.', '-').replace('_', '-'), core.replace('_', '.'), core):
        if suffix:
            symbols.append(base + suffix)
        symbols.append(base)
    return unique_keep_order(symbols)


def translate_sector(sector):
    return SECTOR_NAMES.get(sector, sector) if sector else None


def classification_from_meta(quote_type, sector, t212_type):
    qt, tt = (quote_type or '').upper(), (t212_type or '').upper()
    if qt in ETF_TYPES or tt in ETF_TYPES:
        return ETF_LABEL
    if qt in ('EQUITY', 'STOCK', '') or tt in ('STOCK', 'EQUITY', 'SHARES', ''):
        return translate_sector(sector)
    if sector and qt not in ('INDEX', 'CURRENCY', 'CRYPTOCURRENCY', 'OPTION', 'FUTURE'):
        return translate_sector(sector)
    return None


def yfinance_meta(symbol):
    try:
        info = yf.Ticker(symbol).info or {}
    except Exception as e:
        log.debug('yfinance %s: %s', symbol, e)
        return None
    if not any(info.get(k) for k in ('shortName', 'longName', 'sector', 'quoteType')):
        return None
    return {
        'quoteType': info.get('quoteType'),
        'shortName': info.get('shortName') or info.get('shortname'),
        'longName': info.get('longName') or info.get('longname'),
        'sector': info.get('sector') or info.get('sectorDisp'),
        'isin': info.get('isin'),
    }


def meta_matches(meta, name, isin, require_identity):
    if not meta:
        return False
    meta_isin = _clean_isin(meta.get('isin'))
    if isin and meta_isin and meta_isin == _clean_isin(isin):
        return True
    candidates = [meta.get('longName'), meta.get('shortName')]
    if name and any(names_compatible(name, c) for c in candidates if c):
        return True
    return not require_identity


def classify_symbol(symbol, name, isin, t212_type, require_identity):
    meta = yfinance_meta(symbol)
    if not meta_matches(meta, name, isin, require_identity):
        return None
    return classification_from_meta(meta.get('quoteType'), meta.get('sector'), t212_type)


def yahoo_search(query):
    try:
        response = requests.get(
            'https://query1.finance.yahoo.com/v1/finance/search',
            params={'q': query, 'quotesCount': 10, 'newsCount': 0},
            headers=BROWSER_HEADERS,
            timeout=8,
        )
        if response.status_code == 200:
            quotes = (response.json() or {}).get('quotes') or []
            if quotes:
                return quotes
    except Exception as e:
        log.debug('Yahoo search %s: %s', query, e)

    try:
        return yf.Search(query, max_results=10).quotes or []
    except Exception as e:
        log.debug('yfinance Search %s: %s', query, e)
        return []


def best_search_matches(quotes, name, isin):
    ranked = []
    for quote in quotes:
        quote_type = (quote.get('quoteType') or '').upper()
        symbol = quote.get('symbol')
        if not symbol or quote_type not in ('EQUITY', 'ETF', 'MUTUALFUND', 'ETC', 'INDEX', ''):
            continue

        score = 0
        if isin and _clean_isin(quote.get('isin')) == _clean_isin(isin):
            score += 5
        if name and names_compatible(name, quote.get('longname') or quote.get('longName')):
            score += 3
        if name and names_compatible(name, quote.get('shortname') or quote.get('shortName')):
            score += 2
        if score > 0:
            ranked.append((score, symbol, quote_type))

    ranked.sort(key=lambda item: item[0], reverse=True)
    return ranked


def find_instrument_sector(ticker, name, isin, inst_type):
    t212_type = (inst_type or '').upper()
    if t212_type in ETF_TYPES:
        return ETF_LABEL

    for symbol in yahoo_symbols_from_t212(ticker):
        sector = classify_symbol(symbol, name, isin, t212_type, require_identity=False)
        if sector:
            return sector

    for query in unique_keep_order([_clean_isin(isin), name, ticker]):
        for _score, symbol, quote_type in best_search_matches(yahoo_search(query), name, isin)[:3]:
            if quote_type in ETF_TYPES:
                return ETF_LABEL
            sector = classify_symbol(symbol, name, isin, t212_type, require_identity=True)
            if sector:
                return sector
    return None


class SectorCache:
    def __init__(self):
        data = read_json(SECTOR_CACHE_FILE, {})
        self.data = data if isinstance(data, dict) else {}
        self.dirty = False

    def lookup(self, ticker):
        entry = self.data.get(ticker)
        if not isinstance(entry, dict):
            return None, False
        sector = entry.get('sector')
        status = entry.get('status') or ('ok' if sector else 'miss')
        if status == 'ok' and sector:
            return sector, True
        updated = parse_iso(entry.get('updated'))
        if updated and now_local() - updated < SECTOR_MISS_RETRY:
            return None, True
        return None, False

    def store(self, ticker, sector, name):
        self.data[ticker] = {
            'sector': sector,
            'name': name or ticker,
            'status': 'ok' if sector else 'miss',
            'updated': now_local().isoformat(timespec='seconds'),
        }
        self.dirty = True

    def save(self):
        if self.dirty:
            write_json_atomic(SECTOR_CACHE_FILE, self.data, indent=2)
            self.dirty = False


def round_sector_percents(sector_totals, portfolio_total):
    items = [(name, value / portfolio_total * 100) for name, value in sector_totals.items() if value > 0]
    if not items:
        return []

    rounded = [round(percent, 1) for _, percent in items]
    largest = max(range(len(items)), key=lambda i: items[i][1])
    rounded[largest] = round(rounded[largest] + round(100 - sum(rounded), 1), 1)

    result = [
        {'name': items[i][0], 'percent': rounded[i]}
        for i in range(len(items)) if rounded[i] > 0
    ]
    return sorted(result, key=lambda item: item['percent'], reverse=True)


_sector_cache = None


def fetch_sectors():
    global _sector_cache
    if _sector_cache is None:
        _sector_cache = SectorCache()

    positions = fetch_positions()
    instruments = get_instruments_map()

    totals = {}
    portfolio_total = 0.0
    deadline = time.monotonic() + SECTOR_LOOKUP_BUDGET_SECONDS

    try:
        for position in positions:
            ticker, name, isin, inst_type = extract_position_instrument(position, instruments)
            value = position_market_value(position)
            if not ticker or value <= 0:
                continue
            portfolio_total += value

            sector, trusted = _sector_cache.lookup(ticker)
            if not trusted and time.monotonic() < deadline:
                sector = find_instrument_sector(ticker, name, isin, inst_type)
                _sector_cache.store(ticker, sector, name)

            sector = sector or UNCLASSIFIED_LABEL
            totals[sector] = totals.get(sector, 0.0) + value
    finally:
        _sector_cache.save()

    if portfolio_total <= 0:
        return []
    return round_sector_percents(totals, portfolio_total)
