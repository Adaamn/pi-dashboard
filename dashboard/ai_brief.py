import os
from datetime import date, timedelta

import anthropic

from .config import AI_MODEL, USER_NAME
from .util import SourceError, log, now_local

INPUT_SOURCES = ('weather', 'stock_news', 'news', 'calendar', 'sp500')
DAY_LABELS = {0: 'DNES', 1: 'ZÍTRA', 2: 'POZÍTŘÍ', 3: 'ZA 3 DNY'}
PROMPT_NEWS_LIMIT = 3


def calendar_lines(events, today):
    lines = []
    for event in events or []:
        try:
            start = date.fromisoformat(event['start_date'])
            end = date.fromisoformat(event['end_date'])
        except (KeyError, TypeError, ValueError):
            continue
        if end < today or start > today + timedelta(days=3):
            continue
        when = 'PRÁVĚ PROBÍHÁ' if start < today else DAY_LABELS[(start - today).days]
        lines.append(f"- {when}: {event['title']} ({event['time']})")
    return lines


def news_text(items, limit=PROMPT_NEWS_LIMIT):
    if isinstance(items, dict):
        items = [items]
    lines = []
    for item in (items or [])[:limit]:
        title = item.get('title')
        if not title:
            continue
        description = item.get('description')
        lines.append(f'  - {title}: {description}' if description else f'  - {title}')
    return '\n' + '\n'.join(lines) if lines else ' nedostupné'


def _forecast_day(day):
    parts = [f"{day['label'].lower()}: {day['desc']}"]
    if day.get('max') is not None and day.get('min') is not None:
        parts.append(f"{day['min']:.0f} až {day['max']:.0f} °C")
    if day.get('rain') is not None:
        parts.append(f"šance na srážky {day['rain']} %")
    return ', '.join(parts)


def weather_text(weather):
    if not weather:
        return 'nedostupné'
    lines = [f"teď {weather['temp']}°C, {weather['desc']}"]
    lines += [_forecast_day(day) for day in (weather.get('daily') or [])[:2]]
    return '; '.join(lines)


def build_prompt(data, now):
    sp500 = data.get('sp500')

    sp500_text = (
        f"{sp500['price']:.0f} bodů (den: {sp500['change_1d']:+.2f} %, týden: {sp500['change_7d']:+.2f} %)"
        if sp500 else 'nedostupné'
    )

    if data.get('calendar') is None:
        calendar_text = 'Kalendář je nedostupný.'
    else:
        calendar_text = '\n'.join(calendar_lines(data['calendar'], now.date())) or 'Nic v nejbližších třech dnech.'

    who = f'uživatele {USER_NAME}' if USER_NAME else 'uživatele'

    return f"""Jsi osobní parťák a AI asistent {who} na TV dashboardu.
Právě teď je: {now.strftime('%d.%m.%Y %H:%M')}

Data z mého systému:
- Počasí: {weather_text(data.get('weather'))}
- Zprávy z akciových trhů:{news_text(data.get('stock_news'))}
- Index S&P 500: {sp500_text}
- Aktuální zprávy:{news_text(data.get('news'))}
- Kalendář:
{calendar_text}

Pravidla pro výstup:
1. TÓN: Buď neformální parťák, tykej mi, piš přirozeně a lidsky.
2. FOKUS: Zaměř se HLAVNĚ na dnešek a nejbližší 2-3 dny. Do shrnutí krátce zahrň i novinky z akciových trhů.
3. FAKTA: Vycházej STRIKTNĚ a POUZE z poskytnutých dat. Nic si nevymýšlej. Co je označené jako nedostupné, vynech.
4. KALENDÁŘ: Zachovej přesně označení dne z kalendáře (PRÁVĚ PROBÍHÁ, DNES, ZÍTRA, POZÍTŘÍ, ZA 3 DNY). Neodvozuj den z data a nepřepočítávej ho. Nikdy nezaměň pozítří za zítra.
5. FORMÁT: Piš čistě obyčejným textem. NIKDY nepoužívej hvězdičky ani tučné písmo (**). Pro lepší přehlednost můžeš používat odrážky (-).
6. DÉLKA: 4 až 8 vět – text se musí vejít na kartu na obrazovce."""


def make_fetch(refresher):
    def fetch_ai_brief():
        api_key = os.getenv('ANTHROPIC_API_KEY', '').strip()
        if not api_key:
            raise SourceError('Chybí ANTHROPIC_API_KEY v .env')

        refresher.wait_attempted(INPUT_SOURCES, timeout=60)
        data = {name: refresher.value(name) for name in INPUT_SOURCES}
        prompt = build_prompt(data, now_local())

        client = anthropic.Anthropic(api_key=api_key)
        try:
            response = client.messages.create(
                model=AI_MODEL,
                max_tokens=1500,
                thinking={'type': 'disabled'},
                messages=[{'role': 'user', 'content': prompt}],
            )
        except anthropic.AuthenticationError as e:
            raise SourceError('Neplatný ANTHROPIC_API_KEY') from e
        except anthropic.RateLimitError as e:
            raise SourceError('Claude API: překročen limit požadavků') from e
        except anthropic.APIStatusError as e:
            log.warning('Claude API HTTP %s: %s', e.status_code, e.message)
            raise SourceError(f'Claude API chyba (HTTP {e.status_code})') from e
        except anthropic.APIConnectionError as e:
            raise SourceError('Claude API je nedostupné (síť)') from e

        if response.stop_reason == 'refusal':
            raise SourceError('Claude odmítl odpovědět')

        text = ''.join(b.text for b in response.content if b.type == 'text').strip()
        if not text:
            raise SourceError(f'Prázdná odpověď od Clauda (stop_reason: {response.stop_reason})')
        return text

    return fetch_ai_brief
