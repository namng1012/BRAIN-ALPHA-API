"""Alpha Engine — visual shell prototype.
Run: uv run alpha_engine_ui.py [--web] [--port 8080]
Dependencies: nicegui, psutil, pywebview (desktop mode only).
No engine, BRAIN API, webmail, service or storage integration.
All alpha statistics, states and operational controls are demo placeholders.
"""
from __future__ import annotations

import argparse
import os
import sys
from collections.abc import Generator
from contextlib import contextmanager
from multiprocessing import freeze_support

# Preserve CPU-only native rendering on Linux. Existing environment overrides win.
if sys.platform.startswith('linux'):
    os.environ.setdefault('PYWEBVIEW_GUI', 'qt')
    os.environ.setdefault('QTWEBENGINE_CHROMIUM_FLAGS', '--disable-gpu --disable-gpu-compositing')
    os.environ.setdefault('LIBGL_ALWAYS_SOFTWARE', '1')
    os.environ.setdefault('QT_QUICK_BACKEND', 'software')

import psutil
from nicegui import app, ui
from nicegui.element import Element

CSS = r"""
*{box-sizing:border-box}
body{margin:0;background:#0b1019;color:#e2e8f0;font-family:Inter,system-ui,-apple-system,BlinkMacSystemFont,'Segoe UI',sans-serif;font-size:12px;line-height:1.4}
body.body--dark{background:#0b1019;color:#e2e8f0}
.nicegui-content{display:block!important;padding:0!important;gap:0!important;width:100%}

.alpha-shell{width:calc(100% - 16px);max-width:1440px;height:calc(100dvh - 32px);min-height:0;margin:8px auto 0;
  background:#0b1019;border:1px solid #293242;border-radius:12px;overflow:hidden;display:flex;flex-direction:column}
.ae-header{height:42px;flex:none;display:flex;align-items:center;gap:8px;padding:0 12px;border-bottom:1px solid #293242;background:#0b1019}
.ae-brand{font-weight:700;letter-spacing:.9px;font-size:13px;white-space:nowrap;color:#e2e8f0}
.ae-logo{width:22px;height:22px;color:#38bdf8}
.ae-spacer{flex:1;min-width:4px}
.ae-pill{font-size:10px;font-weight:600;padding:3px 8px;border-radius:5px;border:1px solid #293242;background:#151d2b;color:#94a3b8;white-space:nowrap}
.ae-pill.ready{border-color:#1e4d3b;color:#4ade80}
.ae-pill.maintenance{border-color:#6b4b1f;color:#fbbf24}
.ae-pill.notready{border-color:#3a4a5e;color:#94a3b8}
.ae-demo-select{min-width:158px;max-width:185px}
.ae-demo-select .q-field__control{min-height:26px;height:26px;padding:0 6px}
.ae-demo-select .q-field__native{font-size:10px;color:#94a3b8}
.ae-header .gear-button{background:transparent;border:0;padding:4px;cursor:pointer;color:#94a3b8;line-height:0}
.ae-header .gear-button:hover{color:#38bdf8}
.ae-header .gear-button:focus-visible,.ae-nav:focus-visible,.ae-btn:focus-visible,.ae-tab:focus-visible{outline:2px solid #38bdf8;outline-offset:2px}
.svg-icon{display:inline-flex;align-items:center;justify-content:center;flex:none;line-height:0}
.svg-icon svg{display:block}
.icon{width:16px;height:16px;fill:none;stroke:currentColor;stroke-width:1.7;stroke-linecap:round;stroke-linejoin:round}

.ae-field.q-field--standard .q-field__before,.ae-field.q-field--standard .q-field__after,
.ae-field.q-field--standard .q-field__prepend,.ae-field.q-field--standard .q-field__append{padding-top:0}
.ae-field .q-field__native{color:#e2e8f0}
.ae-field.q-field--standard .q-field__label{top:14px;transform:translateY(-50%);transform-origin:left top;font-size:10px}
.ae-field.q-field--standard.q-field--float .q-field__label,
.ae-field.q-field--standard.q-field--focused .q-field__label{top:3px;transform:scale(.75) translateY(0)}
.ae-field.q-field--outlined .q-field__control{padding-top:0;padding-bottom:0;padding-left:8px}
.ae-field.q-field--outlined .q-field__control:before,
.ae-field.q-field--outlined .q-field__control:after{border-color:#334155;opacity:1}
.ae-field.q-field--outlined.q-field--focused .q-field__control:before,
.ae-field.q-field--outlined.q-field--focused .q-field__control:after{border-color:#38bdf8}
.ae-field.q-field--outlined.q-field--disabled .q-field__control:before,
.ae-field.q-field--outlined.q-field--disabled .q-field__control:after{border-color:#243040}
.ae-field.q-field--outlined .q-field__label,
.ae-field.q-field--outlined.q-field--float .q-field__label,
.ae-field.q-field--outlined.q-field--focused .q-field__label{top:2px;transform:scale(.75) translateY(0);transform-origin:left top;font-size:10px}
.ae-field.q-field--outlined .q-field__control-container{padding-top:12px;padding-bottom:0}
.ae-field.q-field--outlined .q-field__native{min-height:18px;padding-top:0;padding-bottom:0;line-height:18px;align-items:flex-end}
.ae-demo-select .q-field__label{display:none}

.ae-layout{flex:1;min-height:0;display:grid;grid-template-columns:158px minmax(0,1fr);grid-template-rows:minmax(0,1fr)}
.ae-sidebar{border-right:1px solid #222c3a;padding:7px 5px;display:flex;flex-direction:column;gap:2px;min-height:0;overflow-y:auto}
.ae-nav-group{display:flex;flex-direction:column;gap:2px}
.ae-group-toggle{width:100%;min-width:0;flex:none;border:0;background:transparent;text-align:left;cursor:pointer;font-family:inherit;font-size:10px;
  font-weight:600;color:#64748b;display:flex;align-items:center;gap:5px;
  padding:6px 7px 3px;border-radius:5px;white-space:nowrap;line-height:1.3}
.ae-group-toggle:hover{color:#cbd5e1;background:#151d2b}
.ae-group-arrow{width:0;height:0;flex:none;border-left:3.5px solid transparent;border-right:3.5px solid transparent;
  border-top:5px solid #64748b;transition:transform .12s ease}
.ae-group-toggle:hover .ae-group-arrow{border-top-color:#cbd5e1}
.ae-group-toggle.collapsed .ae-group-arrow{transform:rotate(-90deg)}
.ae-group-items{display:flex;flex-direction:column;gap:2px;padding-left:6px;margin-left:6px;border-left:1px solid #223043}
.ae-group-items.hidden{display:none}
.ae-nav{width:100%;border:0;background:transparent;text-align:left;cursor:pointer;font-family:inherit;font-size:11px;color:#94a3b8;
  padding:7px 7px;border-radius:6px;display:flex;align-items:center;gap:7px;white-space:nowrap;line-height:1.3}
.ae-nav.active{background:#1c3044;color:#7dd3fc;font-weight:600}
.ae-nav:hover:not(.active){background:#151d2b;color:#e2e8f0}
.ae-main{min-height:0;padding:9px 10px;display:flex;flex-direction:column;gap:7px;overflow:auto}
.ae-main>*{flex-shrink:0}

.ae-title{display:flex;align-items:center;justify-content:space-between;gap:8px;min-height:22px}
.ae-title h1{font-size:16px;font-weight:650;letter-spacing:-.2px;margin:0;line-height:1.2}
.ae-sub{color:#94a3b8;font-size:10px;white-space:nowrap}
.ae-card{background:#151d2b;border:1px solid #202b3b;border-radius:8px;padding:8px 10px;min-width:0}
.ae-card h2{font-size:11px;font-weight:600;margin:0 0 6px;color:#e2e8f0;line-height:1.3}
.ae-caption{color:#94a3b8;font-size:10px;line-height:1.4}
.ae-demo-tag{color:#7dd3fc;font-size:9px;border:1px solid #214766;border-radius:4px;padding:1px 5px;white-space:nowrap}
.ae-headrow{display:flex;align-items:center;justify-content:space-between;gap:8px;margin-bottom:6px}
.ae-headrow h2{margin:0}
.ae-grid-4{display:grid;grid-template-columns:repeat(4,minmax(0,1fr));gap:6px}
.ae-grid-3{display:grid;grid-template-columns:repeat(3,minmax(0,1fr));gap:6px}
.ae-grid-2{display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:6px}
.ae-metric .ae-name{color:#94a3b8;font-size:10px;line-height:1.25}
.ae-metric .ae-value{font-size:22px;font-weight:650;line-height:1.1;margin:3px 0 2px;font-variant-numeric:tabular-nums;color:#e2e8f0}
.ae-metric .ae-note{color:#8290a4;font-size:9px;line-height:1.25}
.ae-kv{display:flex;justify-content:space-between;gap:6px;font-size:10px;padding:2px 0;color:#94a3b8}
.ae-kv strong{color:#e2e8f0;font-weight:550;text-align:right}
.ae-bar{height:5px;border-radius:6px;background:#334155;overflow:hidden;margin:5px 0}
.ae-bar>div{height:100%;background:#38bdf8;border-radius:6px}
.ae-chart{display:block;width:100%;height:clamp(54px,13vh,115px)}
.ae-chart-wrap{width:100%;line-height:0}

.ae-banner{background:#1c2534;border:1px solid #2c435c;border-radius:8px;padding:6px 10px;display:flex;align-items:center;gap:8px;font-size:10px;color:#cbd5e1}
.ae-banner.warn{background:#2a2116;border-color:#6b4b1f;color:#fde68a}
.ae-banner .ae-link{margin-left:auto;white-space:nowrap}
.ae-btn{font-size:10px!important;text-transform:none!important;letter-spacing:0!important;padding:4px 9px!important;min-height:26px!important}
.ae-btn-sm{font-size:9px!important;padding:3px 7px!important;min-height:22px!important}
.ae-row{display:flex;align-items:center;gap:6px;flex-wrap:wrap}
.ae-row .q-field{flex:1;min-width:110px}
.ae-field .q-field__control{min-height:30px;height:30px;padding:0 8px}
.ae-field .q-field__native,.ae-field .q-field__label{font-size:10px;color:#e2e8f0}
.ae-field .q-field__label{color:#94a3b8}
.ae-field.q-field--disabled .q-field__native,.ae-field.q-field--disabled .q-field__label{color:#64748b!important}
.ae-field-grid{display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:5px 8px}
.ae-field-cell{min-width:0}
.ae-field-cell .ae-key{font-size:9px;color:#94a3b8;margin-bottom:2px;display:flex;justify-content:space-between;gap:4px}
.ae-field-cell .ae-key .ae-na{color:#64748b;font-style:italic}
.ae-section-label{font-size:10px;font-weight:600;color:#7dd3fc;margin:6px 0 4px}
.ae-section-label:first-child{margin-top:0}

.ae-tabs{display:flex;align-items:center;gap:3px;flex-wrap:wrap;border-bottom:1px solid #202b3b;padding-bottom:5px;margin-bottom:2px}
.ae-tab{border:0;background:transparent;color:#94a3b8;font-family:inherit;font-size:10px;padding:4px 8px;border-radius:5px;cursor:pointer}
.ae-tab.active{background:#1c3044;color:#7dd3fc;font-weight:600}
.ae-tab:hover:not(.active){background:#151d2b;color:#e2e8f0}
.ae-tab:focus-visible{outline:2px solid #38bdf8;outline-offset:2px}

.ae-logs{background:#070c13;border:1px solid #202b3b;border-radius:8px;padding:7px 9px;font:10px/1.5 ui-monospace,SFMono-Regular,Consolas,monospace;overflow:auto;max-height:150px}
.ae-logs.compact{max-height:76px}
.ae-logs .ae-line{white-space:pre-wrap;overflow-wrap:anywhere}
.ae-green{color:#4ade80}.ae-grey{color:#94a3b8}.ae-yellow{color:#fbbf24}.ae-cyan{color:#7dd3fc}
.ae-slots{display:flex;gap:4px;flex-wrap:wrap;margin:5px 0}
.ae-slot{font-size:9px;padding:3px 6px;border-radius:4px;border:1px solid #263244;background:#0f1622;color:#8290a4}
.ae-slot.busy{border-color:#1d4a68;background:#142b3d;color:#7dd3fc}
.ae-table-wrap{overflow:auto;max-height:190px}
.ae-table{width:100%;border-collapse:collapse;font-size:10px;font-variant-numeric:tabular-nums}
.ae-table th{text-align:left;color:#94a3b8;font-weight:600;padding:4px 6px;border-bottom:1px solid #293242;white-space:nowrap;position:sticky;top:0;background:#151d2b}
.ae-table td{padding:4px 6px;border-bottom:1px solid #1c2635;color:#e2e8f0;white-space:nowrap}
.ae-table tr:hover td{background:#1c3044}
.ae-table td.num{text-align:right}
.ae-tag{font-size:9px;padding:1px 5px;border-radius:4px;border:1px solid #263244;color:#94a3b8}
.ae-tag.ok{border-color:#1e4d3b;color:#4ade80}
.ae-tag.warn{border-color:#6b4b1f;color:#fbbf24}
.ae-tree{display:flex;align-items:center;gap:4px;flex-wrap:wrap;font-size:10px;color:#94a3b8}
.ae-tree span:last-child{color:#7dd3fc;font-weight:600}
.ae-output{background:#070c13;border:1px solid #202b3b;border-radius:6px;padding:6px 8px;font:10px/1.5 ui-monospace,SFMono-Regular,Consolas,monospace;color:#8290a4;min-height:30px}

.ae-footer{width:calc(100% - 16px);max-width:1440px;margin:0 auto;height:24px;flex:none;display:flex;align-items:center;
  justify-content:space-between;gap:8px;font-size:9px;color:#8290a4;white-space:nowrap}
.ae-footer .ae-resources{color:#7dd3fc}

@media (min-width:1000px) and (min-height:720px){
  .ae-layout{grid-template-columns:166px minmax(0,1fr)}
  .ae-main{padding:12px;gap:9px}
  .ae-header{height:46px}
  .ae-card{padding:10px 12px}
  .ae-metric .ae-value{font-size:26px}
  .ae-title h1{font-size:18px}
  .ae-nav{font-size:12px;padding:8px}
  .ae-group-toggle{font-size:10px;padding:7px 7px 4px}
}
@media (max-height:560px){
  .ae-header{height:36px}
  .ae-main{padding:6px 8px;gap:5px}
  .ae-nav{padding:5px 7px}
  .ae-group-toggle{padding:4px 7px 2px}
  .ae-card{padding:5px 8px}
  .ae-metric .ae-value{font-size:18px;margin:2px 0}
  .ae-title h1{font-size:14px}
  .ae-field .q-field__control{min-height:26px;height:26px}
  .ae-logs{max-height:105px}
  .ae-logs.compact{max-height:58px}
}
@media (max-height:460px){
  .alpha-shell{height:calc(100dvh - 20px);margin-top:4px}
  .ae-header{height:32px}
  .ae-footer{height:20px}
  .ae-main{padding:4px 6px;gap:4px}
  .ae-card{padding:4px 7px}
  .ae-metric .ae-value{font-size:16px}
  .ae-chart{height:42px}
  .ae-logs{max-height:76px}
  .ae-logs.compact{max-height:46px}
}
@media (max-width:720px){
  .ae-layout{grid-template-columns:136px minmax(0,1fr)}
  .ae-nav{font-size:10px;padding:6px 5px;gap:5px}
  .ae-group-toggle{font-size:9px;padding:4px 5px 2px}
  .ae-grid-4,.ae-grid-3{grid-template-columns:repeat(2,minmax(0,1fr))}
  .ae-field-grid{grid-template-columns:1fr}
  .ae-brand{font-size:11px}
}
@media (max-width:520px){
  .ae-layout{grid-template-columns:44px minmax(0,1fr)}
  .ae-nav{justify-content:center;padding:7px 4px}
  .ae-nav-text{display:none}
  .ae-group-toggle{justify-content:center;padding:4px}
  .ae-group-toggle .ae-group-label{display:none}
  .ae-group-items{padding-left:0;margin-left:0;border-left:0}
  .ae-grid-2{grid-template-columns:1fr}
  .ae-demo-select{min-width:110px}
  .ae-pill{display:none}
}
"""

