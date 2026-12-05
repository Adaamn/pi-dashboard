import requests

from .config import WEATHER_LAT, WEATHER_LON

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


def describe_weather(code):
    return WMO_DESCRIPTIONS.get(code, 'Neznámé počasí')


def fetch_weather():
    response = requests.get(
        'https://api.open-meteo.com/v1/forecast',
        params={
            'latitude': WEATHER_LAT,
            'longitude': WEATHER_LON,
            'current': 'temperature_2m,weather_code',
        },
        timeout=8,
    )
    response.raise_for_status()
    current = response.json()['current']
    return {
        'temp': round(float(current['temperature_2m']), 1),
        'desc': describe_weather(int(current['weather_code'])),
    }
