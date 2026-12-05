from datetime import datetime, timezone

import requests

from .config import TZ
from .util import BROWSER_HEADERS, SourceError, log

CHART_URL = 'https://query1.finance.yahoo.com/v8/finance/chart/%5EGSPC'


def _chart(range_, interval):
    response = requests.get(
        CHART_URL,
        params={'range': range_, 'interval': interval},
        headers=BROWSER_HEADERS,
        timeout=10,
    )
    response.raise_for_status()
    result = response.json()['chart']['result'][0]
    timestamps = result.get('timestamp') or []
    closes = result['indicators']['quote'][0].get('close') or []
    points = [(ts, c) for ts, c in zip(timestamps, closes) if c is not None]
    return result.get('meta') or {}, points


def _label(ts, fmt):
    return datetime.fromtimestamp(ts, timezone.utc).astimezone(TZ).strftime(fmt)


def _week_history(start_ts, start_value):
    try:
        _meta, points = _chart('5d', '60m')
    except Exception as e:
        log.warning('S&P 500 týdenní historie: %s', e)
        return None
    if len(points) < 5:
        return None

    history = [{'date': _label(start_ts, '%d.%m.'), 'value': round(start_value, 2)}]
    history += [{'date': _label(ts, '%d.%m. %H:%M'), 'value': round(c, 2)} for ts, c in points]
    return history


def fetch_sp500():
    meta, points = _chart('1mo', '1d')
    if len(points) < 2:
        raise SourceError('Nedostatek dat z Yahoo')

    values = [c for _, c in points]
    price = meta.get('regularMarketPrice') or values[-1]
    prev_close = values[-2]
    week_ago_ts, week_ago_close = points[-6] if len(points) >= 6 else points[0]
    high_52w = max(meta.get('fiftyTwoWeekHigh') or 0, max(values), price)

    history = _week_history(week_ago_ts, week_ago_close) or [
        {'date': _label(ts, '%d.%m.'), 'value': round(c, 2)} for ts, c in points[-6:]
    ]

    return {
        'price': round(price, 2),
        'change_1d': (price - prev_close) / prev_close * 100,
        'change_7d': (price - week_ago_close) / week_ago_close * 100,
        'high_52w': round(high_52w, 2),
        'from_high': (price - high_52w) / high_52w * 100,
        'history': history,
    }
