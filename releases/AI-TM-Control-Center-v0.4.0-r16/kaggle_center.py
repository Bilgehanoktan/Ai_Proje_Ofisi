"""Read-only Kaggle views backed by the installed Compute Bridge."""

import datetime as dt
import html
import json
import os
from pathlib import Path
import re
import subprocess
from concurrent.futures import ThreadPoolExecutor
from urllib.parse import quote

ACTIVE = {"QUEUED", "RUNNING"}
DONE = {"COMPLETE", "COMPLETED"}
STATUS = re.compile(r'^([\w-]+/[\w-]+) has status "(?:KernelWorkerStatus\.)?([A-Z_]+)"$', re.M)
REFERENCE = re.compile(r"[a-z0-9_-]+/[a-z0-9_-]+")


class BridgeError(Exception):
    pass


def read(operation, reference=None, *, bridge='kaggle'):
    if bridge not in {'kaggle', 'gpu'} or (bridge == 'gpu' and operation not in {'status', 'output'}):
        raise BridgeError('READ_OPERATION_REQUIRED')
    if operation not in {"quota", "list", "status", "output", "job-status"}:
        raise BridgeError("READ_OPERATION_REQUIRED")
    if operation == "job-status" and not REFERENCE.fullmatch(reference or ""):
        raise BridgeError("INVALID_JOB_REFERENCE")
    system = os.environ.get("SystemRoot")
    if not system:
        raise BridgeError("WINDOWS_BRIDGE_UNAVAILABLE")
    powershell = Path(system) / "System32/WindowsPowerShell/v1.0/powershell.exe"
    script = Path(__file__).with_name("bridge-read.ps1")
    command = [str(powershell), "-NoProfile", "-NonInteractive", "-File", str(script), operation]
    if reference:
        command.append(reference)
    if bridge == 'gpu':
        command.extend(['-BridgeName', 'gpu'])
    try:
        result = subprocess.run(command, stdin=subprocess.DEVNULL, capture_output=True,
                                encoding="utf-8", errors="replace", timeout=8)
    except subprocess.TimeoutExpired:
        raise BridgeError("BRIDGE_TIMEOUT") from None
    except OSError:
        raise BridgeError("BRIDGE_UNAVAILABLE") from None
    if result.returncode:
        if result.returncode == 20:
            raise BridgeError("BRIDGE_PROFILE_UNSUPPORTED")
        if operation == "job-status" and re.search(r"\b404\b", result.stderr):
            raise BridgeError("KAGGLE_JOB_STATUS_NOT_FOUND")
        raise BridgeError("BRIDGE_READ_FAILED")
    return result.stdout


def table_rows(raw, header):
    lines = [line.strip() for line in raw.splitlines() if line.strip()]
    if len(lines) < 2 or lines[0].split() != header or not re.fullmatch(r"[- ]+", lines[1]):
        raise BridgeError("BRIDGE_FORMAT_UNRECOGNIZED")
    return lines[2:]


def quota_rows(raw):
    result = {}
    for line in table_rows(raw, ["resource", "used", "remaining", "total", "refreshAt"]):
        values = line.split()
        if values[0] in {"GPU", "TPU"}:
            if (len(values) != 5 or values[0] in result
                    or any(not re.fullmatch(r"\d+(?:\.\d+)?h", value) for value in values[1:4])):
                raise BridgeError("BRIDGE_QUOTA_INVALID")
            result[values[0]] = values[1:]
    return result


def list_rows(raw):
    jobs = {}
    for line in table_rows(raw, ["ref", "title", "author", "lastRunTime", "totalVotes"]):
        parts = re.split(r"\s{2,}", line)
        if len(parts) != 5 or not REFERENCE.fullmatch(parts[0]):
            raise BridgeError("BRIDGE_LIST_INVALID")
        reference, title, _, last_run, _ = parts
        jobs[reference] = {"title": title, "last_run": last_run}
    return jobs


def status_row(raw):
    match = STATUS.search(raw)
    if not match:
        raise BridgeError("BRIDGE_STATUS_INVALID")
    return match.groups()


