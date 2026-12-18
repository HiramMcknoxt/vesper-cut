#!/usr/bin/env python3
#  ___
# (o o)   VESPER · the evening watch
# (   )   Vesper Cut watcher, for Corey Spangler — Cabot, Arkansas
#  ^^^
"""Vesper Cut — the chopping half.

LEGACY / SUPERSEDED (Dec 17, 2026): the polling-watcher design was
replaced the same day by the two press-GO versions (see README.md).
Do not run this as a watcher. Its ffmpeg helpers (ffmpeg_join,
ffprobe_duration) are still imported by run_job.py — that reuse is why
the file stays.

Polls the `vesper-cut` R2 bucket for jobs Corey sent from the web page.
Each job is a pile: DJI video chapters, songs, maybe a witness recording.
Sorting is Vesper's job (Corey, Dec 17, 2026: dump-everything, no forms):

  * Video files whose names carry a DJI timestamp (dji_fly_YYYYMMDD_HHMMSS_*
    or DJI_YYYYMMDDHHMMSS_*) are chapters of flights. Chapters that chain
    back-to-back (next starts within -5..+15 s of the previous end) are ONE
    flight — join them first, in order. (Lesson paid for on Dec 17, 2026:
    consecutive DJI files seconds apart are one chaptered flight.)
  * Any other video is the witness recording. It holds the song sequence:
    songs are placed in it by waveform cross-correlation (the method that
    worked in flights/2026-12-17/analyze_sync.py — waveform, not envelope).
  * Songs are a playlist laid back-to-back from t=0 across the whole joined
    flight. Never assume one song per flight. If there is no witness, fall
    back to filename order and say so in the job message.
  * Several separate flights in one pile: v1 renders the longest flight and
    says so plainly in the job message. (Multi-flight piles get their own
    pass later; honesty over silence.)

Credentials: r2-creds.json beside this file (0600):
  {"account_id": "...", "access_key_id": "...", "secret_access_key": "...",
   "bucket": "vesper-cut"}

Run:  ~/workspace/venvs/vespercut/bin/python watch.py [--once] [--poll 30]
Restart: run run-watcher.sh — it refuses to start a second copy.

AGPLv3 — see LICENSE in this folder.
"""
import argparse
import fcntl
import json
import os
import re
import subprocess
import sys
import time
from datetime import datetime, timezone

HERE = os.path.dirname(os.path.abspath(__file__))
WORK = os.path.join(HERE, "work")
CREDS = os.path.join(HERE, "r2-creds.json")

AUDIO_EXTS = {".mp3", ".m4a", ".wav", ".aac", ".flac", ".ogg"}
VIDEO_EXTS = {".mp4", ".mov", ".m4v"}
DJI_RES = [
    re.compile(r"dji_fly_(\d{4})(\d{2})(\d{2})_(\d{2})(\d{2})(\d{2})", re.I),
    re.compile(r"DJI_(\d{4})(\d{2})(\d{2})(\d{2})(\d{2})(\d{2})"),
]


def log(msg):
    print(f"[{datetime.now().strftime('%H:%M:%S')}] {msg}", flush=True)


def run(cmd, **kw):
    return subprocess.run(cmd, capture_output=True, text=True, **kw)


def ffprobe_duration(path):
    r = run(["ffprobe", "-v", "error", "-show_entries", "format=duration",
             "-of", "csv=p=0", path])
    try:
        return float(r.stdout.strip())
    except Exception:
        return 0.0


def dji_timestamp(name):
    for rx in DJI_RES:
        m = rx.search(name)
        if m:
            y, mo, d, h, mi, s = (int(x) for x in m.groups())
            return datetime(y, mo, d, h, mi, s, tzinfo=timezone.utc).timestamp()
    return None


# ---------------------------------------------------------------- pile sorting

