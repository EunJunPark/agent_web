#!/usr/bin/env python3
"""Local-only mock Gram UI with a two-step test login flow."""
import json
import re
import os
import sqlite3
import shutil
import socket
import struct
import subprocess
import time
from datetime import datetime, timezone
from html import escape
from pathlib import Path
from http import cookies
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from secrets import token_urlsafe
from urllib.parse import parse_qs, urlparse

TEST_USERNAME = "admin"
TEST_PASSWORD = "admin"
TEST_PIN = "000000"
SESSIONS = set()
AUTH_ENABLED = False  # Temporary local UI preview: bypass login and PIN.
DATA_DIR = Path(os.environ.get("LAB_DATA_DIR", "/var/lib/lab-server"))
DB_PATH = DATA_DIR / "lab-server.sqlite3"
SAMPLE_LOG_PATH = Path(__file__).parent / "login-events.sample.json"


def init_database():
    DATA_DIR.mkdir(mode=0o700, parents=True, exist_ok=True)
    try:
        DATA_DIR.chmod(0o700)
    except OSError:
        pass
    with sqlite3.connect(DB_PATH) as db:
        db.execute("""CREATE TABLE IF NOT EXISTS login_events (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            occurred_at TEXT NOT NULL,
            username TEXT NOT NULL,
            event TEXT NOT NULL,
            result TEXT NOT NULL,
            client_ip TEXT
        )""")
        db.execute("CREATE INDEX IF NOT EXISTS idx_login_events_time ON login_events(occurred_at DESC)")
    try:
        DB_PATH.chmod(0o600)
    except OSError:
        pass


def record_login_event(username, event, result, client_ip):
    # Passwords and PINs are deliberately never persisted or logged.
    init_database()
    with sqlite3.connect(DB_PATH) as db:
        db.execute(
            "INSERT INTO login_events (occurred_at, username, event, result, client_ip) VALUES (?, ?, ?, ?, ?)",
            (datetime.now(timezone.utc).isoformat(timespec="seconds"), username[:64] or "unknown", event, result, client_ip[:64] if client_ip else None),
        )


def load_login_events(limit=100):
    init_database()
    with sqlite3.connect(DB_PATH) as db:
        db.row_factory = sqlite3.Row
        return [dict(row) for row in db.execute(
            "SELECT id, occurred_at, username, event, result, client_ip FROM login_events ORDER BY occurred_at DESC, id DESC LIMIT ?",
            (limit,),
        )]


def load_sample_events():
    try:
        with SAMPLE_LOG_PATH.open(encoding="utf-8") as source:
            return json.load(source)
    except (OSError, json.JSONDecodeError):
        return []

