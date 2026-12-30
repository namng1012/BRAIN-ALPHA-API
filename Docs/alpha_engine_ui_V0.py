"""Alpha Engine — interactive UI prototype based on the original HTML concept.
Run: uv run alpha_engine_ui.py [--web] [--port 8080]
Dependencies: nicegui, psutil, pywebview (desktop mode only).
No BRAIN API access. No mining or submission. All alpha statistics are demo data.
"""
from __future__ import annotations

import argparse
import os
import sys
from collections import deque
from datetime import datetime
from multiprocessing import freeze_support
from typing import Any

# Preserve CPU-only native rendering on Linux. Existing environment overrides win.
if sys.platform.startswith('linux'):
    os.environ.setdefault('PYWEBVIEW_GUI', 'qt')
    os.environ.setdefault('QTWEBENGINE_CHROMIUM_FLAGS', '--disable-gpu --disable-gpu-compositing')
    os.environ.setdefault('LIBGL_ALWAYS_SOFTWARE', '1')
    os.environ.setdefault('QT_QUICK_BACKEND', 'software')

import psutil
from nicegui import app, ui

CSS = r"""

*{box-sizing:border-box}
body{margin:0;background:#080c13;color:#e2e8f0;font-family:Inter,system-ui,-apple-system,BlinkMacSystemFont,'Segoe UI',sans-serif;font-size:14px}
 .alpha-shell{max-width:1140px;margin:24px auto 12px;background:#0b1019;border:1px solid #293242;border-radius:18px;overflow:hidden}
.header{height:68px;display:flex;align-items:center;gap:13px;padding:0 24px;border-bottom:1px solid #293242}
.brand{font-weight:750;letter-spacing:1.5px;font-size:17px}
.icon{width:19px;height:19px;fill:none;stroke:currentColor;stroke-width:1.7;stroke-linecap:round;stroke-linejoin:round;flex-shrink:0}
.header .logo{width:30px;height:30px;color:#38bdf8}
.spacer{flex:1}
.online{color:#4ade80;font-size:12px;font-weight:550;white-space:nowrap}
.header .gear{color:#94a3b8;margin-left:8px}
.layout{display:grid;grid-template-columns:218px 1fr;min-height:720px}
.sidebar{border-right:1px solid #222c3a;padding:20px 12px;display:flex;flex-direction:column;gap:8px}
.nav{display:flex;gap:12px;align-items:center;padding:13px 12px;color:#94a3b8;border-radius:7px;font-size:13px;white-space:nowrap}
.nav.active{background:#1c3044;color:#7dd3fc;font-weight:600}
.main{padding:24px;display:flex;flex-direction:column;gap:16px;min-width:0}
.section-head{display:flex;align-items:center;justify-content:space-between;gap:12px}
.section-head h1{font-size:22px;margin:0;font-weight:650;letter-spacing:-.35px}
.metrics{display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:12px}
.panel{background:#151d2b;border:1px solid #202b3b;border-radius:10px;padding:16px;min-width:0}
.metric .name{color:#94a3b8;font-size:13px}
.metric .value{font-size:32px;font-weight:650;line-height:1.3;letter-spacing:-.7px;margin:5px 0 3px;font-variant-numeric:tabular-nums}
.metric .note{color:#8290a4;font-size:12px}
.panel h2{font-size:14px;font-weight:600;margin:0 0 12px}
.chart{display:block;width:100%;height:151px}
.chart text{font-family:inherit}
.worker{display:grid;grid-template-columns:140px minmax(20px,1fr) 65px;gap:14px;align-items:center;font-size:12px;margin:11px 0}
.track{height:7px;border-radius:9px;background:#334155;overflow:hidden}
.bar{height:100%;background:#38bdf8;border-radius:9px}
.state{color:#4ade80;text-align:right}
.idle{color:#8290a4}
.logs{background:#070c13;border:1px solid #202b3b;padding:14px 16px;border-radius:10px;font:12px/1.8 ui-monospace,SFMono-Regular,Consolas,monospace;overflow:hidden}
.logs .heading{font:600 10px/1.6 system-ui;color:#8290a4;letter-spacing:1px;margin-bottom:7px}
.log-green{color:#4ade80}
.log-grey{color:#94a3b8}
.log-yellow{color:#fbbf24}
.footer{max-width:1140px;margin:0 auto 22px;font-size:11px;letter-spacing:.35px;color:#8290a4;padding:0 3px;display:flex;justify-content:space-between;gap:12px}
@media(max-width:760px){.alpha-shell{margin:10px}
.layout{grid-template-columns:160px 1fr}
.main{padding:14px}
.sidebar{padding:12px 7px}
.worker{grid-template-columns:92px 1fr 50px;gap:8px}
.footer{margin:0 12px 12px}
.metric .value{font-size:25px}
.nav{font-size:11px;gap:7px;padding:10px 7px}
.header{padding:0 14px}
}


.nicegui-content{display:block!important;padding:0!important;gap:0!important;width:100%}

body.body--dark{background:#080c13;color:#e2e8f0}

.alpha-shell{width:calc(100% - 48px)}

.alpha-shell .nav{width:100%;border:0;background:transparent;text-align:left;cursor:pointer;font-family:inherit;line-height:1.45}

.alpha-shell .nav.active{background:#1c3044;color:#7dd3fc;font-weight:600}

.alpha-shell .nav:hover:not(.active){background:#151d2b;color:#e2e8f0}

.alpha-shell .nav:focus-visible,.gear-button:focus-visible{outline:2px solid #38bdf8;outline-offset:2px}

.svg-icon{display:inline-flex;align-items:center;justify-content:center;flex:none;line-height:0}

.svg-icon svg{display:block}

.gear-button{background:transparent;border:0;padding:4px;cursor:pointer;color:#94a3b8}

.alpha-shell .section-head{min-height:27px}

.alpha-shell .track .bar{transition:width .2s ease}

.alpha-shell .online.idle{color:#8290a4}

.alpha-shell .chart-wrap{width:100%;line-height:0}

.alpha-shell .log-lines{max-height:320px;overflow-y:auto;overflow-wrap:anywhere}

.alpha-shell .compact-log{max-height:100px}

.alpha-shell .control-row{display:flex;align-items:center;gap:12px;flex-wrap:wrap}

.alpha-shell .control-row .q-field{flex:1;min-width:190px}

.alpha-shell .panel .q-field{color:#e2e8f0}

.alpha-shell .caption{color:#94a3b8;font-size:12px;line-height:1.6}

.alpha-shell .panel .q-btn{border-radius:7px;text-transform:none;font-weight:600}

.alpha-shell .placeholder{min-height:140px;display:flex;flex-direction:column;gap:10px}

.footer{width:calc(100% - 48px);flex-wrap:wrap}

@media(max-width:760px){.alpha-shell{width:calc(100% - 20px)}
.footer{width:auto}
.alpha-shell .nav{gap:7px}
}

@media(max-width:520px){.layout{grid-template-columns:54px 1fr}
.alpha-shell .nav{justify-content:center;padding:10px 5px}
.nav-text{display:none}
.metrics{grid-template-columns:1fr}
.worker{grid-template-columns:1fr 65px;gap:6px}
.worker .track{grid-row:2;grid-column:1/-1}
.main{padding:10px}
.footer{font-size:10px}
}


/* Compact, viewport-aware layout. Scroll only within a workspace when needed. */
body {font-size:12px;line-height:1.4;}
.alpha-shell {
    width:calc(100% - 16px); max-width:1440px;
    height:calc(100vh - 32px); height:calc(100dvh - 32px);
    min-height:0; margin:8px auto 0; border-radius:12px;
    display:flex; flex-direction:column;
}
.header {height:44px; flex:none; padding:0 12px; gap:8px;}
.brand {font-size:14px; letter-spacing:1px;}
.header .logo {width:24px; height:24px;}
.header .gear {margin-left:0;}
.online {font-size:10px;}
.layout {flex:1; min-height:0; grid-template-columns:154px minmax(0,1fr); grid-template-rows:minmax(0,1fr);}
.sidebar {min-height:0; padding:8px 6px; gap:3px; overflow-y:auto;}
.alpha-shell .nav {font-size:11px; gap:7px; padding:8px;}
.icon {width:16px;height:16px;}
.main {min-height:0; padding:10px; gap:8px; overflow:auto;}
.main > * {flex-shrink:0;}
.alpha-shell .section-head {min-height:22px;}
.section-head h1 {font-size:17px;line-height:1.2;}
.metrics {gap:6px;}
.panel {padding:8px 10px; border-radius:8px;}
.metric .name {font-size:11px; line-height:1.25;}
.metric .value {font-size:24px; line-height:1.1; margin:4px 0 3px;}
.metric .note {font-size:10px;line-height:1.25;}
.panel h2 {font-size:12px;line-height:1.25;margin:0 0 6px;}
.chart {height:clamp(70px, 17vh, 170px);}
.worker {grid-template-columns:105px minmax(12px,1fr) 48px; gap:8px; font-size:11px; margin:5px 0; line-height:1.3;}
.track {height:5px;}
.logs {padding:7px 10px; border-radius:8px; font-size:10px; line-height:1.45;}
.logs .heading {font-size:9px;line-height:1.3;margin-bottom:4px;}
.alpha-shell .compact-log {max-height:48px;}
.alpha-shell .log-lines:not(.compact-log) {max-height:none;}
.alpha-shell .control-row {gap:8px;}
.alpha-shell .control-row .q-field {min-width:140px;}
.alpha-shell .caption {font-size:11px;line-height:1.4;}
.footer {width:calc(100% - 20px);max-width:1440px;margin:0 auto;height:24px;align-items:center;gap:8px;font-size:9px;line-height:1.2;flex-wrap:nowrap;}
.footer > * {white-space:nowrap;}
.footer > :last-child {overflow:hidden;text-overflow:ellipsis;}
.overview-page > .metrics {grid-template-columns:repeat(4,minmax(0,1fr));}
.overview-page > .metrics .metric {padding:7px 8px;}
@media (min-width:1000px) and (min-height:720px) {
    .layout {grid-template-columns:190px minmax(0,1fr);}
    .main {padding:16px;gap:12px;}
    .header {height:54px;}
    .panel {padding:14px;}
    .overview-page > .metrics .metric {padding:12px;}
    .metric .value {font-size:30px;}
    .alpha-shell .nav {font-size:13px;padding:11px;}
    .worker {margin:9px 0;}
}
@media (max-height:560px) {
    .header {height:38px;}
    .main {padding:7px;gap:5px;}
    .alpha-shell .nav {padding:6px 7px;}
    .sidebar {gap:2px;}
    .section-head h1 {font-size:15px;}
    .panel {padding:6px 8px;}
    .overview-page > .metrics .metric {padding:5px 6px;}
    .metric .name {font-size:10px;}
    .metric .value {font-size:20px;margin:2px 0;}
    .metric .note {font-size:9px;}
    .chart {height:clamp(48px, 14vh, 72px);}
    .panel h2 {margin-bottom:4px;}
    .worker {margin:3px 0;font-size:10px;}
    .logs {padding:5px 8px;}
}
@media (max-height:460px) {
    .alpha-shell {height:calc(100vh - 26px);height:calc(100dvh - 26px);margin-top:5px;}
    .header {height:34px;}
    .footer {height:21px;}
    .main {padding:5px;gap:4px;}
    .panel {padding:5px 7px;}
    .chart {height:48px;}
    .worker {margin:2px 0;}
    .logs {padding:4px 7px;}
}
@media (max-width:720px) {
    .layout {grid-template-columns:128px minmax(0,1fr);}
    .alpha-shell .nav {padding-left:5px;padding-right:5px;gap:5px;font-size:10px;}
    .overview-page > .metrics .metric {padding-left:5px;padding-right:5px;}
    .metric .name {font-size:10px;}
    .metric .note {font-size:9px;}
    .footer > :last-child {display:none;}
}
@media (max-width:520px) {
    .layout {grid-template-columns:44px minmax(0,1fr);}
    .alpha-shell .nav {justify-content:center;}
    .overview-page > .metrics {grid-template-columns:repeat(2,minmax(0,1fr));}
    .worker {grid-template-columns:86px minmax(12px,1fr) 44px;}
    .worker .track {grid-row:auto;grid-column:auto;}
    .footer {font-size:8px;}
}

"""

