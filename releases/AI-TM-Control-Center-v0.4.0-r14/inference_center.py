"""Local, read-only DeepSeek pilot evidence and task preparation."""
import html
import json
import math
import re

from kaggle_center import BridgeError, DONE, read, status_row

MODEL = "DeepSeek-R1-Distill-Qwen-14B"
GPUS = ("Kaggle GPU (pilot profili)",)
MAX_PROMPT = 2000


def preview(fields):
    if set(fields) != {"model", "gpu", "prompt", "max_tokens", "temperature", "review"}:
        raise ValueError("Geçersiz önizleme alanı.")
    prompt = fields["prompt"]
    if fields["model"] != MODEL or fields["gpu"] not in GPUS:
        raise ValueError("Model veya GPU profili tanınmıyor.")
    if not prompt.strip() or len(prompt.encode("utf-8")) > MAX_PROMPT:
        raise ValueError("Prompt boş veya 2000 UTF-8 bayt sınırını aşıyor.")
    tokens = int(fields["max_tokens"])
    temperature = float(fields["temperature"])
    if not 1 <= tokens <= 512 or not 0 <= temperature <= 2:
        raise ValueError("Token veya temperature sınır dışında.")
    if fields["review"] not in ("", "YES"):
        raise ValueError("Onay değeri geçersiz.")
    return dict(fields, max_tokens=tokens, temperature=temperature)


def number(value):
    return value if type(value) in (float, int) and 0 <= value <= 10**12 and math.isfinite(value) else None


def read_report(raw):
    decoder = json.JSONDecoder()
    for match in re.finditer(r"(?m)^\{", raw):
        try:
            report, _ = decoder.raw_decode(raw[match.start():])
        except ValueError:
            continue
        if report.get("status") != "PASS" or str(report.get("model", "")).split("/")[-1] != MODEL:
            continue
        answer = report.get("answer")
        memories = report.get("gpu_memory_gib")
        peaks = report.get("peak_allocated_gib")
        precision = report.get("precision")
        precision = precision if precision in ("NF4 / FP16", "FP16", "BF16", "FP32") else None
        placements = {}
        if isinstance(report.get("device_map"), dict):
            for device in report["device_map"].values():
                if type(device) in (int, str) and re.fullmatch(r"(?:cuda:)?[0-7]|cpu|disk", str(device)):
                    key = str(device).removeprefix("cuda:")
                    placements[key] = placements.get(key, 0) + 1
        layers = report.get("linear4bit_modules")
        runtime4 = (report.get("is_loaded_in_4bit") is True and type(layers) is int and layers > 0)
        return {
            "answer": answer[:12000] if isinstance(answer, str) else None,
            "tokens": number(report.get("generated_tokens")),
            "speed": number(report.get("effective_tokens_per_second")),
            "load": number(report.get("load_seconds")),
            "generation": number(report.get("generation_seconds")),
            "gpu_count": number(report.get("gpu_count")),
            "precision": precision, "runtime4": runtime4, "placements": placements,
            "peaks": [number(x) for x in peaks[:8]] if isinstance(peaks, list) else None,
            "memory": [number(x) for x in memories[:8]] if isinstance(memories, list) else None,
        }
    raise BridgeError("GPU_REPORT_UNVERIFIED")


def collect(reader=read):
    state = None
    try:
        before = status_row(reader("status", bridge="gpu"))
        _, state = before
        report = read_report(reader("output", bridge="gpu")) if state in DONE else None
        if report and status_row(reader("status", bridge="gpu")) != before:
            raise BridgeError("GPU_PILOT_CHANGED_DURING_READ")
        return {"state": state, "report": report, "error": None}
    except BridgeError as exc:
        return {"state": state, "report": None, "error": str(exc)}