STYLE = """
:root{color-scheme:dark;--bg:#111318;--panel:#1a1d24;--line:#30343d;--text:#f3f4f6;--muted:#9ba3af;--accent:#f28c45;--danger:#ff7777}
*{box-sizing:border-box}body{margin:0;min-height:100dvh;display:grid;place-items:center;padding:24px;background:radial-gradient(ellipse at 50% 0%,#28211c 0,transparent 48%),var(--bg);color:var(--text);font:16px/1.5 system-ui,-apple-system,"Segoe UI",sans-serif}
.panel{width:min(100%,460px);padding:clamp(26px,6vw,42px);border:1px solid var(--line);border-radius:16px;background:color-mix(in srgb,var(--panel) 94%,transparent);box-shadow:0 24px 80px #0006}
.brand{display:flex;align-items:center;gap:10px;margin-bottom:28px;color:var(--muted);font-size:13px;letter-spacing:.12em;text-transform:uppercase}.mark{width:10px;height:10px;border-radius:50%;background:var(--accent);box-shadow:0 0 18px #f28c4570}
h1{margin:0 0 7px;font-size:25px;letter-spacing:-.03em}.sub{margin:0 0 26px;color:var(--muted);font-size:14px}
label{display:block;margin:17px 0 7px;font-size:13px;color:#d7d9de}input{display:block;width:100%;height:48px;padding:0 13px;border:1px solid #3a3e47;border-radius:8px;background:#121419;color:var(--text);font:inherit;outline:none}input:focus{border-color:var(--accent);box-shadow:0 0 0 3px #f28c4520}input.pin{font-size:23px;letter-spacing:.45em;text-align:center;font-variant-numeric:tabular-nums}
button{width:100%;height:48px;margin-top:23px;border:0;border-radius:8px;background:var(--accent);color:#1c1713;font:600 15px system-ui;cursor:pointer}button:hover{filter:brightness(1.08)}.error{margin:14px 0 0;color:var(--danger);font-size:13px}.steps{display:flex;gap:6px;margin:0 0 24px}.steps i{height:3px;flex:1;border-radius:9px;background:#373b44}.steps i.on{background:var(--accent)}.foot{margin-top:22px;color:var(--muted);font-size:12px;text-align:center}.success{font-size:14px;color:#c9ced8}.success strong{color:var(--accent)}.topline{height:1px;margin:22px 0;background:var(--line)}a{color:var(--accent);text-decoration:none}.back{display:inline-block;margin-top:18px;color:var(--muted);font-size:13px}
.app-page{display:block;padding:0;background:var(--bg)}.app-shell{display:grid;width:100%;grid-template-columns:clamp(220px,17vw,280px) minmax(0,1fr);min-height:100dvh}.sidebar{position:sticky;top:0;height:100dvh;align-self:start;width:auto;min-width:0;display:flex;flex-direction:column;padding:24px 14px;border-right:1px solid var(--line);background:#15171d;overflow:hidden;transition:width .22s ease,flex-basis .22s ease,padding .22s ease}.app-shell.is-collapsed{grid-template-columns:0 minmax(0,1fr)}.app-shell.is-collapsed .sidebar{width:0;padding-left:0;padding-right:0;border:0}.sidebar-brand{display:flex;align-items:center;gap:10px;padding:0 11px 28px;color:#d6d8dd;font-size:13px;font-weight:650;letter-spacing:.1em;white-space:nowrap}.nav-label{padding:0 11px 9px;color:#727987;font-size:10px;letter-spacing:.12em;text-transform:uppercase;white-space:nowrap}.nav-list{display:grid;gap:5px}.nav-link{display:flex;align-items:center;gap:12px;min-height:42px;padding:0 11px;border-radius:8px;color:#aeb4bf;font-size:14px;white-space:nowrap}.nav-link:hover,.nav-link.active{background:#252830;color:var(--text)}.nav-link.disabled{opacity:.38;cursor:not-allowed;pointer-events:none}.nav-link.active{box-shadow:inset 3px 0 var(--accent);background:#24272f}.nav-icon{width:18px;text-align:center;color:var(--accent)}.sidebar-bottom{margin-top:auto;padding:14px 11px 2px;border-top:1px solid var(--line);color:var(--muted);font-size:12px;white-space:nowrap}.app-main{display:flex;min-width:0;width:100%;flex-direction:column}.topbar{position:sticky;top:0;z-index:3;height:68px;flex:0 0 68px;display:flex;align-items:center;gap:14px;padding:0 28px;border-bottom:1px solid var(--line);background:#14161b}.nav-toggle{width:40px;height:40px;flex:0 0 40px;margin:0;border:1px solid var(--line);background:#1b1e25;color:var(--text);font-size:20px}.nav-toggle:hover{border-color:#555b66}.topbar-title{font-size:14px;font-weight:600}.topbar-spacer{flex:1}.status-chip{display:inline-flex;align-items:center;gap:7px;padding:5px 10px;border:1px solid #55402e;border-radius:99px;color:#efaa72;font-size:11px}.status-chip:before{content:"";width:6px;height:6px;border-radius:50%;background:var(--accent);box-shadow:0 0 10px #f28c4570}.topbar-user{color:var(--muted);font-size:12px}.app-content{width:100%;max-width:none;margin:0;padding:20px clamp(20px,3vw,52px) 32px}.page-kicker{margin:0 0 8px;color:var(--accent);font-size:11px;font-weight:650;letter-spacing:.13em;text-transform:uppercase}.page-title{margin:0;font-size:28px;letter-spacing:-.035em}.page-description{max-width:720px;margin:9px 0 28px;color:var(--muted);font-size:14px}.content-card{min-width:0;padding:22px 24px;border:1px solid var(--line);border-radius:12px;background:var(--panel)}.content-card h2{margin:0;font-size:15px}.card-heading{display:flex;align-items:center;justify-content:space-between;gap:12px;margin-bottom:9px}.state-label{padding:4px 8px;border:1px solid #55402e;border-radius:99px;color:#efaa72;font-size:11px;white-space:nowrap}.content-card p{margin:0;color:var(--muted);font-size:13px;line-height:1.65}.card-grid{display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:14px}.settings-list{display:grid;grid-template-columns:minmax(0,1fr);align-items:stretch;gap:14px;width:100%}.setting-row{display:flex;align-items:center;justify-content:space-between;gap:20px;padding:14px 0;border-top:1px solid var(--line)}.setting-row:first-of-type{border-top:0}.setting-name{font-size:13px;color:#dfe1e6}.setting-value{color:var(--muted);font-size:13px;text-align:right}.health-ok{color:#efaa72}.scrim{display:none;position:fixed;inset:0;z-index:5;width:auto;height:auto;margin:0;padding:0;border:0;border-radius:0;background:#0008;cursor:default}.scrim:hover{filter:none}

@media(max-width:700px){.app-shell{display:block}.sidebar{position:fixed;inset:0 auto 0 0;z-index:6;height:100dvh;width:min(82vw,280px);flex-basis:min(82vw,280px);transform:translateX(-102%);transition:transform .22s ease;box-shadow:18px 0 40px #0005}.app-shell.nav-open .sidebar{transform:translateX(0)}.app-shell.is-collapsed{display:block}.app-shell.is-collapsed .sidebar{width:min(82vw,280px);padding:24px 14px;border-right:1px solid var(--line)}.scrim{position:fixed;inset:0;z-index:5;background:#0008}.app-shell.nav-open .scrim{display:block}.topbar{padding:0 16px}.app-content{padding:16px 18px 24px}.card-grid{grid-template-columns:1fr}.page-title{font-size:25px}.content-card{padding:19px}}
"""


