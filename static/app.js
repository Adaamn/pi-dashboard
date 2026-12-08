'use strict';

const CONFIG = JSON.parse(document.getElementById('dashboard-config').textContent);
const TZ = CONFIG.timezone || 'Europe/Prague';

const HISTORY_POINTS = 20;
const DAY_MS = 24 * 60 * 60 * 1000;
const HARDWARE_INTERVAL_MS = 5000;
const EXTERNAL_INTERVAL_MS = 60000;
const STALE_AFTER_MS = 3 * 60 * 1000;
const NEWS_ROTATE_MS = Math.max(Number(CONFIG.news_rotate_seconds) || 20, 5) * 1000;
const SVG_NS = 'http://www.w3.org/2000/svg';

const SECTOR_COLORS = {
    'Technologie': '#58a6ff',
    'Komunikace': '#a78bfa',
    'Spotřební zboží': '#f0883e',
    'Základní spotřeba': '#ffa657',
    'Zdravotnictví': '#ff7b72',
    'Finance': '#3fb950',
    'Průmysl': '#79c0ff',
    'Základní materiály': '#d2a8ff',
    'Energetika': '#f85149',
    'Nemovitosti': '#7ee787',
    'Veřejné služby': '#80cbc4',
    'ETF / fondy': '#e3b341',
    'Nezařazeno': '#8b949e'
};
const SECTOR_FALLBACK_COLORS = [
    '#58a6ff', '#3fb950', '#f0883e', '#a78bfa', '#f85149',
    '#79c0ff', '#d2a8ff', '#ffa657', '#7ee787', '#ff7b72'
];

const state = {
    fitScale: 1,
    fitTimer: null,
    sp500History: [],
    lastOk: { hardware: null, external: null },
    failing: { hardware: false, external: false },
    sourceStatus: {},
    news: {},
    system: null,
    uptime: null
};

const $ = id => document.getElementById(id);

function setText(id, text) {
    const el = $(id);
    if (el) el.textContent = text;
}

const clamp = (value, min, max) => Math.min(Math.max(value, min), max);

const numberFormat = new Intl.NumberFormat('cs-CZ', { maximumFractionDigits: 0 });

function formatPercent(value, digits = 2) {
    return `${value >= 0 ? '+' : ''}${value.toFixed(digits)}%`;
}

function setChange(id, value) {
    const el = $(id);
    if (!el) return;
    if (typeof value !== 'number' || !Number.isFinite(value)) {
        el.textContent = '--';
        el.className = '';
        return;
    }
    el.textContent = formatPercent(value);
    el.className = value >= 0 ? 'pos' : 'neg';
}

const partsFormatter = new Intl.DateTimeFormat('en-US', {
    timeZone: TZ,
    year: 'numeric', month: 'numeric', day: 'numeric',
    hour: 'numeric', minute: 'numeric', second: 'numeric',
    hourCycle: 'h23'
});

function zonedParts(date = new Date()) {
    const parts = {};
    for (const p of partsFormatter.formatToParts(date)) {
        if (p.type !== 'literal') parts[p.type] = Number(p.value);
    }
    return parts;
}

function zonedDayUTC(date = new Date()) {
    const p = zonedParts(date);
    return Date.UTC(p.year, p.month - 1, p.day);
}

function isoDayUTC(value) {
    const [y, m, d] = String(value).slice(0, 10).split('-').map(Number);
    return Date.UTC(y, m - 1, d);
}

const timeFormatter = new Intl.DateTimeFormat('cs-CZ', {
    timeZone: TZ, hour: '2-digit', minute: '2-digit', hourCycle: 'h23'
});
const shortDateFormatter = new Intl.DateTimeFormat('cs-CZ', {
    timeZone: TZ, day: 'numeric', month: 'numeric'
});

function formatRelativeTime(iso) {
    if (!iso) return null;
    const date = new Date(iso);
    if (Number.isNaN(date.getTime())) return null;

    const diffDays = Math.round((zonedDayUTC() - zonedDayUTC(date)) / DAY_MS);
    const time = timeFormatter.format(date);
    if (diffDays === 0) return `dnes ${time}`;
    if (diffDays === 1) return `včera ${time}`;
    return `${shortDateFormatter.format(date)} ${time}`;
}

async function fetchJson(url) {
    const response = await fetch(url, { cache: 'no-store' });
    if (!response.ok) throw new Error(`${url}: HTTP ${response.status}`);
    return response.json();
}

const clockTimeFormatter = new Intl.DateTimeFormat('cs-CZ', {
    timeZone: TZ, hour: '2-digit', minute: '2-digit', hourCycle: 'h23'
});
const clockDateFormatter = new Intl.DateTimeFormat('cs-CZ', {
    timeZone: TZ, weekday: 'short', day: 'numeric', month: 'numeric', year: 'numeric'
});

