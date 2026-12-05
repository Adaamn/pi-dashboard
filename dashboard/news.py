import html
import re
from email.utils import parsedate_to_datetime

import requests

from .util import BROWSER_HEADERS, SourceError, to_local

SEZNAM_RSS = 'https://www.seznamzpravy.cz/rss/nejnovejsi'
KURZY_RSS = 'https://www.kurzy.cz/zpravy/util/forext.dat?type=rss&col=wzAkcieSvet'
DESCRIPTION_LIMIT = 300


def _decode(content):
    declared = re.match(rb'<\?xml[^>]*encoding=["\']([\w.-]+)["\']', content)
    candidates = [declared.group(1).decode('ascii')] if declared else []
    candidates += ['utf-8', 'windows-1250']
    for encoding in candidates:
        try:
            return content.decode(encoding)
        except (LookupError, UnicodeDecodeError):
            continue
    return content.decode('utf-8', errors='replace')


def _clean(text):
    text = text.replace('<![CDATA[', '').replace(']]>', '')
    text = html.unescape(text)
    text = re.sub(r'<[^>]+>', ' ', text)
    return re.sub(r'\s+', ' ', text).strip()


def _tag(item, name):
    match = re.search(rf'<{name}\b[^>]*>(.*?)</{name}>', item, re.DOTALL | re.IGNORECASE)
    return _clean(match.group(1)) if match else ''


def _truncate(text, limit=DESCRIPTION_LIMIT):
    if len(text) <= limit:
        return text
    cut = text[:limit].rsplit(' ', 1)[0].rstrip(' ,.;:')
    return cut + '…'


def _published(value):
    if not value:
        return None
    try:
        return to_local(parsedate_to_datetime(value)).isoformat(timespec='minutes')
    except (TypeError, ValueError, IndexError):
        return None


def parse_first_item(content):
    text = _decode(content)
    match = re.search(r'<item\b[^>]*>(.*?)</item>', text, re.DOTALL | re.IGNORECASE)
    if not match:
        raise SourceError('RSS neobsahuje žádné zprávy')

    item = match.group(1)
    link = _tag(item, 'link') or _tag(item, 'guid')
    return {
        'title': _tag(item, 'title') or 'Aktuální zpráva',
        'description': _truncate(_tag(item, 'description')),
        'link': link if re.match(r'^https?://', link, re.IGNORECASE) else None,
        'published': _published(_tag(item, 'pubDate')),
    }


def fetch_first_item(url):
    response = requests.get(url, headers=BROWSER_HEADERS, timeout=8)
    response.raise_for_status()
    return parse_first_item(response.content)


def fetch_news():
    return fetch_first_item(SEZNAM_RSS)


def fetch_stock_news():
    return fetch_first_item(KURZY_RSS)