def page(title, content, body_class=""):
    return f"""<!doctype html><html lang="ko"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><meta name="robots" content="noindex,nofollow"><title>{title} · Lab</title><style>{STYLE}</style></head><body class="{body_class}">{content}</body></html>""".encode()


def login_page(error=False):
    message = '<p class="error">아이디 또는 비밀번호를 확인해 주세요.</p>' if error else ""
    return page("관리자 로그인", f'''<main class="panel"><div class="brand"><span class="mark"></span> LAB CONTROL</div><h1>로그인</h1><p class="sub">관리자 계정으로 계속하세요.</p><div class="steps"><i class="on"></i><i></i></div><form method="post" action="/login"><label for="username">아이디</label><input id="username" name="username" autocomplete="username" pattern="[A-Za-z0-9]+" title="영문과 숫자만 입력할 수 있습니다." oninput="this.value=this.value.replace(/[^A-Za-z0-9]/g, '')" required autofocus><label for="password">비밀번호</label><input id="password" name="password" type="password" autocomplete="current-password" required>{message}<button type="submit">계속</button></form><p class="foot">로컬 UI 시안 · 테스트 전용</p></main>''')


def pin_page(error=False):
    message = '<p class="error">PIN 번호가 올바르지 않습니다.</p>' if error else ""
    return page("PIN 확인", f'''<main class="panel"><div class="brand"><span class="mark"></span> LAB CONTROL</div><h1>PIN 확인</h1><p class="sub">고정 PIN을 입력해 로그인을 완료하세요.</p><div class="steps"><i class="on"></i><i class="on"></i></div><form method="post" action="/pin"><label for="pin">2차 PIN</label><input class="pin" id="pin" name="pin" type="password" inputmode="numeric" pattern="[0-9]{{6}}" maxlength="6" autocomplete="one-time-code" placeholder="••••••" required autofocus>{message}<button type="submit">확인</button></form><a class="back" href="/logout">← 로그아웃하고 돌아가기</a><p class="foot">테스트 PIN: 6자리 숫자</p></main>''')


