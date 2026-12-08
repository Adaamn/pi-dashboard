import subprocess

from .config import BASE_DIR
from .util import log, now_local

STARTED_AT = now_local()


def git_version(base_dir=BASE_DIR):
    try:
        result = subprocess.run(
            ['git', '-C', base_dir, 'log', '-1', '--format=%h%x1f%cI%x1f%s'],
            capture_output=True, text=True, encoding='utf-8', timeout=5,
        )
    except (OSError, subprocess.SubprocessError) as e:
        log.warning('Verzi z gitu nelze zjistit: %s', type(e).__name__)
        return None
    parts = result.stdout.strip().split('\x1f')
    if result.returncode != 0 or len(parts) != 3:
        return None
    commit, committed, subject = parts
    return {'commit': commit, 'committed': committed, 'subject': subject}


VERSION = git_version()


def info(hardware_status):
    return {
        'version': VERSION,
        'started': STARTED_AT.isoformat(timespec='seconds'),
        'hardware': hardware_status,
    }