ICONS = {
    'orbit': '<circle cx="12" cy="12" r="3"/><ellipse cx="12" cy="12" rx="11" ry="5" transform="rotate(45 12 12)"/><ellipse cx="12" cy="12" rx="11" ry="5" transform="rotate(-45 12 12)"/>',
    'dashboard': '<rect x="3" y="3" width="7" height="9" rx="1"/><rect x="14" y="3" width="7" height="5" rx="1"/><rect x="14" y="12" width="7" height="9" rx="1"/><rect x="3" y="16" width="7" height="5" rx="1"/>',
    'cpu': '<rect x="5" y="5" width="14" height="14" rx="2"/><rect x="9" y="9" width="6" height="6" rx="1"/><path d="M9 3v2m6-2v2M9 19v2m6-2v2M3 9h2m-2 6h2m14-6h2m-2 6h2"/>',
    'activity': '<path d="M2 12h5l3-8 4 16 3-8h5"/>',
    'database': '<ellipse cx="12" cy="5" rx="8" ry="3"/><path d="M4 5v14a8 3 0 0 0 16 0V5M4 12a8 3 0 0 0 16 0"/>',
    'send': '<path d="m22 2-7 20-4-9-9-4 20-7ZM22 2 11 13"/>',
    'network': '<rect x="9" y="2" width="6" height="6" rx="1"/><rect x="2" y="16" width="6" height="6" rx="1"/><rect x="16" y="16" width="6" height="6" rx="1"/><path d="M12 8v4M5 16v-4h14v4"/>',
    'terminal': '<path d="m4 6 6 6-6 6m9 0h7"/>',
    'settings': '<circle cx="12" cy="12" r="3"/><path d="M12 2v3m0 14v3M2 12h3m14 0h3M5 5l2 2m10 10 2 2M5 19l2-2M17 7l2-2"/><circle cx="12" cy="12" r="8"/>',
}