def app_shell(active, title, content):
    links = [
        ("/dashboard", "⌂", "Dashboard", "dashboard", True),
        ("/research", "◈", "Research", "research", False),
        ("/notes", "▤", "Archive", "notes", False),
        ("/settings", "⚙", "Settings", "settings", True),
        ("/logging", "≡", "Logging", "logging", True),
    ]
    nav = "".join(
        (f'<a class="nav-link{" active" if key == active else ""}" href="{href}"{" aria-current=page" if key == active else ""}><span class="nav-icon">{icon}</span><span>{label}</span></a>'
         if enabled else f'<span class="nav-link disabled" aria-disabled="true"><span class="nav-icon">{icon}</span><span>{label}</span></span>')
        for href, icon, label, key, enabled in links
    )
    template = '''<style>.topbar-user{display:inline-flex;align-items:center;justify-content:center;min-height:34px;padding:0 12px;border:1px solid var(--accent);border-radius:8px;color:#efaa72;font-size:12px;text-decoration:none;transition:background .15s ease,color .15s ease}.topbar-user:hover,.topbar-user:focus-visible{background:#33261d;color:#ffd0a7;outline:none}</style><div class="app-shell" id="appShell"><aside class="sidebar" id="appNav"><div class="sidebar-brand"><span class="mark"></span> LAB CONTROL</div><div class="nav-label">WORKSPACE</div><nav class="nav-list" aria-label="주 메뉴">__NAV__</nav><div class="sidebar-bottom">Local test environment</div></aside><button class="scrim" id="navScrim" aria-label="메뉴 닫기" tabindex="-1"></button><main class="app-main"><header class="topbar"><button class="nav-toggle" id="navToggle" type="button" aria-label="네비게이션 닫기" aria-expanded="true" aria-controls="appNav">☰</button><div class="topbar-title">__TITLE__</div><span class="topbar-spacer"></span><a class="topbar-user" href="/logout" title="로그아웃">admin</a></header><section class="app-content">__CONTENT__</section></main></div><script>
const shell=document.getElementById('appShell');const toggle=document.getElementById('navToggle');const scrim=document.getElementById('navScrim');
function syncNav(){const mobile=window.matchMedia('(max-width: 700px)').matches;const open=mobile?shell.classList.contains('nav-open'):!shell.classList.contains('is-collapsed');toggle.setAttribute('aria-expanded',String(open));toggle.setAttribute('aria-label',open?'네비게이션 닫기':'네비게이션 열기')}
toggle.addEventListener('click',()=>{if(window.matchMedia('(max-width: 700px)').matches){shell.classList.toggle('nav-open')}else{shell.classList.toggle('is-collapsed')}syncNav()});scrim.addEventListener('click',()=>{shell.classList.remove('nav-open');syncNav()});window.addEventListener('resize',syncNav);syncNav();
</script>'''
    return template.replace("__NAV__", nav).replace("__TITLE__", title).replace("__CONTENT__", content)


def page_heading(kicker, title, description):
    return f'<p class="page-kicker">{kicker}</p><h1 class="page-title">{title}</h1><p class="page-description">{description}</p>'


def dashboard_page():
    content = '''<div class="card-grid"><article class="content-card"><div class="card-heading"><h2>인증 상태</h2><span class="state-label">임시 비활성화</span></div><p>로그인 및 PIN 확인은 현재 비활성화되어 있습니다.</p></article><article class="content-card"><div class="card-heading"><h2>실행 환경</h2><span class="state-label">로컬</span></div><p>모의 Gram 서버만 연결되어 있습니다. Codex 작업은 실행하지 않습니다.</p></article></div>'''
    return page("대시보드", app_shell("dashboard", "대시보드", content), "app-page")


