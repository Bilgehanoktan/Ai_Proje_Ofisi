"""Read-only inventory of quota evidence and reservation eligibility."""
from collections import deque
import datetime as dt
import html
import json
import math
import sqlite3
from threading import Lock

import dashboard
from agent_manager import time_value

CATALOG = {
    "codex-01": ("OpenAI", "Codex", "%", "Manuel · süreli App Server"),
    "codex-02": ("OpenAI", "Codex", "%", "Devre dışı"),
    "agy-gemini": ("Google", "Antigravity Gemini", "%", "Manuel"),
    "agy-claude": ("Google", "Antigravity Claude", "%", "Manuel"),
    "kaggle-gpu": ("Kaggle", "GPU", "saat", "Otomatik · Bridge okuması"),
    "kaggle-tpu": ("Kaggle", "TPU", "saat", "Otomatik · Bridge okuması"),
    "ollama": ("Yerel", "Ollama", "—", "Kaynak tanımı · ölçüm yok"),
}


def stamp(value):
    return value.isoformat(timespec="seconds") if value else None


def amount(value):
    if isinstance(value, str) and value.endswith("h"):
        try:
            value = float(value[:-1])
        except ValueError:
            return None
    return value if type(value) in (int, float) and 0 <= value <= 10**9 and math.isfinite(value) else None


def manager_records(root):
    data = dashboard.quota_data(root)
    with dashboard.readonly(root / dashboard.MANAGER / "usage-v011.sqlite3") as db:
        events = db.execute("""SELECT time,event,profile,detail FROM events
            WHERE event IN ('MANUAL_QUOTA','PROVIDER_QUOTA') ORDER BY id DESC LIMIT 80""").fetchall()
    history = []
    for event in events:
        try:
            detail = json.loads(event["detail"])
            short, weekly = amount(detail["short"]), amount(detail["weekly"])
            if event["profile"] not in CATALOG or short is None or weekly is None:
                continue
            source = "MANUAL" if event["event"] == "MANUAL_QUOTA" else "APP_SERVER"
            observed = stamp(time_value(detail.get("observed") or event["time"]))
            history.append((event["profile"], observed, min(short, weekly), source))
        except (ValueError, TypeError, KeyError):
            continue
    return data, history


class History:
    def __init__(self):
        self.lock = Lock()
        self.samples = deque(maxlen=60)

    def record(self, kaggle):
        observed = stamp(time_value(kaggle.get("measured")))
        if observed:
            with self.lock:
                for kind, row in (kaggle.get("quotas") or {}).items():
                    item = ("kaggle-" + kind.lower(), observed, amount(row[1]), "BRIDGE")
                    if item not in self.samples and item[0] in CATALOG and item[2] is not None:
                        self.samples.appendleft(item)

    def read(self):
        with self.lock:
            return list(self.samples)


def build(root, kaggle, cache_status, history, reader=manager_records, now=None):
    now = now or dt.datetime.now(dt.timezone.utc)
    try:
        data, recorded = reader(root)
        connected = True
    except (OSError, ValueError, sqlite3.Error):
        data, recorded, connected = {}, [], False
    history.record(kaggle)
    all_history = sorted([*history.read(), *recorded], key=lambda x: x[1] or "", reverse=True)
    profiles = {row["profile"]: row for row in data.get("profiles", [])}
    rows = []
    for key, (provider, profile, unit, method) in CATALOG.items():
        q = profiles.get(key, {})
        raw = q.get("snapshot") or {}
        measured = time_value(raw.get("checked"))
        resets = [stamp(t) for col in ("short_reset", "weekly_reset") if (t := time_value(raw.get(col)))]
        current = q.get("remaining")
        old = min(raw["short"], raw["weekly"]) if raw else None
        availability = ("MANAGER_OK" if connected else "MANAGER_ERROR") if unit == "%" else "UNKNOWN"
        policy = q.get("normal_policy", "UNAVAILABLE")
        eligible = bool(q.get("manual_review_eligible") and current is not None)
        source = next((item[3] for item in all_history
                       if item[0] == key and item[1] == stamp(measured)), None)
        if provider == "Kaggle":
            sample = (kaggle.get("quotas") or {}).get(profile)
            measured = time_value(kaggle.get("measured"))
            availability = ("PARTIAL" if kaggle.get("errors") else "CONNECTED") if kaggle.get("connected") else cache_status
            source, policy = ("BRIDGE" if sample else None), "CLOUD_DISPATCH_DISABLED"
            if sample:
                old = amount(sample[1])
                reset = time_value(sample[3])
                resets = [stamp(reset)] if reset else []
                if (cache_status == "FRESH" and measured and 0 <= (now - measured).total_seconds() <= 60
                        and reset and now < reset and old is not None):
                    current = old
        reservations = sum(x.get("profile") == key for x in data.get("reserved", []))
        rows.append(dict(key=key, provider=provider, profile=profile, current=current, previous=old,
                         unit=unit, method=method, source=source, measured=stamp(measured), resets=resets,
                         state="CURRENT" if current is not None else "STALE" if old is not None else "UNKNOWN",
                         availability=availability, policy=policy, review=eligible, reserved=reservations))
    return rows, all_history[:30]


