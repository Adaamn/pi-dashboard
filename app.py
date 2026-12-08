import logging
import os

from flask import Flask, jsonify, render_template

from dashboard import ai_brief, calendar_source, config, fx, hardware, markets, news, system, trading212, weather
from dashboard.refresher import Refresher, Source

logging.basicConfig(
    level=logging.INFO,
    format='%(asctime)s %(levelname)s %(name)s: %(message)s',
)
logging.getLogger('yfinance').setLevel(logging.CRITICAL)
log = logging.getLogger('dashboard')

refresher = Refresher()
refresher.add(Source('hardware', 'Hardware', hardware.sample, interval=5, retry_base=5))
refresher.add(Source('weather', 'Počasí', weather.fetch_weather, interval=600))
refresher.add(Source('news', 'Zprávy', news.fetch_news, interval=300))
refresher.add(Source('stock_news', 'Akciové zprávy', news.fetch_stock_news, interval=300))
refresher.add(Source('calendar', 'Kalendář', calendar_source.fetch_calendar, interval=300))
refresher.add(Source('sp500', 'S&P 500', markets.fetch_sp500, interval=300))
refresher.add(Source('fx', 'Kurzy ČNB', fx.fetch_fx, interval=3600))
refresher.add(Source('trading212', 'Trading 212', trading212.fetch_summary, interval=60))
refresher.add(Source('trading212_dividends', 'Dividendy', trading212.fetch_dividends, interval=3600, retry_base=300))
refresher.add(Source('trading212_sectors', 'Sektory portfolia', trading212.fetch_sectors, interval=300, retry_base=60))
refresher.add(Source('ai_brief', 'AI shrnutí', ai_brief.make_fetch(refresher), interval=1800, retry_base=60))

EXTERNAL_SOURCES = [name for name in refresher.sources if name != 'hardware']

app = Flask(__name__)


def _asset_version():
    static_dir = os.path.join(app.root_path, 'static')
    mtimes = [
        os.path.getmtime(os.path.join(static_dir, name))
        for name in ('style.css', 'app.js')
        if os.path.exists(os.path.join(static_dir, name))
    ]
    return str(int(max(mtimes))) if mtimes else '0'


ASSET_VERSION = _asset_version()


@app.before_request
def ensure_refresher_running():
    refresher.start()


@app.route('/')
def index():
    return render_template(
        'index.html',
        client_config=config.CLIENT_CONFIG,
        asset_version=ASSET_VERSION,
    )


@app.route('/api/hardware')
def hardware_stats():
    data = refresher.value('hardware')
    if data is None:
        return jsonify({'error': 'Data se ještě načítají'}), 503
    return jsonify(data)


@app.route('/api/external')
def external_stats():
    payload = {name: refresher.value(name) for name in EXTERNAL_SOURCES}
    payload['status'] = {name: refresher.sources[name].status() for name in EXTERNAL_SOURCES}
    payload['system'] = system.info(refresher.sources['hardware'].status())
    return jsonify(payload)


def main():
    refresher.start()
    try:
        from waitress import serve
    except ImportError:
        log.warning('waitress není nainstalovaný – běží vývojový server Flasku')
        app.run(host=config.HOST, port=config.PORT, debug=False)
        return

    log.info('Dashboard běží na http://%s:%d', config.HOST, config.PORT)
    serve(app, host=config.HOST, port=config.PORT, threads=4)


if __name__ == '__main__':
    main()
