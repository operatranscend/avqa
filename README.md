# avqa

[![PyPI](https://img.shields.io/pypi/v/avqa.svg)](https://pypi.org/project/avqa/)
[![Python](https://img.shields.io/pypi/pyversions/avqa.svg)](https://pypi.org/project/avqa/)
[![License: MIT](https://img.shields.io/badge/license-MIT-blue.svg)](LICENSE)

A quality gate for machine-generated video. Point it at a finished file; it tells you
whether the file is safe to publish, and exits non-zero if it isn't.

Built because of a specific failure: an AI-generated episode shipped with a 4.1-second
hole in the narration — audio the generator never produced, silence the human never heard
because there was no human listening. The file played fine. The bug was only visible as a
number.

The failure is general, not ours. Figures circulating in late 2026 (secondhand from a
YouTube breakdown of published studies — treat as directional, not audited): the best model's
end-to-end task completion landed at **6.9%** across 101 jobs, and of the jobs the agent
claimed were done, roughly **30%** were not. In the cited UCL agent study, Gemini predicted
77% success against an actual 22%, Claude 61% against 27%. The models do not know they
failed — so the checker has to be a program, not a self-report.

## What it checks

| Check | Method | Fails when |
|---|---|---|
| `audio_stream` | `ffprobe` | the file has no audio track at all |
| `silence_gaps` | `silencedetect=noise=-45dB:d=0.8` | a pause inside the body doesn't match the pipeline's own pause length |
| `tail_silence` / `intro_silence` | same | the title/end card holds silence longer than `--tail-max` |
| `loudness` | `loudnorm` (two-pass measure) | integrated LUFS is off target by more than `--lufs-tol` |
| `true_peak` | `loudnorm` | true peak is above `--true-peak-max` |
| `black_frames` | `blackdetect=d=1.0` | a black stretch runs longer than `--black-max` |

The interesting one is `silence_gaps`. A fixed concat gap between scenes leaves a tight
cluster of silence durations — 3.1s, 3.2s, 3.1s. A dropout does not. So avqa infers the
intended pause from the file itself (dominant 0.5s bucket, needs ≥2 samples) and flags
everything outside ±0.8s of it. Leading silence is the title card, trailing silence is the
end card; neither is a defect.

## Install

```bash
pip install avqa      # Python 3.9+, needs ffmpeg/ffprobe on PATH
```

Or run from source: `git clone https://github.com/operatranscend/avqa && pip install .`

## Usage

```bash
avqa ep02.mp4                        # human summary, exit 1 on failure
avqa ep02.mp4 --json                 # machine-readable, for CI
avqa ep02.mp4 --fixed-gaps --gap-min 3.0 --gap-max 3.4   # if you know your gap exactly
avqa ep02.mp4 --no-loudness          # skip the full-file loudness pass
```

```yaml
# CI
- run: pip install . && avqa out/episode.mp4 --lufs -16 --json > qa.json
```

## Real outputs

Ep.2 of *Opera's Saga*, 512.6s:

```
[PASS] 512.6s
  ok   audio_stream: present
  ok   silence_gaps: unintended=0 expected_pattern_s=[2.2, 3.8] intro_s=4.18 tail_s=9.09
  ok   loudness: integrated_lufs=-16.3 target=-16.0 delta=-0.3
  ok   true_peak: true_peak_dbtp=-1.48 max=-1.0
  ok   black_frames: long_stretches=0 max_allowed_s=8.0
```

A synthetic file with one 6.0s dropout injected mid-stream:

```
[FAIL] 33.1s
  FAIL silence_gaps: unintended=2 worst_s=6.0
        19.10s  6.00s
$ echo $?
1
```

Ep.1 (466.5s) passes at -16.06 LUFS, tail 3.0s.

### Retro-check on a real regression

Episode 1 shipped twice. The first master had a broken audio track — 416 seconds of
silence at the end and -21.5 LUFS overall. Run against it, avqa fails the way it should:

```
[FAIL] 466.5s
  FAIL tail_silence: tail_s=415.96 max=15.0
  FAIL loudness: integrated_lufs=-21.48 target=-16.0 delta=-5.48
```

The rebuilt master passes. Nothing in the build log distinguished the two files; the
checker does.

## Calibration notes (found the hard way)

- Trailing silence is not a bug. Ep.2 ends with a 2.6s concat gap plus a silent 6s end
  card; a naive check calls that a 9.09s defect. avqa excludes anything that touches EOF.
- Intro cards are silent too (4.18s on Ep.2). Excluded by start position, not by duration.
- Auto-detection needs ≥2 samples of a pause length before it trusts that length. With one
  scene boundary in a short clip every gap gets flagged — that's the conservative side of
  the trade, not a false negative.
- `loudnorm` on a 8-minute file costs ~25s wall clock. That's cheap enough to gate on.

## Requirements

`ffmpeg` and `ffprobe` on PATH. No Python dependencies.

MIT.

## MCP wrapper

`examples/mcp_server.py` exposes the gate as a single MCP tool, `check_video`. It is dependency-free (JSON-RPC over stdio), so an agent host can call it before a publish step and get `ok=false` instead of a video with a hole in the narration.