def settings_page():
    content = '''<style>
.network-summary{display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:10px;margin-top:14px}.network-item{min-width:0;padding:12px 14px;border:1px solid var(--line);border-radius:9px;background:#15171d}.network-item .setting-name{display:block;margin-bottom:5px;color:var(--muted);font-size:11px}.network-item .setting-value{display:block;overflow-wrap:anywhere;text-align:left;font-size:13px;color:#e4e6eb}
.settings-list{grid-template-columns:repeat(3,minmax(0,1fr));grid-auto-rows:1fr;align-items:stretch;gap:12px}.settings-list .content-card{height:100%;padding:18px}.network-summary{grid-template-columns:1fr;gap:0;margin-top:9px}.network-item{display:flex;align-items:center;justify-content:space-between;gap:8px;padding:10px 0;border:0;border-top:1px solid var(--line);border-radius:0;background:transparent}.network-item:first-child{border-top:0}.network-item .setting-name{flex:0 0 auto;margin:0;font-size:12px}.network-item .setting-value{min-width:0;text-align:right;font-size:12px}.metric-summary{display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:8px;margin-top:9px}.metric-summary .setting-row{display:grid;gap:6px;padding:10px;border:1px solid var(--line);border-radius:8px;background:#15171d}.metric-summary .setting-name{color:var(--muted);font-size:11px}.metric-summary .setting-value{text-align:left;font-size:12px;overflow-wrap:anywhere}
@media(max-width:1000px){.settings-list{grid-template-columns:repeat(2,minmax(0,1fr))}}
@media(max-width:700px){.settings-list{grid-template-columns:1fr}}
.codex-actions{display:flex;gap:9px;margin-top:16px}.codex-actions button{width:auto;height:36px;margin:0;padding:0 14px;border:1px solid #55402e;background:#33261d;color:#efaa72;font-size:12px}.codex-actions button:last-child{border-color:var(--line);background:#20232a;color:#c5cad3}
</style><div class="settings-list"><article class="content-card"><h2>네트워크</h2><div class="network-summary"><div class="network-item"><span class="setting-name">Ethernet IP</span><span class="setting-value" data-health="ethernet">조회 중…</span></div><div class="network-item"><span class="setting-name">Tailscale IP</span><span class="setting-value" data-health="tailscale">조회 중…</span></div></div></article><article class="content-card"><h2>시스템 상태</h2><div class="metric-summary"><div class="setting-row"><span class="setting-name">CPU</span><span class="setting-value" data-health="cpu">조회 중…</span></div><div class="setting-row"><span class="setting-name">RAM</span><span class="setting-value" data-health="ram">조회 중…</span></div></div></article><article class="content-card"><h2>Codex</h2><div class="setting-row"><span class="setting-name">Codex Health Check</span><span class="setting-value" data-health="codex">조회 중…</span></div><div class="codex-actions"><button type="button" disabled title="아직 기능이 연결되지 않았습니다">Codex 실행</button><button type="button" disabled title="아직 기능이 연결되지 않았습니다">Codex 종료</button></div></article></div><script>
async function refreshHealth(){try{const response=await fetch('/health',{cache:'no-store'});if(!response.ok)throw new Error('health request failed');const h=await response.json();const set=(key,value)=>{const el=document.querySelector('[data-health="'+key+'"]');if(el)el.textContent=value};set('ethernet',h.interfaces.ethernet.join(' · ')||'IPv4 주소 없음');set('tailscale',h.interfaces.tailscale.join(' · ')||'연결되지 않음');set('cpu',h.cpu_percent===null?'측정 불가':'사용률 '+h.cpu_percent+'%');set('ram',h.memory.used?(h.memory.total?'사용 '+h.memory.used+' / '+h.memory.total+' ('+h.memory.percent+'%)':'사용 '+h.memory.used+' · 컨테이너 제한 없음'):'측정 불가');set('codex',h.codex.available?'정상 · '+h.codex.version:'CLI 미설치')}catch(e){document.querySelectorAll('[data-health]').forEach(el=>el.textContent='상태 조회 실패')}}
refreshHealth();setInterval(refreshHealth,15000);
</script>'''
    return page("설정", app_shell("settings", "설정", content), "app-page")


def logging_page():
    events = load_login_events()
    samples = load_sample_events()

    def rows(items):
        if not items:
            return '<tr><td class="log-empty" colspan="5">저장된 로그인 이벤트가 없습니다.</td></tr>'
        return "".join(
            "<tr>" + "".join("<td>" + escape(str(item.get(key) or "—")) + "</td>" for key in ("occurred_at", "username", "event", "result", "client_ip")) + "</tr>"
            for item in items
        )

    styles = """<style>
.log-section{margin-bottom:14px}.log-note{margin:8px 0 14px;color:var(--muted);font-size:12px}.log-table-wrap{overflow-x:auto}.log-table{width:100%;border-collapse:collapse;white-space:nowrap;font-size:12px}.log-table th,.log-table td{padding:11px 12px;border-top:1px solid var(--line);text-align:left}.log-table th{color:var(--muted);font-weight:500}.log-table td{color:#dfe1e6}.log-empty{text-align:center!important;color:var(--muted)!important;padding:20px!important}
</style>"""
    content = styles + f'''<article class="content-card log-section"><h2>Login Events</h2><p class="log-note">실제 서비스에서 기록한 이벤트입니다. 비밀번호와 PIN은 저장하지 않습니다.</p><div class="log-table-wrap"><table class="log-table"><thead><tr><th>Time (UTC)</th><th>Account</th><th>Event</th><th>Result</th><th>Client IP</th></tr></thead><tbody>{rows(events)}</tbody></table></div></article><article class="content-card"><h2>Sample Logs</h2><p class="log-note">화면 확인용 예시 데이터입니다. 실제 로그 DB에 입력되지 않습니다.</p><div class="log-table-wrap"><table class="log-table"><thead><tr><th>Time (UTC)</th><th>Account</th><th>Event</th><th>Result</th><th>Client IP</th></tr></thead><tbody>{rows(samples)}</tbody></table></div></article>'''
    return page("Logging", app_shell("logging", "Logging", content), "app-page")