function updateClock() {
    const now = new Date();
    setText('live-clock', clockTimeFormatter.format(now));
    setText('live-date', clockDateFormatter.format(now));
}

function updateAnniversary() {
    if (!CONFIG.anniversary || !$('love-countdown')) return;

    const [ay, am, ad] = CONFIG.anniversary.split('-').map(Number);
    const p = zonedParts();
    const today = Date.UTC(p.year, p.month - 1, p.day);
    const together = Math.round((today - Date.UTC(ay, am - 1, ad)) / DAY_MS);

    setText('love-together', together >= 0 ? `${together} dní spolu (${ad}.${am}.)` : 'Již brzy ❤️');

    let next = Date.UTC(p.year, am - 1, ad);
    if (next < today) next = Date.UTC(p.year + 1, am - 1, ad);
    const previous = Date.UTC(new Date(next).getUTCFullYear() - 1, am - 1, ad);

    const isAnniversary = next === today && together > 0;
    const daysLeft = Math.round((next - today) / DAY_MS);
    const nowMs = today + ((p.hour * 60 + p.minute) * 60 + p.second) * 1000;
    const progress = isAnniversary ? 100 : clamp((nowMs - previous) / (next - previous) * 100, 0, 100);

    setText('love-countdown', isAnniversary ? 'Dnes je výročí 🎉' : `${daysLeft} dní`);
    $('love-progress').style.width = `${progress}%`;
    setText('love-progress-percent', `${Math.floor(progress)}%`);
}

function renderAlarms() {
    const list = $('alarms-list');
    if (!list) return;
    list.replaceChildren(...(CONFIG.alarms || []).map((alarm, index) => {
        const row = document.createElement('div');
        row.className = 'alarm-row';

        const label = document.createElement('span');
        label.className = 'alarm-time-label';
        label.textContent = alarm.replace(/^0/, '');

        const countdown = document.createElement('span');
        countdown.className = 'alarm-countdown-text';
        countdown.id = `alarm-countdown-${index}`;
        countdown.textContent = '--';

        row.append(label, countdown);
        return row;
    }));
}

function updateAlarms() {
    const p = zonedParts();
    const nowSec = (p.hour * 60 + p.minute) * 60 + p.second;

    (CONFIG.alarms || []).forEach((alarm, index) => {
        const [h, m] = alarm.split(':').map(Number);
        let diff = h * 3600 + m * 60 - nowSec;
        if (diff <= 0) diff += 24 * 3600;
        setText(`alarm-countdown-${index}`, `za ${Math.floor(diff / 3600)}h ${Math.floor((diff % 3600) / 60)}m`);
    });
}

function renderGauge(svgId, percent) {
    const svg = $(svgId);
    if (!svg) return;

    const totalBars = 36;
    const radius = 52;
    const cx = 60;
    const cy = 60;

    percent = clamp(Number(percent) || 0, 0, 100);
    const activeBars = Math.round((percent / 100) * totalBars);

    const green = [63, 185, 80];
    const red = [248, 81, 73];
    const ratio = percent / 100;
    const color = `rgb(${green.map((c, i) => Math.round(c + (red[i] - c) * ratio)).join(', ')})`;

    let markup = '';
    for (let i = 0; i < totalBars; i++) {
        const angle = Math.PI + (i / (totalBars - 1)) * Math.PI;
        const x1 = cx + (radius - 8) * Math.cos(angle);
        const y1 = cy + (radius - 8) * Math.sin(angle);
        const x2 = cx + radius * Math.cos(angle);
        const y2 = cy + radius * Math.sin(angle);
        const stroke = i < activeBars ? color : 'rgba(255, 255, 255, 0.1)';
        markup += `<line x1="${x1}" y1="${y1}" x2="${x2}" y2="${y2}" stroke="${stroke}" stroke-width="2.5" stroke-linecap="round"/>`;
    }
    svg.innerHTML = markup;
}

function updateSparkline(history, elementId, minVal, maxVal) {
    const el = $(elementId);
    if (!el) return;
    if (!Array.isArray(history) || history.length < 2) {
        el.setAttribute('points', '');
        return;
    }

    const width = 200;
    const height = 40;
    const step = width / (HISTORY_POINTS - 1);
    const points = history.map((value, i) => {
        const normalized = (clamp(value, minVal, maxVal) - minVal) / (maxVal - minVal || 1);
        return `${i * step},${height - (normalized * (height - 8) + 4)}`;
    });
    el.setAttribute('points', points.join(' '));
}