CHART = '<svg class="ae-chart" viewBox="0 0 640 115" preserveAspectRatio="none" role="img" aria-label="Illustrative demo simulation throughput trend"><defs><linearGradient id="ae-fill" x1="0" x2="0" y1="0" y2="1"><stop stop-color="#38bdf8" stop-opacity=".19"/><stop offset="1" stop-color="#38bdf8" stop-opacity=".02"/></linearGradient></defs><g stroke="#334155" stroke-dasharray="3 6"><path d="M8 10H632 M8 42H632 M8 74H632 M8 106H632"/></g><path d="M8 103 L42 95 L76 100 L110 73 L144 85 L178 59 L212 72 L246 53 L280 64 L314 34 L348 46 L382 23 L416 44 L450 30 L484 40 L518 13 L552 25 L586 9 L632 4 V110 H8Z" fill="url(#ae-fill)"/><path d="M8 103 L42 95 L76 100 L110 73 L144 85 L178 59 L212 72 L246 53 L280 64 L314 34 L348 46 L382 23 L416 44 L450 30 L484 40 L518 13 L552 25 L586 9 L632 4" stroke="#38bdf8" stroke-width="2.2" fill="none" stroke-linejoin="round" stroke-linecap="round" vector-effect="non-scaling-stroke"/></svg>'