def _ipv4_for_interface(name):
    try:
        import fcntl
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as sock:
            request = struct.pack("256s", name[:15].encode())
            return socket.inet_ntoa(fcntl.ioctl(sock.fileno(), 0x8915, request)[20:24])
    except (OSError, ImportError):
        return None


def _interface_addresses(pattern):
    results = []
    for _, name in socket.if_nameindex():
        if pattern.search(name):
            address = _ipv4_for_interface(name)
            if address and not address.startswith("127."):
                results.append(f"{name}: {address}")
    return results


def _cpu_percent():
    def read():
        with open("/proc/stat", encoding="ascii") as stat:
            values = list(map(int, stat.readline().split()[1:]))
        idle = values[3] + (values[4] if len(values) > 4 else 0)
        return sum(values), idle
    try:
        first_total, first_idle = read()
        time.sleep(0.12)
        second_total, second_idle = read()
        total_delta = second_total - first_total
        return round(100 * (total_delta - (second_idle - first_idle)) / total_delta, 1) if total_delta else 0.0
    except (OSError, ValueError, IndexError):
        return None


def _memory_stats():
    try:
        with open("/sys/fs/cgroup/memory.max", encoding="ascii") as f:
            limit_text = f.read().strip()
        with open("/sys/fs/cgroup/memory.current", encoding="ascii") as f:
            used = int(f.read().strip())
        if limit_text != "max":
            total = int(limit_text)
            return {"used_bytes": used, "total_bytes": total, "percent": round(used * 100 / total) if total else 0, "scope": "container"}
        return {"used_bytes": used, "total_bytes": None, "percent": None, "scope": "container (unlimited)"}
    except (OSError, ValueError):
        pass
    try:
        values = {}
        with open("/proc/meminfo", encoding="ascii") as f:
            for line in f:
                match = re.match(r"(MemTotal|MemAvailable):\s+(\d+)\s+kB", line)
                if match:
                    values[match.group(1)] = int(match.group(2)) * 1024
        total = values["MemTotal"]
        used = total - values["MemAvailable"]
        return {"used_bytes": used, "total_bytes": total, "percent": round(used * 100 / total) if total else 0, "scope": "host"}
    except (OSError, KeyError, ValueError):
        return {"used_bytes": None, "total_bytes": None, "percent": None, "scope": "unknown"}


def _human_bytes(value):
    if value is None:
        return None
    units = ("B", "KB", "MB", "GB", "TB")
    size = float(value)
    for unit in units:
        if size < 1024 or unit == units[-1]:
            return f"{size:.1f} {unit}" if unit != "B" else f"{int(size)} B"
        size /= 1024


def _codex_status():
    executable = shutil.which("codex")
    if not executable:
        return {"available": False, "version": None}
    try:
        result = subprocess.run([executable, "--version"], capture_output=True, text=True, timeout=2, check=False)
        version = (result.stdout or result.stderr).strip().splitlines()[0]
        return {"available": result.returncode == 0, "version": version[:120] if result.returncode == 0 else "실행 확인 실패"}
    except (OSError, subprocess.TimeoutExpired):
        return {"available": False, "version": "응답 없음"}