function renderHardware(data) {
    if (typeof data.temperature === 'number') {
        setText('temp-val', `${data.temperature}°C`);
        renderGauge('temp-gauge-svg', (data.temperature - 20) / (85 - 20) * 100);
        setText('temp-detail', data.temperature >= 75 ? 'vysoká ⚠' : data.temperature >= 60 ? 'zvýšená' : 'v normě');
    } else {
        setText('temp-val', '--°C');
        renderGauge('temp-gauge-svg', 0);
        setText('temp-detail', 'nedostupná');
    }
    updateSparkline(data.temp_history, 'temp-sparkline', 20, 85);

    setText('cpu-val', `${Math.round(data.cpu_percent)}%`);
    renderGauge('cpu-gauge-svg', data.cpu_percent);
    updateSparkline(data.cpu_history, 'cpu-sparkline', 0, 100);

    setText('ram-val', `${Math.round(data.ram_percent)}%`);
    setText('ram-detail', `${data.ram_used.toFixed(1)} / ${data.ram_total.toFixed(1)} GB`);
    renderGauge('ram-gauge-svg', data.ram_percent);
    updateSparkline(data.ram_history, 'ram-sparkline', 0, 100);

    setText('disk-val', `${Math.round(data.disk_percent)}%`);
    setText('disk-detail', `${Math.round(data.disk_used)} / ${Math.round(data.disk_total)} GB`);
    renderGauge('disk-gauge-svg', data.disk_percent);

    setText('pi-uptime', `Uptime ${data.uptime}`);
    state.uptime = data.uptime;
}

async function refreshHardware() {
    try {
        renderHardware(await fetchJson('/api/hardware'));
        state.lastOk.hardware = Date.now();
        state.failing.hardware = false;
    } catch (err) {
        state.failing.hardware = true;
        console.error('Hardware:', err);
    } finally {
        updateStatus();
    }
}

function sectorColor(name, index) {
    return SECTOR_COLORS[name] || SECTOR_FALLBACK_COLORS[index % SECTOR_FALLBACK_COLORS.length];
}

function donutPoint(cx, cy, radius, angleDeg) {
    const rad = (angleDeg - 90) * Math.PI / 180;
    return [cx + radius * Math.cos(rad), cy + radius * Math.sin(rad)];
}

function donutSlicePath(cx, cy, inner, outer, startPercent, endPercent) {
    const startAngle = startPercent / 100 * 360;
    const endAngle = endPercent / 100 * 360;
    const largeArc = endPercent - startPercent > 50 ? 1 : 0;
    const [x1, y1] = donutPoint(cx, cy, outer, startAngle);
    const [x2, y2] = donutPoint(cx, cy, outer, endAngle);
    const [x3, y3] = donutPoint(cx, cy, inner, endAngle);
    const [x4, y4] = donutPoint(cx, cy, inner, startAngle);
    return [
        `M ${x1} ${y1}`,
        `A ${outer} ${outer} 0 ${largeArc} 1 ${x2} ${y2}`,
        `L ${x3} ${y3}`,
        `A ${inner} ${inner} 0 ${largeArc} 0 ${x4} ${y4}`,
        'Z'
    ].join(' ');
}

function svgEl(tag, attrs) {
    const el = document.createElementNS(SVG_NS, tag);
    for (const [key, value] of Object.entries(attrs)) el.setAttribute(key, String(value));
    return el;
}

function messageEl(text, extraClass = '') {
    const el = document.createElement('div');
    el.className = `stat-sub ${extraClass}`.trim();
    el.textContent = text;
    return el;
}