ICONS = {'orbit': '<circle cx="12" cy="12" r="3"/><ellipse cx="12" cy="12" rx="11" ry="5" transform="rotate(45 12 12)"/><ellipse cx="12" cy="12" rx="11" ry="5" transform="rotate(-45 12 12)"/>', 'dashboard': '<rect x="3" y="3" width="7" height="9" rx="1"/><rect x="14" y="3" width="7" height="5" rx="1"/><rect x="14" y="12" width="7" height="9" rx="1"/><rect x="3" y="16" width="7" height="5" rx="1"/>', 'cpu': '<rect x="5" y="5" width="14" height="14" rx="2"/><rect x="9" y="9" width="6" height="6" rx="1"/><path d="M9 3v2m6-2v2M9 19v2m6-2v2M3 9h2m-2 6h2m14-6h2m-2 6h2"/>', 'activity': '<path d="M2 12h5l3-8 4 16 3-8h5"/>', 'database': '<ellipse cx="12" cy="5" rx="8" ry="3"/><path d="M4 5v14a8 3 0 0 0 16 0V5M4 12a8 3 0 0 0 16 0"/>', 'send': '<path d="m22 2-7 20-4-9-9-4 20-7ZM22 2 11 13"/>', 'network': '<rect x="9" y="2" width="6" height="6" rx="1"/><rect x="2" y="16" width="6" height="6" rx="1"/><rect x="16" y="16" width="6" height="6" rx="1"/><path d="M12 8v4M5 16v-4h14v4"/>', 'terminal': '<path d="m4 6 6 6-6 6m9 0h7"/>', 'settings': '<circle cx="12" cy="12" r="3"/><path d="M12 2v3m0 14v3M2 12h3m14 0h3M5 5l2 2m10 10 2 2M5 19l2-2M17 7l2-2"/><circle cx="12" cy="12" r="8"/>'}

