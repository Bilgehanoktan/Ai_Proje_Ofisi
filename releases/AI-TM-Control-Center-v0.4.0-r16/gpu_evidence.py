"""Version 1 GPU evidence and a strictly validated legacy observation."""
import json
import math
import re

from kaggle_center import BridgeError, REFERENCE

MODEL_ID = "deepseek-ai/DeepSeek-R1-Distill-Qwen-14B"


def finite(value, low=0, high=10**12):
    return type(value) in (int, float) and low <= value <= high and math.isfinite(value)


def normalize(doc, expected_ref):
    if not isinstance(doc, dict) or doc.get("status") != "PASS" or doc.get("model") != MODEL_ID:
        raise ValueError
    answer, tokens, seconds, count = (doc.get(k) for k in
        ("answer", "generated_tokens", "generation_seconds", "gpu_count"))
    if (not isinstance(answer, str) or not answer.strip() or type(tokens) is not int
            or not 0 < tokens <= 10**7 or not finite(seconds, 1e-9) or type(count) is not int
            or not 1 <= count <= 8):
        raise ValueError
    version = doc.get("schema_version")
    reference = doc.get("kaggle_ref")
    if "schema_version" in doc or "kaggle_ref" in doc:
        if (type(version) is not int or version != 1 or not isinstance(reference, str)
                or not REFERENCE.fullmatch(reference) or reference != expected_ref):
            raise ValueError
    mapping = doc.get("device_map")
    if not isinstance(mapping, dict) or not mapping:
        raise ValueError
    placements = {}
    for name, device in mapping.items():
        if not isinstance(name, str) or not name.strip() or type(device) not in (int, str):
            raise ValueError
        key = str(device).removeprefix("cuda:")
        if key not in ("cpu", "disk") and (not re.fullmatch(r"[0-7]", key) or int(key) >= count):
            raise ValueError
        placements[key] = placements.get(key, 0) + 1
    if not any(k.isdecimal() for k in placements):
        raise ValueError

    def vector(key, high=10**12):
        if key not in doc:
            return None
        values = doc[key]
        if (not isinstance(values, list) or len(values) != count
                or not all(finite(x, high=high) for x in values)):
            raise ValueError
        return values

    capacity = vector("gpu_memory_gib")
    peaks = vector("peak_allocated_gib")
    intensity = vector("gpu_utilization_percent", high=100)
    if capacity and (any(x <= 0 for x in capacity)
                     or (peaks and any(peak > cap for peak, cap in zip(peaks, capacity)))):
        raise ValueError
    speed = doc.get("effective_tokens_per_second", tokens / seconds)
    load = doc.get("load_seconds")
    if (not finite(speed, 1e-9) or not math.isclose(speed, tokens / seconds, rel_tol=.02)
            or ("load_seconds" in doc and not finite(load))):
        raise ValueError
    is4 = doc.get("is_loaded_in_4bit")
    layers = doc.get("linear4bit_modules")
    if (("is_loaded_in_4bit" in doc and type(is4) is not bool)
            or ("linear4bit_modules" in doc and (type(layers) is not int or not 0 <= layers <= 10**7))
            or (is4 is True and layers == 0) or (is4 is False and layers)):
        raise ValueError
    precision = doc.get("precision")
    if precision not in ("NF4 / FP16", "FP16", "BF16", "FP32"):
        precision = None
    return dict(answer=answer[:12000], tokens=tokens, speed=speed, load=load, generation=seconds,
                gpu_count=count, precision=precision, placements=placements, peaks=peaks,
                memory=capacity, intensity=intensity, evidence="VERIFIED" if version else "UNVERIFIED_LEGACY",
                runtime4=version == 1 and is4 is True and bool(layers))


def read_report(raw, expected_ref=None):
    decoder = json.JSONDecoder()
    candidates = []
    for match in re.finditer(r"(?m)^\{", raw):
        try:
            doc, _ = decoder.raw_decode(raw[match.start():])
        except ValueError:
            continue
        if isinstance(doc, dict) and ("model" in doc or doc.get("status") == "PASS"):
            candidates.append(doc)
    if len(candidates) == 1:
        try:
            return normalize(candidates[0], expected_ref)
        except ValueError:
            pass
    raise BridgeError("GPU_REPORT_UNVERIFIED")