function renderSectors(sectors, status) {
    const container = $('sector-list');
    if (!container) return;

    if (!Array.isArray(sectors)) {
        container.replaceChildren(messageEl(status?.error || 'Načítám sektory...'));
        return;
    }
    if (sectors.length === 0) {
        container.replaceChildren(messageEl('Portfolio neobsahuje otevřené pozice'));
        return;
    }

    const cx = 60, cy = 60, outer = 52, inner = 30;
    const ringRadius = (outer + inner) / 2;
    const ringWidth = outer - inner;

    const svg = svgEl('svg', { viewBox: '0 0 120 120', role: 'img', 'aria-label': 'Rozložení portfolia podle sektorů' });
    svg.appendChild(svgEl('circle', {
        cx, cy, r: ringRadius, fill: 'none', stroke: 'rgba(255, 255, 255, 0.06)', 'stroke-width': ringWidth
    }));

    const legend = document.createElement('div');
    legend.className = 'sector-legend';

    let cursor = 0;
    sectors.forEach((sector, index) => {
        const percent = clamp(Number(sector.percent) || 0, 0, 100);
        const color = sectorColor(sector.name, index);

        if (percent > 0) {
            const start = cursor;
            const end = Math.min(cursor + percent, 100);
            cursor = end;
            svg.appendChild(percent >= 99.95
                ? svgEl('circle', { cx, cy, r: ringRadius, fill: 'none', stroke: color, 'stroke-width': ringWidth })
                : svgEl('path', { d: donutSlicePath(cx, cy, inner, outer, start, end), fill: color }));
        }

        const item = document.createElement('div');
        item.className = 'sector-legend-item';

        const swatch = document.createElement('span');
        swatch.className = 'sector-swatch';
        swatch.style.background = color;

        const name = document.createElement('span');
        name.className = 'sector-legend-name';
        name.textContent = sector.name;

        const value = document.createElement('span');
        value.className = 'sector-legend-percent';
        value.textContent = `${percent.toFixed(1)} %`;

        item.append(swatch, name, value);
        legend.appendChild(item);
    });

    const donut = document.createElement('div');
    donut.className = 'sector-donut';
    donut.appendChild(svg);

    const layout = document.createElement('div');
    layout.className = 'sector-chart-layout';
    layout.append(donut, legend);
    container.replaceChildren(layout);
}

function drawSP500Chart(history) {
    if (Array.isArray(history)) state.sp500History = history;

    const canvas = $('sp500-chart');
    const box = canvas && canvas.parentElement;
    if (!box) return;

    const width = box.clientWidth;
    const height = box.clientHeight;
    if (width <= 0 || height <= 0) return;

    const ratio = (window.devicePixelRatio || 1) * state.fitScale;
    canvas.width = Math.round(width * ratio);
    canvas.height = Math.round(height * ratio);

    const ctx = canvas.getContext('2d');
    ctx.setTransform(ratio, 0, 0, ratio, 0, 0);
    ctx.clearRect(0, 0, width, height);

    const values = state.sp500History.map(item => item.value).filter(Number.isFinite);
    if (values.length < 2) return;

    const min = Math.min(...values);
    const range = Math.max(...values) - min || 1;
    const padX = 4, padTop = 8, padBottom = 6;
    const chartW = width - padX * 2;
    const chartH = height - padTop - padBottom;

    const points = values.map((value, i) => ({
        x: padX + (i / (values.length - 1)) * chartW,
        y: padTop + chartH - ((value - min) / range) * chartH
    }));

    const rgb = values[values.length - 1] >= values[0] ? '50, 190, 130' : '239, 100, 100';

    const gradient = ctx.createLinearGradient(0, 0, 0, height);
    gradient.addColorStop(0, `rgba(${rgb}, 0.28)`);
    gradient.addColorStop(1, `rgba(${rgb}, 0.02)`);

    ctx.beginPath();
    ctx.moveTo(points[0].x, height);
    points.forEach(p => ctx.lineTo(p.x, p.y));
    ctx.lineTo(points[points.length - 1].x, height);
    ctx.closePath();
    ctx.fillStyle = gradient;
    ctx.fill();

    ctx.beginPath();
    points.forEach((p, i) => (i === 0 ? ctx.moveTo(p.x, p.y) : ctx.lineTo(p.x, p.y)));
    ctx.strokeStyle = `rgb(${rgb})`;
    ctx.lineWidth = 2;
    ctx.lineJoin = 'round';
    ctx.lineCap = 'round';
    ctx.stroke();

    const last = points[points.length - 1];
    ctx.beginPath();
    ctx.arc(last.x, last.y, 3, 0, Math.PI * 2);
    ctx.fillStyle = `rgb(${rgb})`;
    ctx.fill();
}

function renderSP500(data, status) {
    if (!data) {
        setText('sp500-val', status?.error ? 'Nedostupné' : 'Načítám...');
        return;
    }
    setText('sp500-val', `${numberFormat.format(data.price)} bodů`);
    setChange('sp500-1d', data.change_1d);
    setChange('sp500-7d', data.change_7d);
    setText('sp500-high', `${numberFormat.format(data.high_52w)} (${formatPercent(data.from_high, 1)})`);
    drawSP500Chart(data.history);
}

const newsKey = item => item ? `${item.link || ''}|${item.title}|${item.description || ''}` : '';

function createNewsSlide(title, description) {
    const slide = document.createElement('div');
    slide.className = 'news-slide';

    const headline = document.createElement('div');
    headline.className = 'news-headline';
    headline.textContent = title;

    const desc = document.createElement('div');
    desc.className = 'news-desc';
    desc.textContent = description || '';

    slide.append(headline, desc);
    return slide;
}