NAV_GROUPS = {
    'Research': (
        ('Overview', 'dashboard'),
        ('Generator', 'cpu'),
        ('Simulations', 'activity'),
    ),
    'Portfolio': (
        ('Alpha Library', 'database'),
        ('Submission', 'send'),
        ('Evolve', 'network'),
    ),
    'Operations': (
        ('System Logs', 'terminal'),
        ('Settings', 'settings'),
    ),
}
NAV = {name: glyph for group in NAV_GROUPS.values() for name, glyph in group}
MODES = ('regular', 'theme', 'theme-regular', 'spa-regular')
STATES = (
    'Not Configured', 'Configured / Not Ready', 'Maintenance',
    'Ready · Idle', 'Ready · Running', 'Ready · Finished',
)
METRICS = (
    ('Generated', '12,480', '+240 today'),
    ('Simulated', '10,824', '86.7% completed'),
    ('Candidates', '183', '1.69% yield'),
    ('Submitted', '42', 'Confirmed'),
)
KPI_DEMO = (
    ('Queued batches', '24', 'demo'),
    ('Active slots', '6 / 8', 'demo'),
    ('429 backoffs', '3', 'demo'),
)
ALPHA_ROWS = [
    {'id': 'A1B2C3D', 'Sharpe': '2.84', 'Fitness': '1.31', 'Turnover': '0.42', 'Classification': 'Candidate', 'region': 'USA'},
    {'id': 'E4F5G6H', 'Sharpe': '3.12', 'Fitness': '1.48', 'Turnover': '0.36', 'Classification': 'Candidate', 'region': 'GLB'},
    {'id': 'I7J8K9L', 'Sharpe': '1.41', 'Fitness': '0.72', 'Turnover': '0.81', 'Classification': 'Below threshold', 'region': 'USA'},
    {'id': 'M0N1O2P', 'Sharpe': '2.69', 'Fitness': '1.20', 'Turnover': '0.55', 'Classification': 'Fitness error', 'region': 'EUR'},
    {'id': 'Q3R4S5T', 'Sharpe': '—', 'Fitness': '—', 'Turnover': '—', 'Classification': 'Measurement error', 'region': 'ASI'},
]
SKIP_ROWS = [
    {'reason': 'Pool too small', 'count': '412'},
    {'reason': 'Duplicate expression', 'count': '96'},
    {'reason': 'Invalid shape', 'count': '31'},
]
QUEUE_ROWS = [
    {'scope': 'USA / D0', 'batches': '8', 'progress': '75%', 'concurrency': '4'},
    {'scope': 'GLB / D1', 'batches': '4', 'progress': '50%', 'concurrency': '4'},
    {'scope': 'EUR / D1', 'batches': '6', 'progress': '20%', 'concurrency': '2'},
    {'scope': 'ASI / D1', 'batches': '6', 'progress': '0%', 'concurrency': '0'},
]
CANDIDATE_ROWS = [
    {'id': 'A1B2C3D', 'checks': '3 / 3 (demo)', 'shape': 'OK', 'verified': 'Not verified', 'submission': 'None'},
    {'id': 'E4F5G6H', 'checks': '3 / 3 (demo)', 'shape': 'OK', 'verified': 'Not verified', 'submission': 'None'},
    {'id': 'I7J8K9L', 'checks': '2 / 3 (demo)', 'shape': 'Review', 'verified': 'Not verified', 'submission': 'None'},
]
WEIGHT_ROWS = [
    {'level': 'Category', 'item': 'model (demo)', 'reward': '0.24', 'sampling': '24%'},
    {'level': 'Subcategory', 'item': 'mlai-models (demo)', 'reward': '0.18', 'sampling': '18%'},
    {'level': 'Dataset', 'item': 'model109 (demo)', 'reward': '0.15', 'sampling': '15%'},
    {'level': 'Field', 'item': 'alpha_001 (demo)', 'reward': '0.11', 'sampling': '11%'},
    {'level': 'Operator', 'item': 'rank (demo)', 'reward': '0.09', 'sampling': '9%'},
    {'level': 'Alpha', 'item': 'template_04 (demo)', 'reward': '0.07', 'sampling': '7%'},
]
LOG_LINES = [
    ('23:04:01 [SIM] Batch completed (demo)', 'ae-green'),
    ('23:04:03 [GEN] Candidate generated (demo)', 'ae-grey'),
    ('23:04:05 [API] HTTP 429 — backoff scheduled (demo)', 'ae-yellow'),
    ('23:04:09 [MAIL] Thread reply recorded (demo)', 'ae-cyan'),
    ('23:04:14 [SIM] Slot released (demo)', 'ae-grey'),
    ('23:04:18 [RUN] Progress checkpoint (demo)', 'ae-grey'),
]