def reservation_preview(resource, amount_requested):
    """A conservative calculation only. Resource balances are never changed here."""
    amount_requested = amount(amount_requested)
    remaining = resource.get("current")
    return {"resource": resource["key"], "unit": resource["unit"], "dispatch_allowed": False,
            "persisted": False,
            "fits_snapshot": bool(amount_requested and remaining is not None and amount_requested <= remaining)}


def render(rows, history, route):
    esc = lambda x: html.escape(str(x if x is not None else "—"), quote=True)
    cards = "".join(f'''<article><p>{esc(row["provider"])} · {esc(row["key"])}</p>
<h2>{esc(row["profile"])}</h2><strong>{esc(row["current"])} {esc(row["unit"])}</strong>
<p>{esc(row["state"])} · {esc(row["availability"])}</p>
<dl><dt>Son kayıt</dt><dd>{esc(row["previous"])}</dd><dt>Ölçüm (UTC)</dt><dd>{esc(row["measured"])}</dd>
<dt>Reset (UTC)</dt><dd>{esc(" / ".join(row["resets"]) or None)}</dd>
<dt>Ölçüm yöntemi</dt><dd>{esc(row["method"])} · {esc(row["source"])}</dd>
<dt>Görev uygunluğu</dt><dd>{esc(row["policy"])}</dd>
<dt>Mevcut rezervasyon</dt><dd>{esc(row["reserved"])}</dd></dl></article>''' for row in rows)
    past = "".join("<tr>" + "".join(f"<td>{esc(x)}</td>" for x in event) + "</tr>" for event in history)
    return f'''<!doctype html><html lang="tr"><meta charset="utf-8"><meta name="viewport"
content="width=device-width,initial-scale=1"><meta http-equiv="refresh" content="12">
<title>Birleşik Kaynak Yönetimi</title><style>
*{{box-sizing:border-box}}body{{margin:0;background:#141b20;color:#f4f0e5;font:16px system-ui}}
main{{max-width:1550px;margin:auto;padding:clamp(16px,4vw,52px)}}a{{color:#c3e9ac}}
nav{{display:flex;gap:18px;flex-wrap:wrap}}h1{{font-size:clamp(1.9rem,4vw,3.2rem)}}
.grid{{display:grid;grid-template-columns:repeat(auto-fit,minmax(min(100%,290px),1fr));gap:14px}}
article,section{{background:#212d34;border:1px solid #435560;padding:18px;border-radius:10px}}
strong{{font:1.6rem ui-monospace,monospace;color:#c3e9ac}}dd{{margin:2px 0 10px;overflow-wrap:anywhere}}
section{{margin-top:16px;overflow:auto}}table{{width:100%;border-collapse:collapse}}
td,th{{padding:8px;text-align:left;border-bottom:1px solid #435560}}
</style><main><nav><a href="{esc(route)}">Yönetim</a>
<a href="{esc(route)}/kaggle">Kaggle</a><a href="{esc(route)}/resources">Yenile</a></nav>
<h1>Birleşik Kaynak Yönetimi</h1>
<p>Bulut yürütme ve otomatik görev gönderimi kapalı. Yeni rezervasyon oluşturulmaz.</p>
<div class="grid">{cards}</div><section><h2>Kota geçmişi</h2>
<p>Kayıtlı ajan kotaları ve bu sunucu oturumundaki Kaggle ölçümleri.</p>
<table><thead><tr><th>Kaynak</th><th>Ölçüm (UTC)</th><th>Kalan</th><th>Yöntem</th></tr></thead>
<tbody>{past}</tbody></table></section></main></html>'''