def classify(indir):
    """Split a downloaded pile into (chapters, witness, songs).

    chapters: [{path, name, start}] sorted by DJI timestamp.
    witness:  path of the longest non-DJI video, or None.
    songs:    [path] in filename order (re-ordered later if a witness talks).
    """
    chapters, others, songs = [], [], []
    for name in sorted(os.listdir(indir)):
        path = os.path.join(indir, name)
        if not os.path.isfile(path):
            continue
        ext = os.path.splitext(name)[1].lower()
        if ext in AUDIO_EXTS:
            songs.append(path)
        elif ext in VIDEO_EXTS:
            ts = dji_timestamp(name)
            if ts is not None:
                chapters.append({"path": path, "name": name, "start": ts})
            else:
                others.append(path)
    chapters.sort(key=lambda c: c["start"])
    witness = None
    if others:
        witness = max(others, key=lambda p: ffprobe_duration(p))
    return chapters, witness, songs


def chain_flights(chapters):
    """Group sorted chapters into flights: next chapter starting within
    -5..+15 s of the running end chains onto the same flight."""
    flights = []
    for ch in chapters:
        ch = dict(ch, dur=ffprobe_duration(ch["path"]))
        if flights:
            cur = flights[-1]
            gap = ch["start"] - (cur[-1]["start"] + cur[-1]["dur"])
            if -5 <= gap <= 15:
                cur.append(ch)
                continue
        flights.append([ch])
    return flights


# ------------------------------------------------------- witness song ordering

def load_mono16k(path):
    """Decode audio to 16 kHz mono float32 via ffmpeg. None if it fails."""
    import numpy as np
    r = subprocess.run(
        ["ffmpeg", "-v", "error", "-i", path, "-ac", "1", "-ar", "16000",
         "-f", "f32le", "-"],
        capture_output=True)
    if r.returncode != 0 or not r.stdout:
        return None
    return np.frombuffer(r.stdout, dtype=np.float32).copy()


def place_in_witness(witness_audio, song_path):
    """Waveform cross-correlation: return (start_seconds, peak/median) of the
    song inside the witness, or None. Same approach as the Dec 17 analysis."""
    import numpy as np
    song = load_mono16k(song_path)
    if song is None or len(song) < 16000 or len(song) >= len(witness_audio):
        return None
    sr = 16000
    # Correlate on a decimated copy for speed (2000 Hz keeps real music
    # distinctive; mean removal keeps periodic content honest).
    dec = 8
    w = witness_audio[::dec].astype(np.float64)
    s = song[::dec].astype(np.float64)
    w -= w.mean()
    s -= s.mean()
    if len(s) < 100 or len(w) <= len(s):
        return None
    n = 1 << int(np.ceil(np.log2(len(w) + len(s))))
    W = np.fft.rfft(w, n)
    S = np.fft.rfft(s[::-1], n)
    corr = np.fft.irfft(W * S, n)[len(s) - 1: len(s) - 1 + len(w) - len(s) + 1]
    if len(corr) == 0:
        return None
    peak_i = int(np.argmax(corr))
    med = float(np.median(np.abs(corr))) or 1.0
    strength = float(corr[peak_i]) / med
    return (peak_i * dec / sr, strength)


def order_songs(songs, witness):
    """Return (ordered_songs, note). Witness order rules when it talks."""
    if not witness or len(songs) < 2:
        return songs, "song order: filename order"
    wa = load_mono16k(witness)
    if wa is None:
        return songs, "song order: filename order (witness would not decode)"
    placed, unplaced = [], []
    for s in songs:
        got = place_in_witness(wa, s)
        if got and got[1] >= 6.0:
            placed.append((got[0], s, got[1]))
        else:
            unplaced.append(s)
    if not placed:
        return songs, "song order: filename order (no song placed in witness)"
    placed.sort(key=lambda x: x[0])
    ordered = [s for _, s, _ in placed] + sorted(unplaced)
    bits = ", ".join(
        f"{os.path.basename(s)} at {t:.0f}s (strength {st:.0f})"
        for t, s, st in placed)
    note = f"song order from the witness: {bits}"
    if unplaced:
        note += f"; not heard in witness, appended: {', '.join(os.path.basename(u) for u in unplaced)}"
    return ordered, note


# ------------------------------------------------------------------- the chop