def health_payload(path, headers):
    memory = _memory_stats()
    interfaces = {
        "ethernet": _interface_addresses(re.compile(r"^(?:ens|eno|enp|enx|eth)")),
        "tailscale": _interface_addresses(re.compile(r"^tailscale\d*$")),
    }
    if not interfaces["tailscale"] and shutil.which("tailscale"):
        try:
            result = subprocess.run(["tailscale", "ip", "-4"], capture_output=True, text=True, timeout=2, check=False)
            if result.returncode == 0:
                interfaces["tailscale"] = [f"tailscale: {ip}" for ip in result.stdout.split()]
        except (OSError, subprocess.TimeoutExpired):
            pass
    return {
        "service": "gram-mock", "ok": True, "path": path,
        "headers": {key: headers.get(key) for key in ("Host", "X-Real-IP", "X-Forwarded-For", "X-Forwarded-Proto")},
        "interfaces": interfaces,
        "cpu_percent": _cpu_percent(),
        "memory": {**memory, "used": _human_bytes(memory["used_bytes"]), "total": _human_bytes(memory["total_bytes"])},
        "codex": _codex_status(),
        "metrics_scope": "모의 서버 컨테이너 기준; CPU는 호스트 통계 (그램 배포 시 해당 실행 환경 기준)",
    }


def placeholder_page(active, title):
    content = f'<p class="page-kicker">Workspace</p><h1 class="page-title">{title}</h1><p class="page-description">이 메뉴는 이후 작업 관리 UI 구상에 맞춰 채울 예정입니다.</p><article class="content-card"><h2>아직 연결되지 않았습니다</h2><p>현재는 네비게이션 흐름을 확인하기 위한 화면입니다.</p></article>'
    return page(title, app_shell(active, title, content), "app-page")


class Handler(BaseHTTPRequestHandler):
    def _session(self):
        jar = cookies.SimpleCookie(self.headers.get("Cookie", ""))
        return jar.get("lab_session").value if jar.get("lab_session") else None

    def _send(self, body, status=200, headers=()):
        self.send_response(status)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        for key, value in headers:
            self.send_header(key, value)
        self.end_headers()
        self.wfile.write(body)

    def _redirect(self, location, cookie=None):
        headers = [("Location", location)]
        if cookie:
            headers.append(("Set-Cookie", cookie))
        self._send(b"", 303, headers)

    def _form(self):
        length = min(int(self.headers.get("Content-Length", "0")), 8192)
        raw = self.rfile.read(length).decode("utf-8", "replace")
        return {key: values[0] for key, values in parse_qs(raw).items()}

    def do_GET(self):
        path = urlparse(self.path).path
        if path == "/":
            self._redirect("/dashboard")
        elif path == "/login":
            self._send(login_page())
        elif path == "/pin":
            self._send(pin_page())
        elif path == "/logout":
            session = self._session()
            if session:
                SESSIONS.discard(session)
            record_login_event("admin", "logout", "session_ended", self.headers.get("X-Forwarded-For", self.client_address[0]).split(",", 1)[0].strip())
            self._redirect("/login", "lab_session=; Path=/; Max-Age=0; HttpOnly; SameSite=Lax")
        elif path == "/dashboard":
            self._send(dashboard_page())
        elif path == "/settings":
            self._send(settings_page())
        elif path == "/logging":
            self._send(logging_page())
        elif path in ("/research", "/notes"):
            self._send(page("비활성화", '<main class="panel"><h1>현재 비활성화된 페이지입니다.</h1><a href="/dashboard">대시보드로 이동</a></main>'), 404)
        elif path in ("/health", "/__mock__/echo"):
            payload = health_payload(self.path, self.headers)
            body = (json.dumps(payload, ensure_ascii=False, indent=2) + "\n").encode()
            self.send_response(200)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            self.wfile.write(body)
            print(f"{self.command} {self.path} host={self.headers.get('Host')}", flush=True)
        else:
            self._send(page("Not found", '<main class="panel"><h1>404</h1><a href="/settings">설정으로</a></main>'), 404)

    def do_POST(self):
        path = urlparse(self.path).path
        form = self._form()
        client_ip = self.headers.get("X-Forwarded-For", self.client_address[0]).split(",", 1)[0].strip()
        if path == "/login":
            record_login_event(form.get("username", "unknown"), "login", "auth_disabled", client_ip)
            self._redirect("/dashboard")
        elif path == "/pin":
            record_login_event("admin", "pin_check", "auth_disabled", client_ip)
            self._redirect("/dashboard")
        else:
            self._redirect("/settings")

    def log_message(self, fmt, *args):
        print(f"{self.address_string()} {fmt % args}", flush=True)


init_database()
ThreadingHTTPServer(("0.0.0.0", 3000), Handler).serve_forever()
