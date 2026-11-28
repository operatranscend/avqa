"""Pure parsers + verdict logic. No subprocess here so it stays testable."""
from __future__ import annotations
import re, json
from dataclasses import dataclass, field, asdict

SIL_START = re.compile(r"silence_start:\s*(-?\d+(?:\.\d+)?)")
SIL_END = re.compile(r"silence_end:\s*(-?\d+(?:\.\d+)?)\s*\|\s*silence_duration:\s*(\d+(?:\.\d+)?)")
BLACK = re.compile(r"black_start:(\d+(?:\.\d+)?)\s+black_end:(\d+(?:\.\d+)?)\s+black_duration:(\d+(?:\.\d+)?)")


def parse_silences(stderr: str):
    """Return [{start, end, duration}] from ffmpeg silencedetect output."""
    out, pending = [], None
    for line in stderr.splitlines():
        m = SIL_START.search(line)
        if m:
            pending = float(m.group(1))
            continue
        m = SIL_END.search(line)
        if m:
            end, dur = float(m.group(1)), float(m.group(2))
            start = pending if pending is not None else max(0.0, end - dur)
            out.append({"start": round(start, 3), "end": round(end, 3), "duration": round(dur, 3)})
            pending = None
    return out


def parse_black(stderr: str):
    return [{"start": round(float(a), 3), "end": round(float(b), 3), "duration": round(float(c), 3)}
            for a, b, c in BLACK.findall(stderr)]


def parse_loudnorm(stderr: str):
    """ffmpeg -af loudnorm=print_format=json prints a JSON object on stderr."""
    start = stderr.rfind("{")
    if start < 0:
        return None
    end = stderr.find("}", start)
    try:
        d = json.loads(stderr[start:end + 1])
    except Exception:
        return None
    def f(k):
        try:
            return float(d.get(k))
        except (TypeError, ValueError):
            return None
    return {"input_i": f("input_i"), "input_tp": f("input_tp"), "input_lra": f("input_lra"),
            "input_thresh": f("input_thresh")}


@dataclass
class Thresholds:
    lufs: float = -16.0
    lufs_tol: float = 1.5
    true_peak_max: float = -1.0
    gap_min: float = 1.2       # below this, a silence is just a breath
    gap_max: float = 4.5       # above this, a silence is a defect
    gap_tol: float = 0.8       # +/- around the dominant pause length when auto-detecting
    gap_noise_db: float = -45.0
    black_max: float = 8.0     # a black stretch longer than this is suspicious for a talking/visual cut
    max_unintended: int = 0
    tail_max: float = 15.0   # end card / outro silence budget


def expected_range(silences, th: "Thresholds"):
    """Infer the pipeline's deliberate pause length from the file itself.

    Scenes separated by a fixed concat gap produce a tight cluster of silence
    durations. Anything outside that cluster is a dropout, not a design choice.
    """
    buckets = {}
    for s in silences:
        if s["duration"] < th.gap_min:
            continue
        k = round(s["duration"] * 2) / 2          # 0.5s buckets
        buckets[k] = buckets.get(k, 0) + 1
    if not buckets:
        return (0.0, th.gap_min)
    center, count = max(buckets.items(), key=lambda kv: (kv[1], -abs(kv[0] - 3.0)))
    if count < 2:
        return (0.0, th.gap_min)
    return (max(0.0, center - th.gap_tol), center + th.gap_tol)


def verdict(silences, loud, black, th: Thresholds, duration: float | None = None,
            has_audio: bool = True, auto_range: bool = True, skip_loudness: bool = False):
    checks = []

    def add(name, ok, detail):
        checks.append({"check": name, "ok": bool(ok), "detail": detail})

    add("audio_stream", has_audio, "no audio stream found" if not has_audio else "present")

    # leading silence is the title card; trailing silence is the end card
    intro, tail, body = [], [], []
    for s in silences:
        if s["start"] <= 0.6:
            intro.append(s)
        elif duration and s["end"] >= duration - 0.6:
            tail.append(s)
        else:
            body.append(s)

    if has_audio:
        if auto_range:
            lo, hi = expected_range(body, th)
        else:
            lo, hi = th.gap_min, th.gap_max
        unintended = [s for s in body if not (lo <= s["duration"] <= hi)]
        worst = max((s["duration"] for s in unintended), default=0.0)
        add("silence_gaps", len(unintended) <= th.max_unintended,
            {"unintended": len(unintended), "worst_s": worst,
             "expected_pattern_s": [round(lo, 2), round(hi, 2)],
             "intro_s": round(sum(s["duration"] for s in intro), 2),
            "tail_s": round(sum(s["duration"] for s in tail), 2),
             "gaps": body[:20]})
        tail_s = round(sum(s["duration"] for s in tail), 2)
        intro_s = round(sum(s["duration"] for s in intro), 2)
        if tail_s > th.tail_max:
            add("tail_silence", False, {"tail_s": tail_s, "max": th.tail_max})
        if intro_s > th.tail_max:
            add("intro_silence", False, {"intro_s": intro_s, "max": th.tail_max})
    else:
        unintended, worst = [], 0.0

    if skip_loudness or not has_audio:
        add("loudness", True, "skipped (--no-loudness)" if skip_loudness else "skipped (no audio stream)")
    elif loud and loud.get("input_i") is not None:
        delta = loud["input_i"] - th.lufs
        add("loudness", abs(delta) <= th.lufs_tol,
            {"integrated_lufs": loud["input_i"], "target": th.lufs, "delta": round(delta, 2)})
        tp = loud.get("input_tp")
        if tp is not None:
            add("true_peak", tp <= th.true_peak_max,
                {"true_peak_dbtp": tp, "max": th.true_peak_max})
    else:
        add("loudness", False, "could not measure loudness (no audio?)")

    long_black = [b for b in black if b["duration"] > th.black_max]
    add("black_frames", not long_black,
        {"long_stretches": len(long_black), "max_allowed_s": th.black_max,
         "found": black[:10]})

    ok = all(c["ok"] for c in checks)
    return {"ok": ok, "duration_s": duration, "unintended_silences": len(unintended),
            "unintended": unintended,
            "worst_unintended_s": worst, "checks": checks}


def summary(report) -> str:
    lines = []
    state = "PASS" if report["ok"] else "FAIL"
    lines.append(f"[{state}] " + (f"{report['duration_s']:.1f}s" if report.get("duration_s") else ""))
    for c in report["checks"]:
        mark = "ok  " if c["ok"] else "FAIL"
        d = c["detail"]
        if isinstance(d, dict):
            bits = []
            for k, v in d.items():
                if k in ("gaps", "found"):
                    continue
                bits.append(f"{k}={v}")
            d = " ".join(bits)
        lines.append(f"  {mark} {c['check']}: {d}")
    return "\n".join(lines)
