"""Read-only live agent view. Terminal observations and native task signals are separate."""

from collections import deque
import datetime as dt
import html
import re
import sqlite3

import controller
import dashboard
import manager
import runtime


STATES = frozenset({"IDLE", "RUNNING", "WAITING_APPROVAL", "WAITING_INPUT",
                    "COMPLETED", "FAILED", "OFFLINE", "UNKNOWN"})
NATIVE_STATES = {"idle": "IDLE", "working": "RUNNING", "waiting_approval": "WAITING_APPROVAL",
                 "waiting_input": "WAITING_INPUT", "completed": "COMPLETED", "failed": "FAILED"}
TERMINALS = {"RUNNING": "CONNECTED", "RUNNING_UNCLASSIFIED": "CONNECTED",
             "EXITED": "EXITED", "MISSING": "MISSING"}
PROFILES = {"codex-01": "OpenAI · Codex", "agy-claude": "Google · Antigravity"}
MAX_NATIVE_AGE = 120
MODEL_ID = re.compile(r"(?:gpt-|codex-|claude-|gemini-|o[134]-)[a-zA-Z0-9._-]{1,100}")


def hook_diagnostics(call=runtime.fixed_call):
    result = call(["agent", "hook", "status", "codex", "antigravity"])
    if not isinstance(result, dict) or not isinstance(result.get("providers"), list):
        raise runtime.RuntimeErrorReport("HOOK_STATUS_UNAVAILABLE")
    return {row["provider"]: row.get("state") == "installed" for row in result["providers"]
            if isinstance(row, dict) and row.get("provider") in ("codex", "antigravity")}


def time_value(value):
    if not isinstance(value, str) or len(value) > 40:
        return None
    try:
        parsed = dt.datetime.fromisoformat(value)
        return parsed.astimezone(dt.timezone.utc) if parsed.tzinfo is not None else None
    except (ValueError, OverflowError):
        return None


def stamp(value):
    return value.isoformat(timespec="seconds") if value is not None else None


def native_signal(record, observed):
    unknown = {"state": "UNKNOWN", "reason": "NO_FRESH_NATIVE_HOOK",
               "activity": None, "heartbeat": None, "task": None, "model": None}
    if not record or record.get("source") != "hook":
        return unknown
    activity = time_value(record.get("updated_at"))
    heartbeat = time_value(record.get("heartbeat_at"))
    if heartbeat and not 0 <= (observed - heartbeat).total_seconds() <= MAX_NATIVE_AGE:
        heartbeat = None
    if not activity or not 0 <= (observed - activity).total_seconds() <= MAX_NATIVE_AGE:
        return dict(unknown, heartbeat=stamp(heartbeat))
    raw_state = record.get("state")
    state = NATIVE_STATES.get(raw_state, "UNKNOWN") if isinstance(raw_state, str) else "UNKNOWN"
    # cmux's generic blocked/done labels do not identify an approval, input, or outcome.
    task = record.get("task_id")
    correlated = state in {"RUNNING", "WAITING_APPROVAL", "WAITING_INPUT"}
    if not correlated or not isinstance(task, str) or not re.fullmatch(r"task_[a-zA-Z0-9-]{1,64}", task):
        task = None
    model = record.get("model")
    if not isinstance(model, str) or not MODEL_ID.fullmatch(model):
        model = None
    return {"model": model, "state": state, "reason": "NATIVE_HOOK" if state != "UNKNOWN" else "NATIVE_STATE_AMBIGUOUS",
            "activity": stamp(activity), "heartbeat": stamp(heartbeat), "task": task}


def native_records(generation, call=runtime.fixed_call):
    if not generation or controller.server(call) != generation:
        raise runtime.RuntimeErrorReport("SERVER_GENERATION_CHANGED")
    rows = controller.rows(call, ["agent", "list"])
    if controller.server(call) != generation:
        raise runtime.RuntimeErrorReport("SERVER_GENERATION_CHANGED")
    return rows


def registry_events(root):
    dashboard.verify(root, dashboard.REGISTRY)
    with dashboard.readonly(root / dashboard.REGISTRY / "registry.sqlite3") as db:
        return list(db.execute(
            "SELECT name, observed_at, state FROM observations ORDER BY id DESC LIMIT 30"))


