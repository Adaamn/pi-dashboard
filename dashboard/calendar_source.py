import os
from datetime import date, datetime, time, timedelta

import icalendar
import recurring_ical_events
import requests

from .config import TZ
from .util import SourceError, now_local, to_local

WINDOW_DAYS = 60
MAX_EVENTS = 6


def _fmt_day(day):
    return day.strftime('%d.%m.')


def _event_to_dict(event, now):
    dtstart = event.get('DTSTART')
    if dtstart is None:
        return None
    start = dtstart.dt

    dtend = event.get('DTEND')
    end = dtend.dt if dtend is not None else None
    if end is None and event.get('DURATION') is not None:
        end = start + event.get('DURATION').dt

    if not isinstance(start, datetime):
        if isinstance(end, date) and not isinstance(end, datetime) and end > start:
            end_exclusive = end
        else:
            end_exclusive = start + timedelta(days=1)
        last_day = end_exclusive - timedelta(days=1)

        if last_day > start:
            time_str = f'{_fmt_day(start)} – {_fmt_day(last_day)} (Celý den)'
        else:
            time_str = f'{_fmt_day(start)} (Celý den)'

        sort_key = datetime.combine(start, time.min, TZ)
        ends_at = datetime.combine(end_exclusive, time.min, TZ)
        start_day, end_day, all_day = start, last_day, True
    else:
        start = to_local(start)
        end = to_local(end) if isinstance(end, datetime) else start
        if end < start:
            end = start

        start_day = start.date()
        end_day = (end - timedelta(microseconds=1)).date() if end > start else start_day

        if end <= start:
            time_str = start.strftime('%d.%m. %H:%M')
        elif end_day == start_day:
            time_str = f"{start.strftime('%d.%m. %H:%M')} – {end.strftime('%H:%M')}"
        else:
            time_str = f"{start.strftime('%d.%m. %H:%M')} – {end.strftime('%d.%m. %H:%M')}"

        sort_key, ends_at, all_day = start, end, False

    if ends_at < now:
        return None

    title = str(event.get('SUMMARY') or '').strip() or 'Bez názvu'
    return {
        'title': title,
        'time': time_str,
        'all_day': all_day,
        'start': sort_key.isoformat(timespec='minutes'),
        'start_date': start_day.isoformat(),
        'end_date': end_day.isoformat(),
        '_sort': sort_key,
    }


def parse_calendar(ics_content, now=None):
    now = now or now_local()
    calendar = icalendar.Calendar.from_ical(ics_content)
    occurrences = recurring_ical_events.of(calendar).between(
        now, now + timedelta(days=WINDOW_DAYS)
    )

    events = []
    for event in occurrences:
        if str(event.get('STATUS', '')).upper() == 'CANCELLED':
            continue
        item = _event_to_dict(event, now)
        if item:
            events.append(item)

    events.sort(key=lambda e: e['_sort'])
    return [
        {key: value for key, value in event.items() if not key.startswith('_')}
        for event in events[:MAX_EVENTS]
    ]


def fetch_calendar():
    url = os.getenv('CALENDAR_ICS_URL', '').strip()
    if not url:
        raise SourceError('Chybí CALENDAR_ICS_URL v .env')

    response = requests.get(url, timeout=10)
    if response.status_code != 200:
        raise SourceError(f'Kalendář nedostupný (HTTP {response.status_code})')

    try:
        return parse_calendar(response.content)
    except ValueError as e:
        raise SourceError(f'Neplatný ICS kalendář: {e}') from e