# 18 documented run knobs across four groups.
KNOB_GROUPS: list[tuple[str, list[tuple[str, str, tuple[str, ...] | None, str]]]] = [
    ('Mode & Scope', [
        ('MODE', 'select', ('regular', 'theme', 'theme-regular', 'spa-regular'), 'regular'),
        ('REGION', 'text', None, ''),
        ('DELAY', 'select', ('', '0', '1'), ''),
        ('UNIVERSE', 'text', None, ''),
    ]),
    ('Field Narrowing', [
        ('THEME_FIELD', 'text', None, ''),
        ('SUB_CATEGORY', 'text', None, ''),
        ('DATASET', 'text', None, ''),
        ('NEUTRALIZATION', 'select', ('', 'NONE', 'MARKET', 'SECTOR', 'INDUSTRY'), ''),
    ]),
    ('Generation & Submission', [
        ('FIELD_COUNTS', 'text', None, '1'),
        ('ALPHA_COUNT', 'text', None, '700'),
        ('WORKERS', 'text', None, '4'),
        ('SIM_MODE', 'select', ('multi', 'single'), 'multi'),
        ('NUM_BATCH', 'text', None, '4'),
    ]),
    ('Catalog Cuts', [
        ('MIN_COVERAGE', 'text', None, '0.6'),
        ('MAX_VALUE_SCORE', 'text', None, '6'),
        ('MIN_VALUE_SCORE', 'text', None, '1'),
        ('UNDERUTILIZED_MODE', 'select', ('ON', 'OFF', 'BOTH'), 'BOTH'),
        ('MIN_ALPHACOUNT', 'text', None, ''),
    ]),
]
NARROWING = {'REGION', 'DELAY', 'UNIVERSE', 'THEME_FIELD', 'SUB_CATEGORY', 'DATASET', 'NEUTRALIZATION'}
CATALOG_CUTS = {'MIN_COVERAGE', 'MAX_VALUE_SCORE', 'MIN_VALUE_SCORE', 'UNDERUTILIZED_MODE', 'MIN_ALPHACOUNT'}

ENV_FIELDS: list[tuple[str, str, bool, str]] = [
    ('BRAIN_CREDENTIALS', 'BRAIN credentials (JSON array)', True, '["user@example.com","••••••••"]'),
    ('SMTP_HOST', 'SMTP host', False, 'smtp.gmail.com'),
    ('SMTP_PORT', 'SMTP port', False, '123'),
    ('SMTP_USER', 'SMTP user', False, 'user@example.com'),
    ('SMTP_PASSWORD', 'SMTP password', True, '••••••••'),
    ('NOTIFY_EMAIL', 'Notification email', False, 'user@example.com'),
    ('BRAIN_SERVER_PORT', 'Trigger-server port', False, '9000'),
]

# Keep native window configuration at module scope for multiprocessing.
app.native.window_args['min_size'] = (640, 480)
app.native.window_args['resizable'] = True


def block(classes: str = '', tag: str = 'div') -> ui.element:
    return ui.element(tag).classes(classes)


def label(value: str, classes: str = '') -> ui.label:
    return ui.label(value).classes(classes)


def icon(name: str, extra: str = '') -> ui.html:
    svg = (f'<svg class="icon {extra}" viewBox="0 0 24 24" '
           f'aria-hidden="true">{ICONS[name]}</svg>')
    return ui.html(svg, sanitize=False).classes('svg-icon')


@contextmanager
def card(title: str = '', extra: str = '') -> Generator[None]:
    with block(f'ae-card {extra}'):
        if title:
            with block('', 'h2'):
                label(title)
        yield


def status_parts(state: str) -> tuple[str, str, str, bool]:
    if state == 'Not Configured':
        return 'Not configured', 'notready', 'Unavailable', False
    if state == 'Configured / Not Ready':
        return 'Server not ready', 'notready', 'Unavailable', False
    if state == 'Maintenance':
        return 'Maintenance', 'maintenance', 'Unavailable', False
    run = state.split('·')[-1].strip()
    return 'Server ready', 'ready', run, run == 'Idle'


def table(rows: list[dict[str, str]], columns: list[str]) -> None:
    with block('ae-table-wrap'):
        with block('', 'table').classes('ae-table'):
            with block('', 'thead'):
                with block('', 'tr'):
                    for col in columns:
                        with block('', 'th'):
                            label(col)
            with block('', 'tbody'):
                for row in rows:
                    with block('', 'tr'):
                        for col in columns:
                            with block('', 'td'):
                                label(row[col])


def demo_logs(lines: list[tuple[str, str]] | tuple[tuple[str, str], ...], compact: bool = False) -> None:
    with block('ae-logs compact' if compact else 'ae-logs'):
        for message, color in lines:
            label(message, f'ae-line {color}')


def pill(text: str, color: str = '') -> None:
    label(text, f'ae-pill {color}')