def render(data, route, csrf, plan=None, error=None):
    esc = lambda x: html.escape(str(x if x is not None else "—"), quote=True)
    report = data.get("report") or {}
    status = data.get("state")
    speed = report.get("speed")
    answer = report.get("answer")
    result = f'<details><summary>Pilot yanıtı</summary><pre>{esc(answer)}</pre></details>' if answer else ""
    budget = ""
    if plan:
        estimate = f'{plan["max_tokens"] / speed:.1f} sn' if speed else "Ölçüm yok"
        budget = f'<p>Üretim üst sınırı {plan["max_tokens"]} token. Pilot hızına göre yaklaşık {estimate}. Yükleme ve kuyruk hariç.</p>'
        budget += '<p>' + ('Önizleme onaylandı.' if plan["review"] == "YES" else 'Önizleme hazır.') + ' Bulut gönderimi kapalı.</p>'
    metrics = "".join(f'<li>{label} <strong>{esc(report.get(key))}</strong></li>' for label, key in (
        ("Token/sn", "speed"), ("Üretilen token", "tokens"), ("Yükleme (sn)", "load"),
        ("Çıkarım (sn)", "generation"), ("Raporlanan GPU", "gpu_count"),
        ("GPU kapasitesi (GiB)", "memory"), ("GPU başına tepe tahsis (GiB)", "peaks"),
        ("Raporlanan hassasiyet", "precision")))
    placement = ", ".join(f"{device} = {count}" for device, count in sorted(report.get("placements", {}).items()))
    precision = "Çalışma anında 4-bit doğrulandı." if report.get("runtime4") else "Çalışma anında 4-bit katman kanıtı yok."
    defaults = plan or {"prompt": "", "max_tokens": 128, "temperature": 0.7, "review": ""}
    checked = "selected" if defaults["review"] == "YES" else ""
    return f'''<!doctype html><html lang="tr"><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1"><title>DeepSeek Inference Center</title>
<style>
*{{box-sizing:border-box}}body{{margin:0;background:#171816;color:#f1eee5;font:16px system-ui}}
main{{max-width:1440px;margin:auto;padding:clamp(16px,4vw,56px)}}nav{{display:flex;gap:18px;flex-wrap:wrap}}
a{{color:#f9d59f}}h1{{font-size:clamp(2rem,5vw,3.8rem);letter-spacing:-.04em}}
.grid{{display:grid;grid-template-columns:1.2fr 1fr;gap:18px}}section{{padding:22px;
border:1px solid #595147;border-radius:12px;background:#27251f;min-width:0}}
label{{display:block;margin-top:12px}}textarea,select,input,button{{font:inherit;margin-top:5px}}
textarea,select,input:not([type=checkbox]){{width:100%;padding:8px}}
pre{{white-space:pre-wrap;overflow-wrap:anywhere}}
:focus-visible{{outline:3px solid #f9d59f;outline-offset:3px}}
@media(max-width:760px){{.grid{{grid-template-columns:1fr}}}}
</style><main>
<nav><a href="{esc(route)}">Yönetim</a><a href="{esc(route)}/agents">Live Agent Manager</a>
<a href="{esc(route)}/kaggle">Kaggle Compute Center</a><a href="{esc(route)}/inference">Yenile</a></nav>
<h1>DeepSeek Inference Center</h1><p>Bulut yürütme ve otomatik görev gönderimi kapalı.</p>
<div class="grid"><section><h2>Görev hazırlığı</h2>
{f'<p role="alert">{esc(error)}</p>' if error else ""}{budget}
<form method="post" action="{esc(route)}/inference/preview">
<input type="hidden" name="csrf" value="{esc(csrf)}">
<label>Model <select name="model"><option>{MODEL}</option></select></label>
<label>GPU <select name="gpu"><option>{GPUS[0]}</option></select></label>
<label>Prompt <textarea name="prompt" rows="6" maxlength="2000" required>{esc(defaults["prompt"])}</textarea></label>
<label>Maksimum token <input name="max_tokens" type="number" min="1" max="512" value="{esc(defaults["max_tokens"])}" required></label>
<label>Temperature <input name="temperature" type="number" min="0" max="2" step=".01" value="{esc(defaults["temperature"])}" required></label>
<label>Önizleme onayı <select name="review"><option value="">Onay bekliyor</option><option value="YES" {checked}>Önizlemeyi onaylıyorum</option></select></label>
<button type="submit">Önizle</button> <button type="button" disabled>Buluta gönder</button>
</form></section><section><h2>Görev geçmişi · Bridge son pilot</h2>
<p>Durum {esc(status)}</p>{f'<p>{esc(data["error"])}</p>' if data.get("error") else ""}
<ul>{metrics}</ul><p>Raporlanan cihaz yerleşimleri {esc(placement or None)}.</p><p>{precision}</p>{result}
</section></div></main></html>'''