CHART = '<svg class="chart" viewBox="0 0 640 151" preserveAspectRatio="none" role="img" aria-label="Illustrative simulation throughput trend"><defs><linearGradient id="chart-fill" x1="0" x2="0" y1="0" y2="1"><stop stop-color="#38bdf8" stop-opacity=".19"/><stop offset="1" stop-color="#38bdf8" stop-opacity=".025"/></linearGradient></defs><g stroke="#334155" stroke-dasharray="3 6"><path d="M10 12H630 M10 54H630 M10 96H630 M10 138H630"/></g><path d="M10 135 L43 125 L78 131 L111 96 L146 111 L180 78 L214 95 L248 70 L283 84 L318 45 L352 60 L387 30 L421 58 L455 39 L490 52 L524 17 L558 33 L592 11 L630 5 V145 H10Z" fill="url(#chart-fill)"/><path d="M10 135 L43 125 L78 131 L111 96 L146 111 L180 78 L214 95 L248 70 L283 84 L318 45 L352 60 L387 30 L421 58 L455 39 L490 52 L524 17 L558 33 L592 11 L630 5" stroke="#38bdf8" stroke-width="2.4" fill="none" stroke-linejoin="round" stroke-linecap="round" vector-effect="non-scaling-stroke"/></svg>'