function showNews(prefix) {
    const feed = state.news[prefix];
    const stack = $(`${prefix}-stack`);
    if (!feed || !stack) return;

    stack.querySelectorAll('.news-slide').forEach((slide, i) => {
        slide.classList.toggle('is-active', i === feed.index);
    });
    $(`${prefix}-dots`)?.querySelectorAll('.news-dot').forEach((dot, i) => {
        dot.classList.toggle('is-active', i === feed.index);
    });

    const item = feed.items[feed.index];
    setText(`${prefix}-time`, formatRelativeTime(item?.published) || 'Aktuální zpráva');

    const link = $(`${prefix}-link`);
    if (link) {
        if (item?.link && /^https?:\/\//i.test(item.link)) {
            link.href = item.link;
            link.hidden = false;
        } else {
            link.removeAttribute('href');
            link.hidden = true;
        }
    }
}

function renderNewsCard(prefix, data, status) {
    const stack = $(`${prefix}-stack`);
    if (!stack) return;

    const items = (Array.isArray(data) ? data : data ? [data] : []).filter(item => item?.title);
    const feed = state.news[prefix] ||= { items: [], index: 0 };

    if (!items.length) {
        if (status?.error && !feed.items.length) {
            const slide = createNewsSlide('Zprávy nejsou dostupné', status.error);
            slide.classList.add('is-active');
            stack.replaceChildren(slide);
        }
        return;
    }

    const unchanged = items.length === feed.items.length
        && items.every((item, i) => newsKey(item) === newsKey(feed.items[i]));

    if (!unchanged) {
        const currentKey = newsKey(feed.items[feed.index]);
        const keptIndex = items.findIndex(item => newsKey(item) === currentKey);
        feed.items = items;
        feed.index = Math.max(keptIndex, 0);

        stack.replaceChildren(...items.map(item => createNewsSlide(item.title, item.description)));

        const dots = $(`${prefix}-dots`);
        if (dots) {
            dots.replaceChildren(...(items.length > 1 ? items.map(() => {
                const dot = document.createElement('span');
                dot.className = 'news-dot';
                return dot;
            }) : []));
        }
    }

    showNews(prefix);
}

function rotateNews(prefix) {
    const feed = state.news[prefix];
    if (!feed || feed.items.length < 2) return;
    feed.index = (feed.index + 1) % feed.items.length;
    showNews(prefix);
}

function renderAIBrief(text, status) {
    const el = $('ai-brief-text');
    if (text) {
        el.textContent = text;
        el.classList.remove('muted');
    } else if (status?.error) {
        el.textContent = status.error;
        el.classList.add('muted');
    }
    setText('ai-brief-time', status?.updated ? `· ${timeFormatter.format(new Date(status.updated))}` : '');
}

const RAIN_THRESHOLD = 20;

function el(tag, className, text) {
    const node = document.createElement(tag);
    if (className) node.className = className;
    if (text !== undefined && text !== null) node.textContent = text;
    return node;
}

const formatTemp = value => typeof value === 'number' ? `${Math.round(value)}°` : '--';
const formatRain = value => typeof value === 'number' && value >= RAIN_THRESHOLD ? `💧 ${value} %` : '';

function weatherHour(label, icon, temp, rain, isNow = false) {
    const hour = el('div', isNow ? 'weather-hour is-now' : 'weather-hour');
    hour.append(
        el('span', 'weather-hour-time', label),
        el('span', 'weather-icon', icon),
        el('span', 'weather-hour-temp', formatTemp(temp)),
        el('span', 'weather-rain', formatRain(rain))
    );
    return hour;
}

function renderForecast(data) {
    const hourly = $('weather-hourly');
    const daily = $('weather-daily');
    if (!hourly || !daily) return;

    const hours = Array.isArray(data.hourly) ? data.hourly : [];
    hourly.replaceChildren(
        weatherHour('Teď', data.icon, data.temp, data.rain, true),
        ...hours.map(h => weatherHour(h.time, h.icon, h.temp, h.rain))
    );

    const days = Array.isArray(data.daily) ? data.daily : [];
    daily.replaceChildren(...days.map(day => {
        const row = el('div', 'weather-day');
        row.title = day.desc || '';
        const temps = el('span', 'weather-day-temps');
        temps.append(
            el('span', 'weather-day-max', formatTemp(day.max)),
            document.createTextNode(' / '),
            el('span', 'weather-day-min', formatTemp(day.min))
        );
        row.append(
            el('span', 'weather-day-label', day.label),
            el('span', 'weather-icon', day.icon),
            temps,
            el('span', 'weather-rain', formatRain(day.rain))
        );
        return row;
    }));

    const sun = [data.sunrise && `☀ ${data.sunrise}`, data.sunset && `☾ ${data.sunset}`].filter(Boolean);
    setText('weather-sun', sun.join('   '));
}