def ffmpeg_join(chapter_paths, out):
    lst = out + ".concat.txt"
    with open(lst, "w") as fh:
        for p in chapter_paths:
            fh.write(f"file '{p}'\n")
    r = run(["ffmpeg", "-y", "-v", "error", "-f", "concat", "-safe", "0",
             "-i", lst, "-c", "copy", out])
    if r.returncode != 0 or not os.path.exists(out):
        # Fallback: full re-encode (slower, survives odd chapter seams).
        r = run(["ffmpeg", "-y", "-v", "error", "-f", "concat", "-safe", "0",
                 "-i", lst, "-c:v", "libx264", "-crf", "18", "-preset",
                 "veryfast", "-an", out])
    os.unlink(lst)
    if r.returncode != 0 or not os.path.exists(out):
        raise RuntimeError(f"chapter join failed: {r.stderr[-400:]}")
    return out


def process_pile(indir, outpath):
    """Sort a pile in indir and render the cut to outpath.
    Returns (info, message) — info has durations/counts for the job record."""
    chapters, witness, songs = classify(indir)
    if not chapters:
        raise RuntimeError("no DJI flight video found in the pile")
    flights = chain_flights(chapters)
    flights.sort(key=lambda f: -sum(c["dur"] for c in f))
    flight = flights[0]
    notes = []
    if len(flights) > 1:
        notes.append(
            f"this pile holds {len(flights)} separate flights; v1 cut the "
            f"longest ({sum(c['dur'] for c in flight):.0f}s) — the rest are "
            "still in the bucket for a later pass")
    joined = outpath + ".joined.mp4"
    ffmpeg_join([c["path"] for c in flight], joined)
    flight_dur = ffprobe_duration(joined)

    if songs:
        ordered, onote = order_songs(songs, witness)
        notes.append(onote)
        plist = outpath + ".playlist.txt"
        with open(plist, "w") as fh:
            for s in ordered:
                fh.write(f"file '{s}'\n")
        r = run(["ffmpeg", "-y", "-v", "error",
                 "-i", joined,
                 "-f", "concat", "-safe", "0", "-i", plist,
                 "-map", "0:v:0", "-map", "1:a:0",
                 "-c:v", "copy", "-c:a", "aac", "-b:a", "192k", outpath])
        os.unlink(plist)
        if r.returncode != 0 or not os.path.exists(outpath):
            raise RuntimeError(f"music lay-in failed: {r.stderr[-400:]}")
        music_dur = sum(ffprobe_duration(s) for s in ordered)
        if music_dur < flight_dur - 1:
            notes.append(
                f"music runs {music_dur:.0f}s of the {flight_dur:.0f}s "
                "flight; the tail flies quiet")
    else:
        os.replace(joined, outpath)
        notes.append("no songs in the pile — cut is silent")
        music_dur = 0.0
    if os.path.exists(joined):
        os.unlink(joined)
    info = {
        "chapters": len(flight),
        "flights_in_pile": len(flights),
        "songs": len(songs),
        "flight_seconds": round(flight_dur, 1),
        "music_seconds": round(music_dur, 1),
        "output_bytes": os.path.getsize(outpath),
    }
    return info, " · ".join(notes)


# ------------------------------------------------------------------ R2 driver

def s3_client(creds):
    import boto3
    from botocore.config import Config
    return boto3.client(
        "s3",
        endpoint_url=f"https://{creds['account_id']}.r2.cloudflarestorage.com",
        aws_access_key_id=creds["access_key_id"],
        aws_secret_access_key=creds["secret_access_key"],
        region_name="auto",
        config=Config(retries={"max_attempts": 10, "mode": "standard"},
                      connect_timeout=30, read_timeout=300),
    )


def get_job(s3, bucket, job_id):
    try:
        o = s3.get_object(Bucket=bucket, Key=f"jobs/{job_id}/job.json")
        return json.loads(o["Body"].read())
    except Exception:
        return None


def put_job(s3, bucket, job):
    job["updated"] = datetime.now(timezone.utc).isoformat()
    s3.put_object(Bucket=bucket, Key=f"jobs/{job['id']}/job.json",
                  Body=json.dumps(job, indent=2).encode(),
                  ContentType="application/json")


