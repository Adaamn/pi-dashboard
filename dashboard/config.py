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


def env_float(name, default):
    try:
        return float(env(name, str(default)))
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
DASHBOARD_TITLE = env('DASHBOARD_TITLE', 'Z.P.')
ANNIVERSARY_DATE = _parse_date(env('ANNIVERSARY_DATE', '2026-07-01'))
ALARMS = _parse_alarms(env('ALARMS', '6:00,7:00,8:00'))

WEATHER_LAT = env_float('WEATHER_LAT', 50.0755)
WEATHER_LON = env_float('WEATHER_LON', 14.4378)

AI_MODEL = env('AI_MODEL', 'claude-haiku-5-5')

CLIENT_CONFIG = {
    'title': DASHBOARD_TITLE,
    'timezone': TIMEZONE_NAME,
    'anniversary': ANNIVERSARY_DATE,
    'alarms': ALARMS,
}
