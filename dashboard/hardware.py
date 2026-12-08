import threading
import time
from collections import deque

import psutil

HISTORY_POINTS = 20
THERMAL_ZONE = '/sys/class/thermal/thermal_zone0/temp'

_lock = threading.Lock()
_temp_history = deque(maxlen=HISTORY_POINTS)
_ram_history = deque(maxlen=HISTORY_POINTS)
_cpu_history = deque(maxlen=HISTORY_POINTS)

psutil.cpu_percent(interval=None)


def read_temperature():
    try:
        with open(THERMAL_ZONE, 'r') as f:
            return round(float(f.read()) / 1000.0, 1)
    except (OSError, ValueError):
        return None


def format_uptime(seconds):
    seconds = max(int(seconds), 0)
    days, rest = divmod(seconds, 86400)
    hours = rest // 3600
    return f'{days}d {hours}h'


def sample():
    temperature = read_temperature()
    ram = psutil.virtual_memory()
    disk = psutil.disk_usage('/')
    cpu = psutil.cpu_percent(interval=None)

    with _lock:
        if temperature is not None:
            _temp_history.append(temperature)
        _ram_history.append(ram.percent)
        _cpu_history.append(round(cpu, 1))
        temp_history = list(_temp_history)
        ram_history = list(_ram_history)
        cpu_history = list(_cpu_history)

    return {
        'temperature': temperature,
        'cpu_percent': round(cpu, 1),
        'ram_used': round(ram.used / 1024 ** 3, 1),
        'ram_total': round(ram.total / 1024 ** 3, 1),
        'ram_percent': ram.percent,
        'temp_history': temp_history,
        'ram_history': ram_history,
        'cpu_history': cpu_history,
        'disk_percent': disk.percent,
        'disk_used': round(disk.used / 1024 ** 3, 1),
        'disk_total': round(disk.total / 1024 ** 3, 1),
        'uptime': format_uptime(time.time() - psutil.boot_time()),
    }
