#!/usr/bin/env python3
"""Measure a vertical Short against the Rick's Clips performance targets.

Usage: python3 measure_video.py video.mp4 [--json out.json]
Outputs: duration/fps/res, hard cuts (scene>0.25), frame-motion stats
(MAD mean/max, % near-still), exact duplicate frames, audio levels,
and a PASS/FAIL verdict per qc-targets.md gate.
"""
import argparse, json, re, subprocess, sys, tempfile, os
import numpy as np


def probe(path):
    r = subprocess.run(["ffprobe", "-v", "error", "-show_format", "-show_streams",
                        "-of", "json", path], capture_output=True, text=True)
    d = json.loads(r.stdout)
    v = next(s for s in d["streams"] if s["codec_type"] == "video")
    fps = eval(v["avg_frame_rate"]) if "/" in v["avg_frame_rate"] else float(v["avg_frame_rate"])
    return {"duration": float(d["format"]["duration"]), "width": int(v["width"]),
            "height": int(v["height"]), "fps": round(fps, 2)}


def scene_cuts(path, thresh=0.25):
    r = subprocess.run(["ffmpeg", "-v", "info", "-i", path, "-an",
                        "-vf", "select='gte(scene,0)',metadata=print:key=lavfi.scene_score",
                        "-f", "null", "-"], capture_output=True, text=True, errors="ignore")
    scores, t = [], None
    for line in (r.stderr + r.stdout).splitlines():
        m = re.search(r"pts_time:([\d.]+)", line)
        if m: t = float(m.group(1))
        m2 = re.search(r"scene_score=([\d.]+)", line)
        if m2 and t is not None: scores.append((t, float(m2.group(1))))
    return [(round(t, 2), round(s, 3)) for t, s in scores if s > thresh], scores


def motion_stats(path, w=135, h=240):
    sz = w * h
    with tempfile.NamedTemporaryFile(suffix=".raw", delete=False) as tf:
        tmp = tf.name
    try:
        subprocess.run(["ffmpeg", "-y", "-v", "error", "-i", path, "-an", "-vf",
                        f"fps=30,scale={w}:{h},format=gray", "-f", "rawvideo", tmp], check=True)
        data = np.fromfile(tmp, dtype=np.uint8)
    finally:
        os.unlink(tmp)
    n = len(data) // sz
    if n < 2: return {"frames": n}
    data = data[:n * sz].reshape(n, sz).astype(np.int16)
    mad = np.abs(np.diff(data, axis=0)).mean(axis=1)
    top = np.argsort(mad)[-5:][::-1]
    return {"frames": int(n), "mad_mean": round(float(mad.mean()), 2),
            "mad_max": round(float(mad.max()), 2),
            "still_pct_lt1.5": round(float((mad < 1.5).mean() * 100), 1),
            "top_motion": [(round(float(i / 30), 2), round(float(mad[i]), 1)) for i in top],
            "mad_first2s_max": round(float(mad[:60].max()), 1) if len(mad) >= 60 else None}


def dup_frames(path):
    r = subprocess.run(["ffmpeg", "-v", "error", "-i", path, "-an", "-map", "0:v",
                        "-f", "framemd5", "-"], capture_output=True, text=True)
    hashes = []
    for line in r.stdout.splitlines():
        if line.startswith("#"): continue
        p = line.strip().split(",")
        if len(p) > 5: hashes.append(p[-1].strip())
    return sum(1 for i in range(1, len(hashes)) if hashes[i] == hashes[i - 1]), len(hashes)


def audio_levels(path):
    r = subprocess.run(["ffmpeg", "-i", path, "-vn", "-af", "volumedetect", "-f", "null", "-"],
                       capture_output=True, text=True, errors="ignore")
    out = {}
    for line in (r.stderr + r.stdout).splitlines():
        for k in ("mean_volume", "max_volume"):
            if k in line: out[k] = float(line.split(":")[-1].replace("dB", "").strip())
    return out


def verdicts(meta, cuts, mot, dup, aud):
    v = []
    v.append(("duration 38-45s", 38 <= meta["duration"] <= 45, f"{meta['duration']:.1f}s"))
    v.append(("1080x1920", (meta["width"], meta["height"]) == (1080, 1920), f"{meta['width']}x{meta['height']}"))
    v.append(("hard cuts <=4", len(cuts) <= 4, f"{len(cuts)} cuts @ {[c[0] for c in cuts]}"))
    v.append(("dup frames = 0", dup == 0, f"{dup}"))
    v.append(("still% < 8%", mot.get("still_pct_lt1.5", 99) < 8, f"{mot.get('still_pct_lt1.5')}%"))
    v.append(("motion spike >=60", mot.get("mad_max", 0) >= 60, f"max {mot.get('mad_max')}"))
    v.append(("hook: first2s MAD >=25", (mot.get("mad_first2s_max") or 0) >= 25, f"{mot.get('mad_first2s_max')}"))
    v.append(("audio max <= -1.5dB", aud.get("max_volume", 0) <= -1.5, f"max {aud.get('max_volume')}dB"))
    return v


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("video")
    ap.add_argument("--json", default=None)
    a = ap.parse_args()
    meta = probe(a.video)
    cuts, _ = scene_cuts(a.video)
    mot = motion_stats(a.video)
    dup, nfr = dup_frames(a.video)
    aud = audio_levels(a.video)
    report = {"meta": meta, "cuts_gt_0.25": cuts, "motion": mot,
              "exact_dup_frames": dup, "frames_hashed": nfr, "audio_db": aud}
    print(json.dumps(report, indent=1, ensure_ascii=False))
    print("\n--- QC gates (references/qc-targets.md) ---")
    for name, ok, val in verdicts(meta, cuts, mot, dup, aud):
        print(f"{'PASS' if ok else 'FAIL'}  {name}: {val}")
    if a.json:
        json.dump(report, open(a.json, "w"), indent=1, ensure_ascii=False)


if __name__ == "__main__":
    main()