const rateFormat = new Intl.NumberFormat('cs-CZ', { minimumFractionDigits: 2, maximumFractionDigits: 2 });
const fxDateFormatter = new Intl.DateTimeFormat('cs-CZ', { day: 'numeric', month: 'numeric', year: 'numeric' });

function renderFx(data) {
    const box = $('fx-rates');
    if (!box || !data) return;
    const rates = Array.isArray(data.rates) ? data.rates.filter(r => typeof r.rate === 'number') : [];
    if (!rates.length) return;

    box.replaceChildren(...rates.map(r => {
        const row = el('div', 'fx-row');
        const change = el('span', 'fx-change');
        if (typeof r.change === 'number') {
            change.textContent = formatPercent(r.change);
            change.classList.add(r.change >= 0 ? 'pos' : 'neg');
        }
        row.append(el('span', 'fx-code', r.code), el('span', 'fx-rate', `${rateFormat.format(r.rate)} Kč`), change);
        return row;
    }));

    const day = data.date ? new Date(`${data.date}T12:00:00`) : null;
    box.title = day && !Number.isNaN(day.getTime())
        ? `Kurz ČNB k ${fxDateFormatter.format(day)}, změna proti předchozímu dni`
        : 'Kurz ČNB';
    box.hidden = false;
}

function formatMoney(value, currency) {
    const digits = Math.abs(value) < 100 ? 2 : 0;
    try {
        return new Intl.NumberFormat('cs-CZ', {
            style: 'currency',
            currency: currency || 'CZK',
            minimumFractionDigits: digits,
            maximumFractionDigits: digits
        }).format(value);
    } catch {
        return `${new Intl.NumberFormat('cs-CZ', { maximumFractionDigits: digits }).format(value)} ${currency || ''}`.trim();
    }
}

function renderDividends(data) {
    const box = $('t212-dividends');
    if (!box || !data || typeof data.year_total !== 'number') return;

    setText('div-year-label', `Dividendy ${data.year}`);
    setText('div-year', formatMoney(data.year_total, data.currency));
    $('div-year').parentElement.title =
        `Výplat v roce ${data.year}: ${data.year_count} · za posledních 12 měsíců ${formatMoney(data.last_12m, data.currency)}`;

    const last = data.last;
    const lastEl = $('div-last');
    if (last) {
        lastEl.textContent = `${last.ticker} · ${formatMoney(last.amount, data.currency)}`;
        const day = new Date(`${last.date}T12:00:00`);
        lastEl.parentElement.title = Number.isNaN(day.getTime()) ? '' : `Vyplaceno ${fxDateFormatter.format(day)}`;
    } else {
        lastEl.textContent = '--';
        lastEl.parentElement.title = '';
    }
    box.hidden = false;
}

function renderWeather(data, status) {
    if (data) {
        setText('weather-temp', `${data.temp}°C`);
        setText('weather-desc', data.desc);
        renderForecast(data);
    } else if (status?.error) {
        setText('weather-desc', 'Počasí nedostupné');
        const daily = $('weather-daily');
        if (daily && !daily.querySelector('.weather-day')) {
            daily.replaceChildren(el('div', 'stat-sub stat-sub-left', status.error));
        }
    }
}

function dayLabel(diff) {
    if (diff === 1) return 'ZA 1 DEN';
    if (diff >= 2 && diff <= 4) return `ZA ${diff} DNY`;
    return `ZA ${diff} DNÍ`;
}

