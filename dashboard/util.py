import json
import logging
import os
import tempfile
import threading
from datetime import datetime

from .config import TZ

log = logging.getLogger('dashboard')

BROWSER_HEADERS = {
    'User-Agent': (
        'Mozilla/5.0 (Windows NT 10.0; Win64; x64) '
        'AppleWebKit/537.36 (KHTML, like Gecko) '
        'Chrome/131.0.0.0 Safari/537.36'
    )
}


_write_lock = threading.Lock()


class SourceError(Exception):
    pass


def now_local():
    return datetime.now(TZ)


def today_local():
    return now_local().date()


def to_local(dt):
    if dt.tzinfo is None:
        return dt.replace(tzinfo=TZ)
    return dt.astimezone(TZ)


def parse_iso(value):
    if not value:
        return None
    try:
        return to_local(datetime.fromisoformat(value))
    except (TypeError, ValueError):
        return None


def read_json(path, default=None):
    try:
        with open(path, 'r', encoding='utf-8') as f:
            return json.load(f)
    except FileNotFoundError:
        return default
    except (OSError, json.JSONDecodeError) as e:
        log.warning('Nelze přečíst %s: %s', path, e)
        return default


def write_json_atomic(path, data, **dump_kwargs):
    directory = os.path.dirname(path)
    os.makedirs(directory, exist_ok=True)
    dump_kwargs.setdefault('ensure_ascii', False)

    with _write_lock:
        fd, tmp_path = tempfile.mkstemp(dir=directory, prefix='.tmp-', suffix='.json')
        try:
            with os.fdopen(fd, 'w', encoding='utf-8') as f:
                json.dump(data, f, **dump_kwargs)
                f.flush()
                os.fsync(f.fileno())
            os.replace(tmp_path, path)
        except BaseException:
            try:
                os.remove(tmp_path)
            except OSError:
                pass
            raise