def list_job_ids(s3, bucket):
    ids, token = [], None
    while True:
        kw = {"Bucket": bucket, "Prefix": "jobs/", "Delimiter": "/"}
        if token:
            kw["ContinuationToken"] = token
        r = s3.list_objects_v2(**kw)
        for p in r.get("CommonPrefixes", []):
            parts = p["Prefix"].split("/")
            if len(parts) >= 2 and parts[1]:
                ids.append(parts[1])
        if not r.get("IsTruncated"):
            return sorted(set(ids))
        token = r["NextContinuationToken"]


def process_job(s3, bucket, job):
    job_id = job["id"]
    job["status"] = "Chopping"
    job["message"] = "Vesper is chopping."
    put_job(s3, bucket, job)
    log(f"{job_id}: claimed ({len(job['files'])} files)")
    jdir = os.path.join(WORK, job_id)
    indir = os.path.join(jdir, "in")
    os.makedirs(indir, exist_ok=True)
    try:
        from boto3.s3.transfer import TransferConfig
        cfg = TransferConfig(multipart_threshold=32 * 1024 * 1024,
                             multipart_chunksize=32 * 1024 * 1024,
                             max_concurrency=4)
        for f in job["files"]:
            dest = os.path.join(indir, f["name"])
            if os.path.exists(dest) and os.path.getsize(dest) == f["size"]:
                continue
            s3.download_file(bucket, f"jobs/{job_id}/in/{f['name']}", dest,
                             Config=cfg)
            log(f"{job_id}: got {f['name']}")
        stamp = job["created"][:10]
        outname = f"vesper-cut-{stamp}-{job_id[-6:]}.mp4"
        outpath = os.path.join(jdir, outname)
        info, message = process_pile(indir, outpath)
        outkey = f"jobs/{job_id}/out/{outname}"
        s3.upload_file(outpath, bucket, outkey, Config=cfg,
                       ExtraArgs={"ContentType": "video/mp4"})
        job["output"] = {"key": outkey, "name": outname,
                          "size": os.path.getsize(outpath)}
        job["info"] = info
        job["status"] = "Ready"
        job["message"] = message
        put_job(s3, bucket, job)
        log(f"{job_id}: READY — {message}")
    except Exception as e:
        job["status"] = "Error"
        job["message"] = f"chop failed: {e}"
        put_job(s3, bucket, job)
        log(f"{job_id}: ERROR {e}")
    finally:
        # Inputs stay in the bucket; the local copies are scratch.
        import shutil
        shutil.rmtree(indir, ignore_errors=True)


def reset_stuck(s3, bucket, ids):
    for job_id in ids:
        job = get_job(s3, bucket, job_id)
        if job and job.get("status") == "Chopping":
            upd = job.get("updated", "")
            try:
                age = time.time() - datetime.fromisoformat(upd).timestamp()
            except Exception:
                age = 99999
            if age > 3 * 3600:
                job["status"] = "Received"
                job["message"] = "Vesper restarted mid-chop; queued again."
                put_job(s3, bucket, job)
                log(f"{job_id}: stuck chop reset to Received")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--once", action="store_true")
    ap.add_argument("--poll", type=int, default=30)
    args = ap.parse_args()

    lockpath = os.path.join(HERE, "watcher.lock")
    lock = open(lockpath, "w")
    try:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError:
        sys.exit("watcher already running (lock held)")

    if not os.path.exists(CREDS):
        sys.exit(f"no credentials yet: {CREDS} missing — create the R2 "
                 "bucket + access key first (see README.md)")
    creds = json.load(open(CREDS))
    bucket = creds.get("bucket", "vesper-cut")
    s3 = s3_client(creds)
    os.makedirs(WORK, exist_ok=True)
    log(f"watcher up — bucket {bucket}, poll {args.poll}s")
    reset_stuck(s3, bucket, list_job_ids(s3, bucket))
    while True:
        try:
            for job_id in list_job_ids(s3, bucket):
                job = get_job(s3, bucket, job_id)
                if job and job.get("status") == "Received":
                    process_job(s3, bucket, job)
        except Exception as e:
            log(f"poll error: {e}")
        if args.once:
            break
        time.sleep(args.poll)


if __name__ == "__main__":
    main()