class AgentManager:
    def __init__(self, snapshot=dashboard.snapshot, native=native_records,
                 events=registry_events, clock=lambda: dt.datetime.now(dt.timezone.utc), hooks=None):
        self.snapshot = snapshot
        self.native = native
        self.events = events
        self.clock = clock
        self.hooks = hooks
        self.previous = {}
        self.changes = deque(maxlen=30)

    def refresh(self, root):
        snapshot = self.snapshot(root)
        sections = snapshot["sections"]
        before = sections["server_before"].get("data")
        after = sections["server_after"].get("data")
        generation = before if before and before == after else None
        errors = [label for label in ("registry", "quota") if not sections[label].get("ok")]
        try:
            hooks = self.native(generation)
        except runtime.RuntimeErrorReport as exc:
            hooks = []
            errors.append("native")
            if str(exc) == "SERVER_GENERATION_CHANGED":
                generation = None
        observed = self.clock()
        at = stamp(observed)
        quotas = {q["profile"]: q for q in sections["quota"].get("data", {}).get("profiles", [])}
        registered = at if generation else None
        agents = []
        for row in sections["registry"].get("data", {}).get("agents", []):
            name = row["name"]
            profile = row["profile"]
            if dashboard.EXPECTED.get(name) != profile:
                continue
            live = row["live"]
            terminal_id = row["terminal_id"]
            trusted = generation and row["generation"] == generation
            terminal = TERMINALS.get(live["state"], "UNKNOWN") if trusted else "UNKNOWN"
            try:
                hook = controller.by_terminal(hooks, terminal_id, "terminal_id") if terminal == "CONNECTED" else None
            except runtime.RuntimeErrorReport:
                hook = None
                errors.append("ambiguous_native")
            native = native_signal(hook, observed)

            identity = (generation, terminal_id) if terminal == "CONNECTED" else None
            revision = live.get("stream_revision") if identity else None
            current = (terminal, native["state"], native["task"])
            prior_identity, prior_revision, previous_activity, previous_state = self.previous.get(
                name, (None, None, None, None))
            activity = previous_activity if identity and identity == prior_identity else None
            if (identity and identity == prior_identity and revision is not None
                    and prior_revision is not None and revision != prior_revision):
                activity = at
            if current != previous_state:
                self.changes.appendleft((name, at, "Ekran gözlemi", " / ".join(current[:2])))
            self.previous[name] = (identity, revision, activity, current)
            quota = quotas.get(profile, {})
            agents.append({
                "name": name, "provider": PROFILES[profile], "profile": profile,
                "profile_model": manager.PROFILES[profile][2],
                "terminal_id": terminal_id if runtime.valid_id(terminal_id, "term") else None,
                "terminal": terminal, "terminal_heartbeat": registered if terminal == "CONNECTED" else None,
                "state": "OFFLINE" if terminal in {"MISSING", "EXITED"} else native["state"],
                "native": native, "terminal_activity": activity,
                "remaining": quota.get("remaining"), "quota_status": quota.get("status"),
                "quota_at": stamp(time_value((quota.get("snapshot") or {}).get("checked"))),
            })
        try:
            history = [(name, stamp(time_value(when)), "Ajan sicili", state)
                       for name, when, state in self.events(root)
                       if name in dashboard.EXPECTED and state in TERMINALS]
        except (OSError, ValueError, sqlite3.Error):
            history = []
            errors.append("history")
        combined = sorted([*self.changes, *history], key=lambda event: event[1] or "", reverse=True)
        try:
            installed = self.hooks() if self.hooks and not hooks else {}
        except runtime.RuntimeErrorReport:
            installed = {}
            errors.append("hook_status")
        return {"agents": agents, "events": combined[:30], "observed_at": at, "installed": installed,
                "native_records": len(hooks),
                "connected": bool(generation), "errors": sorted(set(errors))}