function renderCalendar(events, status) {
    const container = $('calendar-list');
    if (!container) return;

    if (!Array.isArray(events)) {
        container.replaceChildren(messageEl(status?.error || 'Načítám události...', 'stat-sub-left'));
        return;
    }

    const today = zonedDayUTC();
    const tomorrow = today + DAY_MS;
    const weekday = new Date(today).getUTCDay();
    const saturday = today + (weekday === 0 ? -1 : 6 - weekday) * DAY_MS;
    const sunday = saturday + DAY_MS;

    const items = events
        .filter(ev => ev && ev.start_date && ev.end_date)
        .map(ev => {
            const start = isoDayUTC(ev.start_date);
            const end = isoDayUTC(ev.end_date);
            let label, status;
            if (start <= today && end >= today) {
                label = 'DNES';
                status = 'today';
            } else if (start <= tomorrow && end >= tomorrow) {
                label = 'ZÍTRA';
                status = 'tomorrow';
            } else {
                label = dayLabel(Math.round((start - today) / DAY_MS));
                status = 'future';
            }
            return { ...ev, start, end, label, status };
        });

    const overlaps = (from, to) => items.filter(ev => ev.start <= to && ev.end >= from).length;

    const summary = document.createElement('div');
    summary.className = 'calendar-summary';
    for (const stat of [
        { count: overlaps(today, today), label: 'Dnes' },
        { count: overlaps(tomorrow, tomorrow), label: 'Zítra' },
        { count: overlaps(saturday, sunday), label: 'Víkend' }
    ]) {
        const box = document.createElement('div');
        const number = document.createElement('strong');
        number.textContent = stat.count;
        const label = document.createElement('span');
        label.textContent = stat.label;
        box.append(number, label);
        summary.appendChild(box);
    }

    const children = [summary];
    if (items.length === 0) {
        children.push(messageEl('Žádné nadcházející události', 'stat-sub-left'));
    }
    for (const ev of items) {
        const item = document.createElement('div');
        item.className = `calendar-item ${ev.status}`;

        const badge = document.createElement('div');
        badge.className = 'calendar-item-badge';
        badge.textContent = ev.label;

        const title = document.createElement('div');
        title.className = 'calendar-item-title';
        title.textContent = ev.title;

        const time = document.createElement('div');
        time.className = 'calendar-item-time';
        time.textContent = ev.time;

        item.append(badge, title, time);
        children.push(item);
    }
    container.replaceChildren(...children);
}

function renderExternal(data) {
    const status = data.status || {};
    state.sourceStatus = status;

    const steps = [
        () => renderWeather(data.weather, status.weather),
        () => renderSectors(data.trading212_sectors, status.trading212_sectors),
        () => renderNewsCard('news', data.news, status.news),
        () => renderNewsCard('stock', data.stock_news, status.stock_news),
        () => renderAIBrief(data.ai_brief, status.ai_brief),
        () => renderSP500(data.sp500, status.sp500),
        () => renderFx(data.fx),
        () => renderDividends(data.trading212_dividends),
        () => {
            state.system = data.system || null;
        },
        () => {
            setChange('t212-alltime', data.trading212?.alltime_percent);
            setChange('t212-today', data.trading212?.today_percent);
        },
        () => renderCalendar(data.calendar, status.calendar)
    ];
    for (const step of steps) {
        try {
            step();
        } catch (err) {
            console.error('Vykreslení:', err);
        }
    }
}

async function refreshExternal() {
    try {
        renderExternal(await fetchJson('/api/external'));
        state.lastOk.external = Date.now();
        state.failing.external = false;
    } catch (err) {
        state.failing.external = true;
        console.error('External:', err);
    } finally {
        updateStatus();
        scheduleFit();
    }
}

function updateStatus() {
    const el = $('status-indicator');
    if (!el) return;

    const now = Date.now();
    const lastOk = Math.max(state.lastOk.hardware || 0, state.lastOk.external || 0);
    const serverDown = (state.failing.hardware || state.failing.external)
        && (!lastOk || now - lastOk > STALE_AFTER_MS);

    let text = '';
    let title = '';
    if (serverDown) {
        text = lastOk
            ? `⚠ Server nedostupný · data z ${timeFormatter.format(new Date(lastOk))}`
            : '⚠ Server nedostupný';
    } else {
        const failed = Object.values(state.sourceStatus).filter(s => s && s.error);
        if (failed.length) {
            text = `⚠ Nedostupné: ${failed.map(s => s.label).join(', ')}`;
            title = failed.map(s => `${s.label}: ${s.error}`).join('\n');
        }
    }

    el.hidden = !text;
    el.textContent = text;
    el.title = title;
    el.classList.toggle('offline', serverDown);

    try {
        renderSystem();
    } catch (err) {
        console.error('Vykreslení:', err);
    }
}

function formatAgo(date) {
    const minutes = Math.floor(Math.max(0, Date.now() - date.getTime()) / 60000);
    if (minutes < 1) return 'právě teď';
    if (minutes < 60) return `před ${minutes} min`;
    const hours = Math.floor(minutes / 60);
    if (hours < 24) return `před ${hours} h`;
    return `před ${Math.floor(hours / 24)} d`;
}

function validDate(value) {
    const date = value ? new Date(value) : null;
    return date && !Number.isNaN(date.getTime()) ? date : null;
}

function setSysValue(id, text, tone, title = '') {
    const node = $(id);
    if (!node) return;
    node.textContent = text;
    node.className = tone ? `sys-value is-${tone}` : 'sys-value';
    node.title = title;
}