@ui.page('/')
def dashboard() -> None:
    ui.add_head_html(f'<style>{CSS}</style>')
    selected: str = 'Overview'
    selected_mode: str = 'regular'
    generator_tab: str = 'Mode & Scope'
    settings_tab: str = 'Resources'
    demo_state: str = 'Not Configured'
    nav_buttons: dict[str, ui.element] = {}
    tab_buttons: dict[tuple[str, str], ui.element] = {}
    resource_widgets: list[ui.label | ui.linear_progress] = []

    def title(text: str, state_line: str = '') -> None:
        with block('ae-title'):
            with block('', 'h1'):
                label(text)
            if state_line:
                label(state_line, 'ae-sub')

    def inner_tabs(group: str, names: list[str] | tuple[str, ...], active: str) -> None:
        with block('ae-tabs'):
            for name in names:
                button = block('ae-tab active' if name == active else 'ae-tab', 'button').props('type=button')
                button.on('click', lambda _, g=group, n=name: select_tab(g, n))
                label(name)
                tab_buttons[(group, name)] = button

    def banner(state: str) -> None:
        if state == 'Not Configured':
            with block('ae-banner'):
                label('Initial configuration required. Operational controls are unavailable.')
                with block('ae-link'):
                    button = ui.button('Open Configuration', on_click=lambda: (navigate('Settings'), select_tab('settings', 'Configuration')))
                    button.classes('ae-btn-sm').props('flat dense')
        elif state == 'Configured / Not Ready':
            with block('ae-banner'):
                label('Trigger server is not ready. Start or check it in Settings → Services; run controls stay unavailable.')
        elif state == 'Maintenance':
            with block('ae-banner warn'):
                label('Maintenance window. Run controls are disabled; pause webmail triggering before real integration.')

    def state_banner():
        banner(demo_state)

    def knob_applicable(mode: str, key: str) -> bool:
        if mode == 'regular' and key in NARROWING:
            return False
        if mode == 'spa-regular' and key in {'THEME_FIELD', 'SUB_CATEGORY', 'DATASET'} | CATALOG_CUTS:
            return False
        return True

    def knob_note(mode: str, key: str) -> str:
        if key == 'REGION' and mode != 'regular':
            return 'Blank falls back to GLB'
        if key == 'FIELD_COUNTS':
            if mode == 'regular':
                return '1–2 leaves'
            if mode == 'theme':
                return '1–3 leaves'
            if mode == 'theme-regular':
                return '≥3 leaves'
            return 'Fixed at 1 leaf'
        if key == 'NUM_BATCH' and mode == 'regular':
            return 'Fixed by engine (multi)'
        return ''

    def overview():
        _, _, run, _ = status_parts(demo_state)
        title('Research overview', f'Run: {run}')
        state_banner()
        with block('ae-grid-4'):
            for name, value, note in METRICS:
                with card(name, 'ae-metric'):
                    label(value, 'ae-value')
                    label(f'{note} · demo', 'ae-note')
        with card('Simulation throughput (demo)'):
            ui.html(CHART, sanitize=False).classes('ae-chart-wrap')
        with block('ae-grid-2'):
            with card('Single active run (demo)'):
                label(f'Mode: {selected_mode} · Source: Webmail (illustrative)', 'ae-caption')
                with block('ae-bar'):
                    block('').style('width:68%')
                with block('ae-kv'):
                    label('Progress')
                    label('7,356 / 10,824 simulated')
                with block('ae-kv'):
                    label('Worker processes')
                    label('4 active of 8 max')
            with card('Recent events (demo)'):
                demo_logs(LOG_LINES[-4:], compact=True)

    def generator():
        _, _, run, _ = status_parts(demo_state)
        title('Generator', f'Run: {run}')
        state_banner()
        with block('ae-row').style('margin-bottom:5px'):
            label('Mode preview (presentation only):', 'ae-caption')
            for mode in MODES:
                button = block('ae-tab active' if mode == selected_mode else 'ae-tab', 'button').props('type=button')
                button.on('click', lambda _, m=mode: select_mode(m))
                label(mode)
                tab_buttons[('mode', mode)] = button
        inner_tabs('generator', [name for name, _ in KNOB_GROUPS], generator_tab)
        group_fields = dict(KNOB_GROUPS)[generator_tab]
        with card(f'{generator_tab} (demo configuration)'):
            with block('ae-field-grid'):
                for key, kind, options, default in group_fields:
                    applicable = knob_applicable(selected_mode, key)
                    with block('ae-field-cell'):
                        with block('ae-key'):
                            label(key)
                            note = knob_note(selected_mode, key)
                            if note:
                                label(note, 'ae-na')
                        field = (ui.select(list(options), value=default, label=key).classes('ae-field')
                                 if kind == 'select' and options is not None
                                 else ui.input(label=key, value=default).classes('ae-field'))
                        field.props('outlined dense dark')
                        if not applicable:
                            field.disable()
            if selected_mode == 'spa-regular' and generator_tab == 'Field Narrowing':
                label('Blend source: SPAlphas. Catalog category, subcategory and dataset fields are not applicable.', 'ae-caption')
            if generator_tab == 'Catalog Cuts' and selected_mode == 'spa-regular':
                label('Catalog-cut behavior is unverified for this mode and shown as not applicable.', 'ae-caption')
        with block('ae-grid-2'):
            with card('Requested vs. effective (demo)'):
                with block('ae-kv'):
                    label('Requested total')
                    label('700 alpha (1 × 700)')
                with block('ae-kv'):
                    label('Effective total')
                    label('Not computed in shell')
                label('Engine normalization and batch rounding are not simulated here.', 'ae-caption')
            with card('Run control (disabled placeholder)'):
                with block('ae-row'):
                    start = ui.button('Start run', icon='play_arrow', color='light-blue-8').classes('ae-btn')
                    stop = ui.button('Stop run', icon='stop', color='red-8').classes('ae-btn')
                    start.props('outline')
                    stop.props('outline')
                    start.disable()
                    stop.disable()
                label('One run at a time. Webmail remains an independent trigger channel.', 'ae-caption')
                label('Demo controls do not start or stop anything.', 'ae-caption')
        with block('ae-grid-2'):
            with card('Worker summary (demo)'):
                for idx, pct in enumerate((82, 74, 61, 45), 1):
                    with block('ae-kv'):
                        label(f'Worker {idx}')
                        label(f'{pct}%')
                    with block('ae-bar'):
                        block('').style(f'width:{pct}%')
            with card('Event summary (demo)'):
                demo_logs(LOG_LINES[-3:], compact=True)

    def simulations():
        title('Simulations', 'Demo data')
        state_banner()
        with block('ae-grid-3'):
            for name, value, note in KPI_DEMO:
                with card(name, 'ae-metric'):
                    label(value, 'ae-value')
                    label(note, 'ae-note')
        with block('ae-grid-2'):
            with card('Slot visualization (demo)'):
                label('Configured: 8 concurrent · Effective: 6 (demo)', 'ae-caption')
                with block('ae-slots'):
                    for idx in range(1, 9):
                        label(f'Slot {idx}', 'ae-slot busy' if idx <= 6 else 'ae-slot')
            with card('Backoff history (demo)'):
                demo_logs([
                    ('23:04:05 [429] USA / D0 — backoff 30s', 'ae-yellow'),
                    ('23:03:41 [429] GLB / D1 — backoff 15s', 'ae-yellow'),
                    ('23:02:12 [429] EUR / D1 — cap lowered to 6', 'ae-yellow'),
                ], compact=True)
        with card('Queue by region and delay (demo)'):
            table(QUEUE_ROWS, ['scope', 'batches', 'progress', 'concurrency'])

    def alpha_library():
        title('Alpha Library', 'Demo data')
        state_banner()
        with block('ae-row').style('margin-bottom:6px'):
            ui.input(placeholder='Filter alpha ID (demo)', label='Search').classes('ae-field').props('outlined dense dark')
            ui.select(['All', 'Candidate', 'Below threshold'], value='All', label='Classification').classes('ae-field').props('outlined dense dark')
            ui.select(['All', 'USA', 'GLB', 'EUR', 'ASI'], value='All', label='Region').classes('ae-field').props('outlined dense dark')
            ui.button('Clear view', color='grey-7').classes('ae-btn-sm').props('flat')
        with block('ae-grid-2'):
            with card('Results (demo)'):
                table(ALPHA_ROWS, ['id', 'Sharpe', 'Fitness', 'Turnover', 'Classification'])
            with card('Skip reasons (demo)'):
                for row in SKIP_ROWS:
                    with block('ae-kv'):
                        label(row['reason'])
                        label(row['count'])
                label('Alpha details panel: select a row in a later phase.', 'ae-caption')

    def submission():
        title('Submission', 'Demo data')
        state_banner()
        with card('Candidates and check status (demo)'):
            table(CANDIDATE_ROWS, ['id', 'checks', 'shape', 'verified', 'submission'])
        with block('ae-grid-2'):
            with card('Eligibility (illustrative)'):
                label('Candidate ≠ verified eligibility ≠ confirmed submission.', 'ae-caption')
                label('Automatic submission is not assumed in this visual shell.', 'ae-caption')
            with card('Submission status area (demo)'):
                with block('ae-output'):
                    label('No confirmed submissions in demo data. Check status is display-only.')

    def evolve():
        title('Evolve', 'Read-only demo')
        state_banner()
        with card('Six-level hierarchy (demo)'):
            with block('ae-tree'):
                for idx, part in enumerate(('Category', 'Subcategory', 'Dataset', 'Field', 'Operator', 'Alpha')):
                    if idx:
                        label('›', 'ae-caption')
                    label(part)
        with block('ae-grid-3'):
            for name, value in (('Reward total (demo)', '0.84'), ('Fields seen (demo)', '1,204'), ('Read-only modes', 'theme / theme-regular')):
                with card(name, 'ae-metric'):
                    label(value, 'ae-value')
        with block('ae-grid-2'):
            with card('Sampling weights (demo)'):
                table(WEIGHT_ROWS, ['level', 'item', 'reward', 'sampling'])
            with card('Sampling policy (demo)'):
                label('Weighted sampling from historical reward; uniform sampling in regular mode.', 'ae-caption')
                label('Regular, theme and spa-regular do not write new learning data.', 'ae-caption')

    def logs_page():
        title('System Logs', 'Demo view')
        state_banner()
        with block('ae-row').style('margin-bottom:6px'):
            ui.select(['All sources', 'SIM', 'GEN', 'API', 'MAIL', 'RUN'], value='All sources', label='Source').classes('ae-field').props('outlined dense dark')
            ui.select(['All severities', 'Info', 'Warning'], value='All severities', label='Severity').classes('ae-field').props('outlined dense dark')
            ui.select(['This run', 'Mail thread (demo)'], value='This run', label='View').classes('ae-field').props('outlined dense dark')
            ui.button('Clear view', icon='visibility_off', color='grey-7').classes('ae-btn-sm').props('flat')
        with card('Run / mail-thread log view (demo)'):
            demo_logs(LOG_LINES)
        label('Clear view affects only this display; stored logs are never deleted.', 'ae-caption')

    def settings():
        title('Settings', 'Presentation only')
        state_banner()
        inner_tabs('settings', ('Resources', 'Configuration', 'Services', 'Maintenance'), settings_tab)
        if settings_tab == 'Resources':
            with card('Machine resources (live via psutil)'):
                with block('ae-grid-2'):
                    with card('CPU', 'ae-metric'):
                        cpu = label('—', 'ae-value')
                        cpu_bar = ui.linear_progress(value=0, show_value=False, color='light-blue-5', size='5px')
                        label(f'{psutil.cpu_count() or 0} logical cores', 'ae-note')
                    with card('RAM', 'ae-metric'):
                        ram = label('—', 'ae-value')
                        ram_bar = ui.linear_progress(value=0, show_value=False, color='teal-4', size='5px')
                        ram_note = label('—', 'ae-note')
                resource_widgets.extend([cpu, ram, cpu_bar, ram_bar, ram_note])
                label('Live host measurements only. No credentials or engine data are collected.', 'ae-caption')
        elif settings_tab == 'Configuration':
            with card('First-time configuration (template layout, no saving)'):
                with block('ae-field-grid'):
                    for key, caption, secret, placeholder in ENV_FIELDS:
                        with block('ae-field-cell'):
                            with block('ae-key'):
                                label(key)
                            ui.input(label=caption, placeholder=placeholder, password=secret,
                                     password_toggle_button=secret).classes('ae-field').props('outlined dense dark')
                with block('ae-kv').style('margin-top:7px'):
                    label('UI port (separate field)')
                    label('8080')
                label('UI starts before the trigger server. UI port 8080 and trigger-server port 9000 must differ.', 'ae-caption')
            with card('Configuration errors'):
                with block('ae-output'):
                    label('No validation or file writes in this phase. Secrets are never shown in plaintext.')
        elif settings_tab == 'Services':
            readiness, rclass, run, _ = status_parts(demo_state)
            with card('Local service control (disabled placeholders)'):
                with block('ae-kv'):
                    label('Trigger-server readiness')
                    pill(readiness, rclass)
                with block('ae-kv'):
                    label('Run status')
                    label(run)
                with block('ae-kv'):
                    label('Webmail status')
                    label('Independent trigger channel (concept)')
                with block('ae-row').style('margin-top:6px'):
                    for action in ('Start', 'Check Status', 'Restart', 'Stop'):
                        ui.button(action, color='light-blue-8').classes('ae-btn').props('outline').disable()
                    ui.checkbox('Autostart').classes('ae-caption').props('dense').disable()
            with card('Service output'):
                with block('ae-output'):
                    label('Service output will appear here after integration; no commands are executed.')
        else:
            with card('Ollama KV cache and maintenance (disabled placeholders)'):
                with block('ae-kv'):
                    label('Current KV cache')
                    label('Unavailable in visual shell')
                ui.select(['Select KV cache option (unavailable)'], value='Select KV cache option (unavailable)',
                          label='KV cache selection').classes('ae-field').props('outlined dense dark').disable()
                ui.select(['Select maintenance action (unavailable)'], value='Select maintenance action (unavailable)',
                          label='Maintenance action').classes('ae-field').props('outlined dense dark').disable()
                ui.checkbox('I understand maintenance may pause the trigger server').classes('ae-caption').props('dense').disable()
                with block('ae-row').style('margin-top:5px'):
                    ui.button('Confirm maintenance', color='amber-8').classes('ae-btn').props('outline').disable()
                    ui.button('Utility placeholder', color='grey-7').classes('ae-btn').props('outline').disable()
            with card('Maintenance output'):
                with block('ae-output'):
                    label('No commands executed. Refresh service readiness after real maintenance completes.')

    def select_mode(mode: str) -> None:
        nonlocal selected_mode
        selected_mode = mode
        render()

    def select_tab(group: str, name: str) -> None:
        nonlocal generator_tab, settings_tab
        if group == 'generator':
            generator_tab = name
        else:
            settings_tab = name
        render()

    def select_state(value: str) -> None:
        nonlocal demo_state
        demo_state = value
        render()

    def refresh_tabs():
        for (group, name), button in tab_buttons.items():
            active = (group == 'mode' and name == selected_mode) or \
                     (group == 'generator' and name == generator_tab) or \
                     (group == 'settings' and name == settings_tab)
            if active:
                button.classes(add='active')
            else:
                button.classes(remove='active')

    pages = {
        'Overview': overview, 'Generator': generator, 'Simulations': simulations,
        'Alpha Library': alpha_library, 'Submission': submission, 'Evolve': evolve,
        'System Logs': logs_page, 'Settings': settings,
    }

    def render():
        resource_widgets.clear()
        tab_buttons.clear()
        main.clear()
        for name, button in nav_buttons.items():
            if name == selected:
                button.classes(add='active')
            else:
                button.classes(remove='active')
        with main:
            pages[selected]()
        refresh_tabs()

    def navigate(name: str) -> None:
        nonlocal selected
        if selected != name:
            selected = name
            render()

    with block('alpha-shell'):
        with block('ae-header', 'header'):
            icon('orbit', 'logo')
            label('ALPHA ENGINE', 'ae-brand')
            block('ae-spacer')
            label('Demo state:', 'ae-sub')
            ui.select(list(STATES), value=demo_state, label='Demo state',
                      on_change=lambda e: select_state(e.value)).classes('ae-demo-select').props('dense dark borderless')
            readiness, rclass, run, _ = status_parts(demo_state)
            pill(f'{readiness} · {run}', rclass)
            with block('gear-button', 'button').props('type=button aria-label="Settings"').on(
                    'click', lambda: navigate('Settings')):
                icon('settings', 'gear')
        with block('ae-layout'):
            with block('ae-sidebar', 'aside'):
                group_states: dict[str, bool] = {group: False for group in NAV_GROUPS}
                group_items: dict[str, Element] = {}
                group_toggles: dict[str, Element] = {}

                def toggle_group(group: str) -> None:
                    group_states[group] = not group_states[group]
                    collapsed = group_states[group]
                    group_items[group].classes(add='hidden' if collapsed else '', remove='hidden' if not collapsed else '')
                    group_toggles[group].classes(add='collapsed' if collapsed else '', remove='collapsed' if not collapsed else '')

                for group, items in NAV_GROUPS.items():
                    with block('ae-nav-group'):
                        toggle = block('ae-group-toggle', 'button').props('type=button')
                        with toggle:
                            block('ae-group-arrow')
                            label(group, 'ae-group-label')
                        toggle.on('click', lambda _, g=group: toggle_group(g))
                        items_box = block('ae-group-items')
                        with items_box:
                            for name, glyph in items:
                                def open_and_navigate(_: object, n: str = name, g: str = group) -> None:
                                    if group_states[g]:
                                        toggle_group(g)
                                    navigate(n)
                                button = block('ae-nav', 'button').props('type=button')
                                button.on('click', open_and_navigate)
                                button.tooltip(name)
                                with button:
                                    icon(glyph)
                                    label(name, 'ae-nav-text')
                                nav_buttons[name] = button
                        group_toggles[group] = toggle
                        group_items[group] = items_box
            main = block('ae-main', 'main')
    with block('ae-footer', 'footer'):
        label('ALPHA ENGINE / VISUAL SHELL')
        label('Demo data · Operational controls disabled', 'ae-resources')
        resources = label('CPU —  ·  RAM —', 'ae-resources')

    psutil.cpu_percent(interval=None)

    def update_resources() -> None:
        cpu = psutil.cpu_percent(interval=None)
        ram = psutil.virtual_memory()
        resources.set_text(f'CPU {cpu:.1f}%  ·  RAM {ram.percent:.1f}%')
        if resource_widgets:
            cpu_text, ram_text, cpu_bar, ram_bar, ram_note = resource_widgets
            if isinstance(cpu_text, ui.label) and isinstance(ram_text, ui.label) and isinstance(ram_note, ui.label) \
                    and isinstance(cpu_bar, ui.linear_progress) and isinstance(ram_bar, ui.linear_progress):
                cpu_text.set_text(f'{cpu:.1f}%')
                ram_text.set_text(f'{ram.percent:.1f}%')
                cpu_bar.set_value(cpu / 100)
                ram_bar.set_value(ram.percent / 100)
                ram_note.set_text(f'{ram.used / 1024**3:.2f} / {ram.total / 1024**3:.2f} GiB')

    render()
    ui.timer(1.0, update_resources)


def main() -> None:
    parser = argparse.ArgumentParser(description='Alpha Engine UI visual shell')
    parser.add_argument('--web', action='store_true', help='Open browser instead of desktop')
    parser.add_argument('--port', type=int, default=8080, help='Browser mode port')
    args = parser.parse_args()
    if args.web:
        ui.run(title='Alpha Engine', host='127.0.0.1', dark=True, reload=False, port=args.port)
    else:
        ui.run(title='Alpha Engine', host='127.0.0.1', dark=True, reload=False,
               native=True, window_size=(850, 600))


if __name__ == '__main__':
    freeze_support()
    main()