def render(view, route):
    def esc(value):
        return html.escape(str(value if value is not None else "—"), quote=True)

    labels = {"registry": "Ajan sicili okunamadı", "quota": "Kota kaynağı okunamadı",
              "native": "Native kayıt okunamadı", "ambiguous_native": "Native kayıt eşleşmesi belirsiz",
              "history": "Sicil geçmişi okunamadı", "hook_status": "Hook kurulum durumu okunamadı"}
    cards = []
    for row in view["agents"]:
        native = row["native"]
        quota = f'%{esc(row["remaining"])}' if row["remaining"] is not None else "—"
        fields = (
            ("Sağlayıcı", row["provider"]), ("Profil", row["profile"]),
            ("Profildeki model ailesi", row["profile_model"]), ("Canlı model", native["model"]),
            ("Terminal ID", row["terminal_id"]), ("Terminal bağlantısı", row["terminal"]),
            ("Terminal heartbeat · doğrulanmış okuma", row["terminal_heartbeat"]),
            ("Native heartbeat", native["heartbeat"]), ("Native son aktivite", native["activity"]),
            ("Terminalde son gözlenen değişim", row["terminal_activity"]),
            ("Aktif görev", native["task"]), ("Kota · kayıtlı", quota),
            ("Kota geçerliliği", row["quota_status"]), ("Kota ölçümü", row["quota_at"]),
        )
        details = "".join(f"<div><dt>{key}</dt><dd>{esc(value)}</dd></div>" for key, value in fields)
        cards.append(f'''<article><header><h2>{esc(row["name"])}</h2>
<span class="status">{esc(row["state"])}</span></header>
<p>Native görev durumu <strong>{esc(native["state"])}</strong> · {esc(native["reason"])}</p>
<dl>{details}</dl></article>''')
    events = "".join(f'<tr>{"".join(f"<td>{esc(cell)}</td>" for cell in event)}</tr>'
                     for event in view["events"])
    history = ('<div class="scroll"><table><thead><tr><th>Ajan</th><th>UTC</th><th>Kaynak</th>'
               '<th>Durum</th></tr></thead><tbody>' + events + '</tbody></table></div>'
               if events else "<p>Kayıtlı durum değişimi yok.</p>")
    errors = "".join(f'<li>{esc(labels[key])}</li>' for key in view["errors"] if key in labels)
    connection = "cmux bağlantısı doğrulandı" if view["connected"] else "cmux bağlantısı doğrulanamadı"
    installation = view.get("installed", {})
    diagnostic = ""
    if installation and not view.get("native_records"):
        providers = ", ".join(name for name, enabled in sorted(installation.items()) if enabled)
        if providers:
            diagnostic = f"<p>Kurulu hook: {esc(providers)}. Bu oturumda native ajan kaydı yok.</p>"
    return f'''<!doctype html><html lang="tr"><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<meta http-equiv="refresh" content="15"><title>Live Agent Manager</title>
<style>
*{{box-sizing:border-box}}body{{margin:0;background:#111922;color:#eef4fa;font:16px system-ui}}
main{{max-width:1660px;margin:auto;padding:clamp(16px,4vw,56px)}} nav,header{{display:flex;
flex-wrap:wrap;align-items:center;justify-content:space-between;gap:12px}}
h1{{font-size:clamp(2rem,4.8vw,3.6rem);letter-spacing:-.05em;margin:.45em 0 .15em}}
h2{{font-size:1.18rem;margin:0}} p,dt,th{{color:#b8c7d6}} a{{color:#b3ddfa}}
:focus-visible{{outline:3px solid #88d8ff;outline-offset:4px}}
.grid{{display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:16px;margin:18px 0}}
article,section{{padding:clamp(16px,2.2vw,30px);border:1px solid #375168;border-radius:12px;background:#1a2835}}
.status{{font:700 1rem ui-monospace,monospace;color:#ffe0a3}} dl{{display:grid;
grid-template-columns:repeat(2,minmax(0,1fr));gap:14px;margin-bottom:0}}
dt{{font-size:.83rem}} dd{{margin:4px 0 0;overflow-wrap:anywhere}}
.scroll{{overflow:auto}}table{{width:100%;border-collapse:collapse}}th,td{{text-align:left;
padding:10px 8px;border-bottom:1px solid #375168;overflow-wrap:anywhere}}
@media(max-width:760px){{.grid{{grid-template-columns:1fr}}}}
</style><main><nav aria-label="Control Center"><a href="{esc(route)}">Yönetim</a>
<a href="{esc(route)}/monitor">Mevcut izleme</a><a href="{esc(route)}/kaggle">Kaggle Compute Center</a>
<a href="{esc(route)}/agents">Ajanları yenile</a></nav>
<h1>Live Agent Manager</h1><p>{connection} · Veri okuma (UTC) {esc(view["observed_at"])}
 · 15 sn yenileme</p>
<p>Bulut yürütme ve otomatik görev gönderimi kapalı.</p>{diagnostic}
{f'<ul aria-label="Okuma hataları">{errors}</ul>' if errors else ''}
<div class="grid">{"".join(cards) or "<p>Okunabilir ajan kaydı yok.</p>"}</div>
<section><h2>Olay geçmişi</h2><p>Ajan sicili ve bu panel oturumunda gözlenen geçişler.</p>
{history}</section></main></html>'''