def pilot_report(raw):
    # The wrapper prints the artifact path, then the report JSON if present.
    marker = re.search(r"^RESULTS:[^\n]*\n", raw, re.M)
    report = raw[marker.end():].strip() if marker else ""
    if not report:
        return None
    try:
        data = json.loads(report)
    except ValueError:
        raise BridgeError("TPU_REPORT_INVALID") from None
    if (not isinstance(data, dict) or data.get("status") != "PASS"
            or data.get("backend") != "tpu" or type(data.get("device_count")) is not int
            or data["device_count"] != 8 or not isinstance(data.get("compute_checks"), list)
            or len(data["compute_checks"]) != 8
            or any(check is not True for check in data["compute_checks"])):
        raise BridgeError("TPU_REPORT_INVALID")
    return {"backend": "tpu", "device_count": 8, "successful_checks": 8}


def collect(reader=read, clock=lambda: dt.datetime.now(dt.timezone.utc)):
    errors = {}

    def load(operation, parser, fallback, reference=None):
        try:
            raw = reader(operation) if reference is None else reader(operation, reference)
            return parser(raw)
        except BridgeError as exc:
            errors[reference or operation] = str(exc)
            return fallback

    with ThreadPoolExecutor(max_workers=4) as pool:
        quota_task = pool.submit(load, "quota", quota_rows, None)
        list_task = pool.submit(load, "list", list_rows, None)
        pilot_task = pool.submit(load, "status", status_row, (None, None))
        quotas = quota_task.result()
        measured = clock().isoformat(timespec="seconds") if quotas else None
        jobs = list_task.result()
        pilot, state = pilot_task.result()
        tracked = (jobs or {}).copy()
        if pilot:
            tracked.setdefault(pilot, {"title": "TPU pilotu", "last_run": None})
            tracked[pilot]["state"] = state

        def job_state(reference):
            found, status = load("job-status", status_row, (None, None), reference)
            if found is not None and found != reference:
                errors[reference] = "BRIDGE_STATUS_REFERENCE_MISMATCH"
            return status if found == reference else None

        pending = {ref: pool.submit(job_state, ref) for ref in
                   [ref for ref in tracked if ref != pilot][:8]}
        output_task = pool.submit(load, "output", pilot_report, None) if state in DONE else None
        for ref, task in pending.items():
            tracked[ref]["state"] = task.result()
        report = output_task.result() if output_task else None
        if report and load("status", status_row, (None, None)) != (pilot, state):
            errors["output"] = "PILOT_CHANGED_DURING_READ"
            report = None
    return {"quotas": quotas, "measured": measured, "jobs": tracked, "pilot": pilot,
            "pilot_state": state, "report": report, "errors": errors,
            "connected": quotas is not None or jobs is not None or pilot is not None}