NAV = {
    'Overview': 'dashboard', 'Generator': 'cpu', 'Simulations': 'activity',
    'Alpha Library': 'database', 'Submission': 'send', 'Evolve': 'network',
    'System Logs': 'terminal', 'Settings': 'settings',
}
MODES = ('regular', 'theme', 'theme-regular', 'spa-regular')
METRICS = (
    ('Generated', '12,480', '+240 today'),
    ('Simulated', '10,824', '86.7% completed'),
    ('Valid candidates', '183', '1.69% yield'),
    ('Submitted', '42', 'Confirmed'),
)

# Keep native window configuration at module scope for multiprocessing.
app.native.window_args['min_size'] = (640, 480)
app.native.window_args['resizable'] = True


def block(classes='', tag='div'):
    return ui.element(tag).classes(classes)


def label(value, classes=''):
    return ui.label(value).classes(classes)


def icon(name, extra=''):
    svg = (f'<svg class="icon {extra}" viewBox="0 0 24 24" '
           f'aria-hidden="true">{ICONS[name]}</svg>')
    # Only trusted SVG literals from the original local design are used.
    return ui.html(svg, sanitize=False).classes('svg-icon')


@ui.page('/')
def dashboard():
    ui.add_head_html(f'<style>{CSS}</style>')
    selected = 'Overview'
    selected_mode: str = MODES[0]
    workers: dict[str, int] = dict(zip(MODES, (85, 62, 40, 0), strict=True))
    events = deque([
        ('23:04:01 [SIM] Simulation completed', 'log-green'),
        ('23:04:03 [GEN] Candidate generated', 'log-grey'),
        ('23:04:05 [API] Rate limit — Backoff', 'log-yellow'),
    ], maxlen=200)
    nav_buttons = {}

    def add_event(message, color='log-grey'):
        events.append((f'{datetime.now():%H:%M:%S} {message}', color))

    def title(text, with_state=False):
        with block('section-head'):
            with block('', 'h1'):
                label(text)
            if with_state:
                active = any(workers.values())
                label('●  Running' if active else '●  Idle',
                      'online' if active else 'online idle')

    def heading(text):
        with block('', 'h2'):
            label(text)

    def draw_logs(compact=False):
        with block('logs'):
            label('LIVE EVENT STREAM', 'heading')
            with block('log-lines compact-log' if compact else 'log-lines'):
                for message, color in list(events)[-3:] if compact else events:
                    label(message, color)
                if not events:
                    label('No events.', 'log-grey')

    def draw_workers():
        with block('panel', 'section'):
            heading('Active workers')
            for mode, progress in workers.items():
                with block('worker'):
                    label(mode)
                    with block('track'):
                        if progress:
                            block('bar').style(f'width:{progress}%')
                    label('Running' if progress else 'Idle',
                          'state' if progress else 'state idle')

    def overview():
        title('Research overview', with_state=True)
        with block('metrics'):
            for name, value, note in METRICS:
                with block('panel metric'):
                    label(name, 'name')
                    label(value, 'value')
                    label(note, 'note')
        with block('panel', 'section'):
            heading('Simulation throughput')
            ui.html(CHART, sanitize=False).classes('chart-wrap')
        draw_workers()
        draw_logs(compact=True)

    def set_mode(event):
        nonlocal selected_mode
        selected_mode = event.value
        render_page()

    def control(start):
        if start:
            workers[selected_mode] = 25
            add_event(f'[DEMO] Started {selected_mode}', 'log-green')
        else:
            workers[selected_mode] = 0
            add_event(f'[DEMO] Stopped {selected_mode}', 'log-yellow')
        render_page()

    def generator():
        title('Generator', with_state=True)
        with block('panel'):
            heading('Generation control')
            label('Demo controls only — no BRAIN requests are made.', 'caption')
            with block('control-row').style('margin-top:16px'):
                ui.select(list(MODES), value=selected_mode, label='Generation mode',
                          on_change=set_mode).props('outlined dense dark')
                start = ui.button('Start', icon='play_arrow', on_click=lambda: control(True),
                                  color='light-blue-8').props('unelevated')
                stop = ui.button('Stop', icon='stop', on_click=lambda: control(False),
                                 color='red-8').props('outline')
                if workers[selected_mode]:
                    start.disable()
                else:
                    stop.disable()
        draw_workers()
        draw_logs(compact=True)

    def clear_logs():
        events.clear()
        render_page()

    def logs_page():
        title('System logs')
        with block('control-row'):
            ui.button('Clear demo logs', icon='delete_outline', on_click=clear_logs).props('flat')
        draw_logs()

    def settings():
        title('Settings')
        with block('panel'):
            heading('System resources')
            label('Live measurements via psutil. No credentials are collected.', 'caption')
            with block('metrics').style('margin-top:16px'):
                with block('panel metric'):
                    label('CPU usage', 'name')
                    cpu = label('—', 'value')
                    cpu_bar = ui.linear_progress(value=0, color='light-blue-5', size='7px')
                    label(f'{psutil.cpu_count() or 0} logical cores', 'note')
                with block('panel metric'):
                    label('RAM usage', 'name')
                    ram = label('—', 'value')
                    ram_bar = ui.linear_progress(value=0, color='teal-4', size='7px')
                    ram_note = label('—', 'note')
            # Store the current resource widgets so the page-level timer can update them.
            resource_widgets.extend([cpu, ram, cpu_bar, ram_bar, ram_note])
        with block('panel'):
            heading('Application mode')
            label('Local UI prototype · no mining, simulation, submission or persistence.', 'caption')

    def placeholder():
        descriptions = {
            'Simulations': 'Simulation queue, batch status, API backoff and retry history.',
            'Alpha Library': 'Search and inspect expressions, Sharpe, Fitness, Turnover and PnL.',
            'Submission': 'Review validation checks, candidates and submission history.',
            'Evolve': 'Inspect reward statistics, sampling weights and dataset hierarchy.',
        }
        title(selected)
        with block('panel placeholder'):
            heading(f'{selected} workspace')
            label(descriptions[selected], 'caption')
            label('Not connected to the existing engine in this prototype.', 'caption')

    def render_page():
        resource_widgets.clear()
        main.clear()
        if selected == 'Overview':
            main.classes(add='overview-page')
        else:
            main.classes(remove='overview-page')
        for name, button in nav_buttons.items():
            if name == selected:
                button.classes(add='active')
            else:
                button.classes(remove='active')
        with main:
            if selected == 'Overview':
                overview()
            elif selected == 'Generator':
                generator()
            elif selected == 'System Logs':
                logs_page()
            elif selected == 'Settings':
                settings()
            else:
                placeholder()

    def navigate(name):
        nonlocal selected
        if selected != name:
            selected = name
            render_page()

    resource_widgets = []
    with block('alpha-shell'):
        with block('header', 'header'):
            icon('orbit', 'logo')
            label('ALPHA ENGINE', 'brand')
            block('spacer')
            label('●  Demo connected', 'online')
            with block('gear-button', 'button').props('type=button aria-label="Settings"').on(
                    'click', lambda: navigate('Settings')):
                icon('settings', 'gear')
        with block('layout'):
            with block('sidebar', 'aside'):
                for name, glyph in NAV.items():
                    button = block('nav', 'button').props('type=button')
                    button.on('click', lambda _, name=name: navigate(name))
                    button.tooltip(name)
                    with button:
                        icon(glyph)
                        label(name, 'nav-text')
                    nav_buttons[name] = button
            main = block('main', 'main')
    with block('footer', 'footer'):
        label('ALPHA ENGINE / UI DESIGN CONCEPT')
        resources = label('CPU —  ·  RAM —')
        label('Illustrative alpha data · Local resources live')

    psutil.cpu_percent(interval=None)

    def update_resources():
        cpu = psutil.cpu_percent(interval=None)
        ram = psutil.virtual_memory()
        resources.set_text(f'CPU {cpu:.1f}%  ·  RAM {ram.percent:.1f}%')
        if resource_widgets:
            cpu_text, ram_text, cpu_bar, ram_bar, ram_note = resource_widgets
            cpu_text.set_text(f'{cpu:.1f}%')
            ram_text.set_text(f'{ram.percent:.1f}%')
            cpu_bar.set_value(cpu / 100)
            ram_bar.set_value(ram.percent / 100)
            ram_note.set_text(f'{ram.used / 1024**3:.2f} / {ram.total / 1024**3:.2f} GiB')

    render_page()
    ui.timer(1.0, update_resources)


def main():
    parser = argparse.ArgumentParser(description='Alpha Engine UI prototype')
    parser.add_argument('--web', action='store_true', help='Open browser instead of desktop')
    parser.add_argument('--port', type=int, default=8080, help='Browser mode port')
    args = parser.parse_args()
    options: dict[str, Any] = dict(title='Alpha Engine', host='127.0.0.1', dark=True, reload=False)
    if args.web:
        ui.run(port=args.port, **options)
    else:
        ui.run(native=True, window_size=(850, 600), **options)


if __name__ == '__main__':
    freeze_support()
    main()
