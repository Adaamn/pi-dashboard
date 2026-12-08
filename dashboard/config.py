import os
import re
from zoneinfo import ZoneInfo

from dotenv import load_dotenv

BASE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
STATE_DIR = os.path.join(BASE_DIR, 'state')

load_dotenv(os.path.join(BASE_DIR, '.env'))


def env(name, default=''):
    value = os.getenv(name)
    if value is None or not value.strip():
        return default
    return value.strip()


def env_float(name, default=None):
    raw = env(name)
    if not raw:
        return default
    try:
        return float(raw.replace(',', '.'))
    except ValueError:
        return default


def env_int(name, default):
    try:
        return int(env(name, str(default)))
    except ValueError:
        return default


def _parse_alarms(raw):
    alarms = []
    for part in raw.split(','):
        match = re.fullmatch(r'\s*(\d{1,2}):(\d{2})\s*', part)
        if not match:
            continue
        hour, minute = int(match.group(1)), int(match.group(2))
        if 0 <= hour < 24 and 0 <= minute < 60:
            alarms.append(f'{hour:02d}:{minute:02d}')
    return alarms


def _parse_date(raw):
    return raw if re.fullmatch(r'\d{4}-\d{2}-\d{2}', raw or '') else ''


TIMEZONE_NAME = env('TIMEZONE', 'Europe/Prague')
TZ = ZoneInfo(TIMEZONE_NAME)

HOST = env('HOST', '0.0.0.0')
PORT = env_int('PORT', 5000)

USER_NAME = env('USER_NAME')
DASHBOARD_TITLE = env('DASHBOARD_TITLE', 'PI Dashboard')
ANNIVERSARY_DATE = _parse_date(env('ANNIVERSARY_DATE'))
ALARMS = _parse_alarms(env('ALARMS'))

WEATHER_LAT = env_float('WEATHER_LAT')
WEATHER_LON = env_float('WEATHER_LON')

AI_MODEL = env('AI_MODEL', 'claude-haiku-5-5')

THEMES = ('classic', 'spider')
THEME = env('THEME', 'classic').lower()
if THEME not in THEMES:
    THEME = 'classic'

NEWS_COUNT = min(max(env_int('NEWS_COUNT', 5), 1), 10)
NEWS_ROTATE_SECONDS = max(env_int('NEWS_ROTATE_SECONDS', 20), 5)

CLIENT_CONFIG = {
    'title': DASHBOARD_TITLE,
    'timezone': TIMEZONE_NAME,
    'anniversary': ANNIVERSARY_DATE,
    'alarms': ALARMS,
    'news_rotate_seconds': NEWS_ROTATE_SECONDS,
    'theme': THEME,
}