def render(data, route):
    def esc(value):
        return html.escape(str(value if value is not None else "—"), quote=True)

    cards = []
    for resource in ("GPU", "TPU"):
        quota = (data["quotas"] or {}).get(resource)
        remaining = f"{esc(quota[1])} / {esc(quota[2])}" if quota else "Veri yok"
        reset = f"<p>Kullanılan {esc(quota[0])} · Kota yenileme {esc(quota[3])}</p>" if quota else ""
        cards.append(f"<article><h2>{resource} kotası</h2><strong>{remaining}</strong>{reset}</article>")

    def job_table(jobs, empty, outcomes=False):
        def output_cell(ref):
            if not outcomes:
                return ""
            url = "https://www.kaggle.com/code/" + quote(ref, safe="/") + "/output"
            return f'<td><a href="{esc(url)}" rel="noreferrer">Kaggle çıktıları</a></td>'

        rows = "".join(
            f'<tr><td>{esc(job["title"] or ref.split("/")[-1])}</td>'
            f'<td>{esc(job.get("state") or "Bilinmiyor")}</td><td>{esc(job["last_run"])}</td>'
            f'{output_cell(ref)}</tr>'
            for ref, job in jobs.items())
        if not rows:
            return f"<p>{empty}</p>"
        outputs = "<th>Sonuç</th>" if outcomes else ""
        return ('<div class="scroll"><table><thead><tr><th>Görev</th><th>Durum</th>'
                f'<th>Son çalıştırma</th>{outputs}</tr></thead><tbody>{rows}</tbody></table></div>')

    jobs = data["jobs"]
    active = {ref: job for ref, job in jobs.items() if job.get("state") in ACTIVE}
    unknown = sum(job.get("state") is None for job in jobs.values())
    report = data["report"]
    result = (f'TPU hesaplama PASS · {esc(report["device_count"])} cihaz · '
              f'{esc(report["successful_checks"])} hesaplama kontrolü'
              if report else "Doğrulanmış TPU hesaplama çıktısı yok.")
    failures = "".join(f"<li>{esc(key.rsplit('/', 1)[-1])} · {esc(value)}</li>"
                       for key, value in sorted(data["errors"].items()))
    connection = "Bağlı" if data["connected"] else "Bağlantı kurulamadı"
    if failures and data["connected"]:
        connection = "Kısmi bağlantı"
    return f'''<!doctype html><html lang="tr"><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<meta http-equiv="refresh" content="60"><title>Kaggle Compute Center</title>
<style>
*{{box-sizing:border-box}}body{{margin:0;background:#10161b;color:#f2f4f2;font:16px system-ui}}
main{{max-width:1680px;margin:auto;padding:clamp(16px,4vw,56px)}} header,nav{{display:flex;
flex-wrap:wrap;align-items:center;justify-content:space-between;gap:16px}}
h1{{font-size:clamp(1.8rem,4vw,3.5rem);letter-spacing:-.05em;margin:.3em 0}}
h2{{font-size:1.1rem;margin:0}} p,th{{color:#becbd0}} a{{color:#a9eac3}}
.grid{{display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:16px;margin:16px 0}}
article,section{{background:#19232a;border:1px solid #34464e;padding:clamp(16px,2vw,28px);border-radius:12px}}
article strong{{font:700 clamp(1.4rem,3vw,2.6rem) ui-monospace,monospace;display:block;margin-top:12px;color:#a9eac3}}
.scroll{{overflow:auto}} table{{width:100%;border-collapse:collapse}}th,td{{text-align:left;padding:12px 8px;border-bottom:1px solid #34464e;overflow-wrap:anywhere}}
select,button{{margin:8px;padding:8px;font:inherit;border-radius:5px}} :focus-visible{{outline:3px solid #8bf2b8;outline-offset:3px}}
section+section{{margin-top:16px}} .grid section+section{{margin-top:0}}
@media(max-width:720px){{.grid{{grid-template-columns:1fr}}}}
</style><main>
<nav aria-label="Control Center"><a href="{esc(route)}">Yönetim</a>
<a href="{esc(route)}/monitor">Ajan izle</a><a href="{esc(route)}/agents">Live Agent Manager</a>
<a href="{esc(route)}/kaggle">Kaggle verisini yenile</a></nav>
<header><h1>Kaggle Compute Center</h1><p>{connection} · 60 sn yenileme</p></header>
<p>Kota son ölçüm (UTC) {esc(data["measured"])}</p><div class="grid">{"".join(cards)}</div>
<div class="grid"><section><h2>Aktif görevler</h2>
{job_table(active, "Doğrulanmış aktif görev görünmüyor.")}
<p>Durumu bilinmeyen görev {unknown}</p></section>
<section><h2>Görev hazırlığı</h2><label for="accelerator">Kaynak</label>
<select id="accelerator"><option>GPU</option><option>TPU</option></select>
<button type="button" disabled>Gönder</button>
<p>Bulut yürütme ve otomatik görev gönderimi kapalı.</p></section></div>
<section><h2>Görev sonucu · TPU pilotu</h2><p>Durum {esc(data["pilot_state"])}</p><p>{result}</p></section>
<section><h2>Hesaplama geçmişi · Kaggle son çalıştırmalar</h2>
{job_table(jobs, "Kaggle görev kaydı görünmüyor.", outcomes=True)}
<p>Bridge son pilotun doğrulanabilir çıktısını sunar. Durum sorgusu en fazla sekiz ek görevi kapsar.</p></section>
{f'<section><h2>Okuma hataları</h2><ul>{failures}</ul></section>' if failures else ''}
</main></html>'''