function renderSystem() {
    const sys = state.system;
    if (!sys || !$('sys-uptime')) return;

    const version = sys.version;
    const started = validDate(sys.started);
    setText('sys-version', `commit ${version?.commit || 'neznámý'}`);
    $('sys-version').title = [
        version && `${version.commit} · ${version.subject}`,
        started && `Spuštěno ${formatAgo(started)}`
    ].filter(Boolean).join('\n');

    setSysValue('sys-uptime', state.uptime || '--');

    const apis = Object.values(state.sourceStatus || {}).filter(Boolean);
    const statuses = [...apis, sys.hardware].filter(Boolean);
    const okCount = apis.filter(s => s.ok).length;
    setSysValue(
        'sys-sources',
        `${okCount}/${apis.length} OK`,
        okCount === apis.length ? 'ok' : 'warn',
        apis.filter(s => !s.ok).map(s => `${s.label}: ${s.error || 'načítá se'}`).join('\n')
    );

    const failing = statuses.filter(s => s.error);
    if (failing.length) {
        setText('sys-error-label', 'Chyba');
        setSysValue('sys-error', failing.map(s => s.label).join(', '), 'bad',
            failing.map(s => `${s.label}: ${s.error}`).join('\n'));
        return;
    }

    const past = statuses
        .filter(s => validDate(s.last_error_at))
        .sort((a, b) => validDate(b.last_error_at) - validDate(a.last_error_at))[0];
    if (past) {
        setText('sys-error-label', 'Poslední chyba');
        setSysValue('sys-error', `${past.label} · ${formatAgo(validDate(past.last_error_at))}`, 'muted', past.last_error || '');
    } else {
        setText('sys-error-label', 'Chyby');
        setSysValue('sys-error', 'OK', 'ok', 'Od spuštění žádná chyba');
    }
}

function fitCalendar() {
    const items = [...document.querySelectorAll('#calendar-list .calendar-item')];
    items.forEach(item => { item.hidden = false; });
    const grid = document.querySelector('.dashboard-grid');
    const sidebar = document.querySelector('.sidebar-right');
    if (!grid || !sidebar || !document.documentElement.classList.contains('fit-active')) return;
    for (let i = items.length - 1; i >= 3 && sidebar.offsetHeight > grid.offsetHeight; i--) {
        items[i].hidden = true;
    }
}

function fitToScreen() {
    const root = $('fit-root');
    const html = document.documentElement;
    if (!root) return;

    if (window.innerWidth < 1200) {
        html.classList.remove('fit-active');
        fitCalendar();
        root.style.width = '';
        root.style.transform = '';
        state.fitScale = 1;
        drawSP500Chart();
        return;
    }

    html.classList.add('fit-active');
    root.style.width = '100%';
    root.style.transform = '';
    fitCalendar();

    const cs = getComputedStyle(document.body);
    const available = window.innerHeight - parseFloat(cs.paddingTop) - parseFloat(cs.paddingBottom);

    const heightAt = scale => {
        root.style.width = `${100 / scale}%`;
        return root.offsetHeight * scale;
    };

    let best = 0.4;
    if (heightAt(1) <= available) {
        best = 1;
    } else {
        let lo = 0.4;
        let hi = 1;
        for (let i = 0; i < 8; i++) {
            const mid = (lo + hi) / 2;
            if (heightAt(mid) <= available) {
                best = mid;
                lo = mid;
            } else {
                hi = mid;
            }
        }
    }

    root.style.width = `${100 / best}%`;
    root.style.transform = best < 1 ? `scale(${best})` : '';
    state.fitScale = best;
    drawSP500Chart();
}

function scheduleFit() {
    clearTimeout(state.fitTimer);
    state.fitTimer = setTimeout(() => requestAnimationFrame(fitToScreen), 150);
}

function tick() {
    updateClock();
    updateAlarms();
}

renderAlarms();
tick();
updateAnniversary();
refreshHardware();
refreshExternal();

setInterval(tick, 1000);
setInterval(updateAnniversary, 60 * 1000);
setInterval(refreshHardware, HARDWARE_INTERVAL_MS);
setInterval(refreshExternal, EXTERNAL_INTERVAL_MS);
setInterval(updateStatus, 30 * 1000);
setInterval(() => rotateNews('stock'), NEWS_ROTATE_MS);
setTimeout(() => setInterval(() => rotateNews('news'), NEWS_ROTATE_MS), NEWS_ROTATE_MS / 2);

window.addEventListener('resize', scheduleFit);

const sp500Box = document.querySelector('.sp500-chart-container');
if (sp500Box && window.ResizeObserver) {
    new ResizeObserver(() => drawSP500Chart()).observe(sp500Box);
}

if (document.fonts && document.fonts.ready) {
    document.fonts.ready.then(scheduleFit);
}
scheduleFit();
