import threading
from urllib.parse import urlsplit

import requests

from .util import SourceError, log, now_local


class Source:
    def __init__(self, name, label, fetch, interval, retry_base=30):
        self.name = name
        self.label = label
        self.fetch = fetch
        self.interval = interval
        self.retry_base = retry_base

        self.attempted = threading.Event()
        self._lock = threading.Lock()
        self._value = None
        self._updated = None
        self._error = None
        self._failures = 0
        self._last_error = None
        self._last_error_at = None

    def refresh_once(self):
        try:
            value = self.fetch()
        except SourceError as e:
            message = str(e)
            log.warning('[%s] %s', self.name, message)
        except requests.RequestException as e:
            url = getattr(getattr(e, 'request', None), 'url', None) or ''
            host = urlsplit(url).hostname or '?'
            message = 'Síťová chyba – zdroj je nedostupný'
            log.warning('[%s] síťová chyba (%s, %s)', self.name, type(e).__name__, host)
        except Exception as e:
            message = 'Chyba při načítání dat'
            log.exception('[%s] neočekávaná chyba: %s', self.name, e)
        else:
            with self._lock:
                self._value = value
                self._updated = now_local()
                self._error = None
                self._failures = 0
            self.attempted.set()
            return self.interval

        with self._lock:
            self._error = message
            self._last_error = message
            self._last_error_at = now_local()
            self._failures += 1
            failures = self._failures
        self.attempted.set()
        return min(self.interval, self.retry_base * 2 ** (failures - 1))

    def run(self, stop_event):
        while not stop_event.is_set():
            delay = self.refresh_once()
            if stop_event.wait(delay):
                return

    @property
    def value(self):
        with self._lock:
            return self._value

    @property
    def updated(self):
        with self._lock:
            return self._updated

    def status(self):
        with self._lock:
            return {
                'label': self.label,
                'ok': self._error is None and self._updated is not None,
                'updated': self._updated.isoformat(timespec='seconds') if self._updated else None,
                'error': self._error,
                'last_error': self._last_error,
                'last_error_at': self._last_error_at.isoformat(timespec='seconds') if self._last_error_at else None,
            }


class Refresher:
    def __init__(self):
        self.sources = {}
        self._stop = threading.Event()
        self._start_lock = threading.Lock()
        self._started = False

    def add(self, source):
        self.sources[source.name] = source
        return source

    def start(self):
        with self._start_lock:
            if self._started:
                return
            self._started = True
        for source in self.sources.values():
            thread = threading.Thread(
                target=source.run,
                args=(self._stop,),
                name=f'refresh-{source.name}',
                daemon=True,
            )
            thread.start()
        log.info('Obnova dat na pozadí spuštěna (%d zdrojů)', len(self.sources))

    def stop(self):
        self._stop.set()

    def value(self, name):
        return self.sources[name].value

    def wait_attempted(self, names, timeout):
        deadline = now_local().timestamp() + timeout
        for name in names:
            remaining = deadline - now_local().timestamp()
            if remaining <= 0:
                return
            self.sources[name].attempted.wait(remaining)
