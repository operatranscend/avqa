"""avqa CLI — run ffmpeg-based checks and gate on them."""
from __future__ import annotations
import argparse, json, shutil, subprocess, sys
from .checks import (Thresholds, parse_silences, parse_black, parse_loudnorm, verdict, summary)


def need(binary):
    if not shutil.which(binary):
        sys.exit(f"avqa: {binary} not found on PATH")


def run(cmd):
    return subprocess.run(cmd, capture_output=True, text=True).stderr or ""


def probe(path):
    out = subprocess.run(["ffprobe", "-v", "error", "-show_entries",
                          "stream=codec_type:format=duration", "-of", "json", path],
                         capture_output=True, text=True).stdout
    try:
        d = json.loads(out)
    except Exception:
        return None, False
    kinds = {s.get("codec_type") for s in d.get("streams", [])}
    try:
        dur = float(d.get("format", {}).get("duration"))
    except (TypeError, ValueError):
        dur = None
    return dur, ("audio" in kinds)


def main(argv=None):
    ap = argparse.ArgumentParser(prog="avqa", description="Audio/video quality gate for automated pipelines.")
    ap.add_argument("file")
    ap.add_argument("--lufs", type=float, default=-16.0, help="target integrated loudness (default -16, YouTube-ish)")
    ap.add_argument("--lufs-tol", type=float, default=1.5)
    ap.add_argument("--true-peak-max", type=float, default=-1.0)
    ap.add_argument("--gap-min", type=float, default=1.2,
                    help="silences shorter than this are treated as natural breaths (s)")
    ap.add_argument("--gap-max", type=float, default=4.5,
                    help="silences longer than this are always a defect (s)")
    ap.add_argument("--fixed-gaps", action="store_true",
                    help="treat every silence inside [gap-min, gap-max] as intended instead of auto-detecting the pipeline's pause length")
    ap.add_argument("--gap-tol", type=float, default=0.8, help="+/- around the auto-detected pause length (s)")
    ap.add_argument("--gap-noise-db", type=float, default=-45.0)
    ap.add_argument("--black-max", type=float, default=8.0)
    ap.add_argument("--tail-max", type=float, default=15.0, help="max trailing (outro) silence in seconds")
    ap.add_argument("--json", action="store_true", help="machine-readable output (for CI)")
    ap.add_argument("--no-loudness", action="store_true", help="skip the full-file loudness pass (faster)")
    a = ap.parse_args(argv)
    need("ffmpeg"); need("ffprobe")

    th = Thresholds(lufs=a.lufs, lufs_tol=a.lufs_tol, true_peak_max=a.true_peak_max,
                    gap_min=a.gap_min, gap_max=a.gap_max, gap_noise_db=a.gap_noise_db,
                    black_max=a.black_max, tail_max=a.tail_max, gap_tol=a.gap_tol)
    duration, has_audio = probe(a.file)

    sil = parse_silences(run(["ffmpeg", "-hide_banner", "-nostats", "-i", a.file, "-af",
                              f"silencedetect=noise={th.gap_noise_db}dB:d=0.8", "-f", "null", "-"])) if has_audio else []
    blk = parse_black(run(["ffmpeg", "-hide_banner", "-nostats", "-i", a.file, "-vf",
                           "blackdetect=d=1.0:pix_th=0.10", "-an", "-f", "null", "-"]))
    loud = None
    if has_audio and not a.no_loudness:
        loud = parse_loudnorm(run(["ffmpeg", "-hide_banner", "-nostats", "-i", a.file, "-af",
                                   "loudnorm=print_format=json", "-f", "null", "-"]))

    rep = verdict(sil, loud, blk, th, duration, has_audio,
                  auto_range=not a.fixed_gaps, skip_loudness=a.no_loudness)
    rep["file"] = a.file
    if a.json:
        print(json.dumps(rep, indent=2, ensure_ascii=False))
    else:
        print(summary(rep))
        if rep["unintended_silences"]:
            print("  unintended gaps:")
            for g in rep["unintended"]:
                print(f"    {g['start']:>8.2f}s  {g['duration']:.2f}s")
    return 0 if rep["ok"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
