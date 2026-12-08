import re
from datetime import datetime, timedelta

import requests

from .util import BROWSER_HEADERS, SourceError

CNB_URL = (
    'https://www.cnb.cz/cs/financni-trhy/devizovy-trh/kurzy-devizoveho-trhu/'
    'kurzy-devizoveho-trhu/denni_kurz.txt'
)
CURRENCIES = ('USD', 'EUR')


def parse_rates(text):
    lines = text.strip().splitlines()
    header = re.match(r'\s*(\d{2}\.\d{2}\.\d{4})', lines[0]) if lines else None
    if not header:
        raise SourceError('Neočekávaný formát kurzů ČNB')
    day = datetime.strptime(header.group(1), '%d.%m.%Y').date()

    rates = {}
    for line in lines[1:]:
        parts = line.split('|')
        if len(parts) != 5:
            continue
        try:
            amount = int(parts[2])
            rate = float(parts[4].replace(',', '.'))
        except ValueError:
            continue
        if amount > 0:
            rates[parts[3].strip()] = rate / amount
    if not rates:
        raise SourceError('Kurzovní lístek ČNB je prázdný')
    return day, rates


def _fetch(day=None):
    params = {'date': day.strftime('%d.%m.%Y')} if day else None
    response = requests.get(CNB_URL, params=params, headers=BROWSER_HEADERS, timeout=8)
    response.raise_for_status()
    return parse_rates(response.content.decode('utf-8', errors='replace'))


def build_rates(day, rates, previous):
    items = []
    for code in CURRENCIES:
        rate = rates.get(code)
        if rate is None:
            continue
        before = previous.get(code)
        change = round((rate / before - 1) * 100, 2) if before else None
        items.append({'code': code, 'rate': round(rate, 3), 'change': change})
    if not items:
        raise SourceError('V kurzovním lístku ČNB chybí USD i EUR')
    return {'date': day.isoformat(), 'rates': items}


def fetch_fx():
    day, rates = _fetch()
    try:
        _, previous = _fetch(day - timedelta(days=1))
    except (requests.RequestException, SourceError):
        previous = {}
    return build_rates(day, rates, previous)
