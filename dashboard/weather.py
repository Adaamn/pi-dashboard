from datetime import date, datetime, timedelta

import requests

from .config import TIMEZONE_NAME, WEATHER_LAT, WEATHER_LON
from .util import SourceError, now_local

WMO_DESCRIPTIONS = {
    0: 'Jasno ☀️',
    1: 'Skoro jasno 🌤️',
    2: 'Polojasno ⛅',
    3: 'Zataženo ☁️',
    45: 'Mlha 🌫️',
    48: 'Námraza a mlha 🌫️',
    51: 'Slabé mrholení 🌦️',
    53: 'Mrholení 🌦️',
    55: 'Silné mrholení 🌧️',
    56: 'Mrznoucí mrholení 🧊',
    57: 'Mrznoucí mrholení 🧊',
    61: 'Slabý déšť 🌧️',
    63: 'Déšť 🌧️',
    65: 'Silný déšť 🌧️',
    66: 'Mrznoucí déšť 🧊',
    67: 'Mrznoucí déšť 🧊',
    71: 'Slabé sněžení 🌨️',
    73: 'Sněžení ❄️',
    75: 'Silné sněžení ❄️',
    77: 'Sněhová zrna ❄️',
    80: 'Přeháňky 🌦️',
    81: 'Přeháňky 🌧️',
    82: 'Silné přeháňky 🌧️',
    85: 'Sněhové přeháňky 🌨️',
    86: 'Silné sněhové přeháňky 🌨️',
    95: 'Bouřka ⛈️',
    96: 'Bouřka s kroupami ⛈️',
    99: 'Bouřka s kroupami ⛈️',
}

NIGHT_ICONS = {0: '🌙', 1: '🌙', 2: '☁️'}
NIGHT_DESCRIPTIONS = {0: 'Jasno 🌙', 1: 'Skoro jasno 🌙'}
WEEKDAYS = ('Po', 'Út', 'St', 'Čt', 'Pá', 'So', 'Ne')
HOURLY_STEP = 3
HOURLY_SLOTS = 4
DAILY_DAYS = 4


def describe_weather(code, is_day=True):
    if not is_day and code in NIGHT_DESCRIPTIONS:
        return NIGHT_DESCRIPTIONS[code]
    return WMO_DESCRIPTIONS.get(code, 'Neznámé počasí')


def weather_icon(code, is_day=True):
    if not is_day and code in NIGHT_ICONS:
        return NIGHT_ICONS[code]
    description = WMO_DESCRIPTIONS.get(code)
    return description.rsplit(' ', 1)[-1] if description else '❔'


def _number(values, index):
    try:
        value = values[index]
    except (IndexError, TypeError):
        return None
    return None if value is None else float(value)


def _round(value):
    return None if value is None else round(value, 1)


def _percent(value):
    return None if value is None else int(round(value))


def _day_label(day, today):
    if day == today:
        return 'Dnes'
    if day == today + timedelta(days=1):
        return 'Zítra'
    return WEEKDAYS[day.weekday()]


def _hourly(hourly, now):
    times = hourly.get('time') or []
    current_hour = now.replace(minute=0, second=0, microsecond=0, tzinfo=None)
    slots, now_rain = [], None
    for index, raw in enumerate(times):
        try:
            moment = datetime.fromisoformat(raw)
        except (TypeError, ValueError):
            continue
        if moment == current_hour:
            now_rain = _percent(_number(hourly.get('precipitation_probability'), index))
        if moment <= current_hour or moment.hour % HOURLY_STEP:
            continue
        code = int(_number(hourly.get('weather_code'), index) or 0)
        day_flag = _number(hourly.get('is_day'), index)
        is_day = day_flag is None or bool(day_flag)
        slots.append({
            'time': moment.strftime('%H:%M'),
            'temp': _round(_number(hourly.get('temperature_2m'), index)),
            'icon': weather_icon(code, is_day),
            'rain': _percent(_number(hourly.get('precipitation_probability'), index)),
        })
        if len(slots) >= HOURLY_SLOTS:
            break
    return slots, now_rain


def _daily(daily, today):
    days = []
    for index, raw in enumerate(daily.get('time') or []):
        try:
            day = date.fromisoformat(raw)
        except (TypeError, ValueError):
            continue
        if day < today:
            continue
        code = int(_number(daily.get('weather_code'), index) or 0)
        days.append({
            'date': day.isoformat(),
            'label': _day_label(day, today),
            'icon': weather_icon(code),
            'desc': describe_weather(code),
            'max': _round(_number(daily.get('temperature_2m_max'), index)),
            'min': _round(_number(daily.get('temperature_2m_min'), index)),
            'rain': _percent(_number(daily.get('precipitation_probability_max'), index)),
        })
        if len(days) >= DAILY_DAYS:
            break
    return days


def _clock(values, index=0):
    try:
        return datetime.fromisoformat(values[index]).strftime('%H:%M')
    except (IndexError, TypeError, ValueError):
        return None


def parse_weather(payload, now):
    try:
        current = payload['current']
        temp = float(current['temperature_2m'])
        code = int(current['weather_code'])
    except (KeyError, TypeError, ValueError):
        raise SourceError('Neočekávaný formát dat o počasí')

    is_day = bool(current.get('is_day', 1))
    hourly, now_rain = _hourly(payload.get('hourly') or {}, now)
    daily = payload.get('daily') or {}
    return {
        'temp': round(temp, 1),
        'desc': describe_weather(code, is_day),
        'icon': weather_icon(code, is_day),
        'rain': now_rain,
        'hourly': hourly,
        'daily': _daily(daily, now.date()),
        'sunrise': _clock(daily.get('sunrise')),
        'sunset': _clock(daily.get('sunset')),
    }


def fetch_weather():
    if WEATHER_LAT is None or WEATHER_LON is None:
        raise SourceError('Chybí WEATHER_LAT a WEATHER_LON v .env')
    response = requests.get(
        'https://api.open-meteo.com/v1/forecast',
        params={
            'latitude': WEATHER_LAT,
            'longitude': WEATHER_LON,
            'timezone': TIMEZONE_NAME,
            'current': 'temperature_2m,weather_code,is_day',
            'hourly': 'temperature_2m,weather_code,precipitation_probability,is_day',
            'daily': 'weather_code,temperature_2m_max,temperature_2m_min,precipitation_probability_max,sunrise,sunset',
            'forecast_days': DAILY_DAYS + 1,
        },
        timeout=8,
    )
    response.raise_for_status()
    return parse_weather(response.json(), now_local())
