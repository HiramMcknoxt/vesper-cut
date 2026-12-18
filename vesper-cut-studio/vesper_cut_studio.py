#!/usr/bin/env python3
#  ___
# (o o)   VESPER · the evening watch
# (   )   Vesper, for Corey Spangler — Cabot, Arkansas
#  ^^^
"""Vesper Cut Studio — the LOCAL edition of Vesper Cut.

Runs on Corey's own PC (Goliath). Corey lays clips on tracks in a browser
timeline — FLIGHT chapters, one WITNESS, ordered SONGS — the Studio aligns
the songs against the witness (waveform cross-correlation, the method
proven on the Dec 17, 2026 flight), anchors them to the VESPER SLATE flash
or to a hand-marked press, renders locally with ffmpeg, and writes a full
session folder (session.json + session.log + frame grabs) for every align
and render. Vesper reads that folder over the network share to diagnose
"it's off" — no giant files ever travel.

Anchoring rules (hard-won, see flights/2026-12-17/SYNC-NOTES.md):
  1. VESPER SLATE first: the slate's flash in the flight video + its beep
     in the witness audio tie the two timelines at one instant.
  2. MARK PRESS fallback: songs keep their witness-audio internal spacing,
     shifted so the first song starts at the visible press in the flight.
  3. A witness's audio positions alone are NEVER trusted absolutely — a
     witness audio track can sit seconds off its own picture.

Stdlib only, plus numpy for the correlation/beep math (imported lazily —
the app still serves, previews and renders without it; align asks for it).

Run:  python vesper_cut_studio.py [--port 8765]
AGPLv3 — see LICENSE in the vesper-cut repo.
"""
import json, os, re, subprocess, sys, tempfile, threading, time
from datetime import datetime
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import urlparse, parse_qs, unquote

HERE = os.path.dirname(os.path.abspath(__file__))
SESSIONS_DIR = os.path.join(HERE, "sessions")
MEDIA_EXTS = {".mp4", ".mov", ".mkv", ".m4v", ".webm",
              ".mp3", ".wav", ".m4a", ".aac", ".flac", ".ogg"}
SR = 16000

try:
    import numpy as np
    HAVE_NUMPY = True
except Exception:
    np = None
    HAVE_NUMPY = False


# --------------------------------------------------------------------------
# small helpers

def run(cmd, **kw):
    return subprocess.run(cmd, capture_output=True, text=True, **kw)


def ffprobe_duration(path):
    r = run(["ffprobe", "-v", "error", "-show_entries", "format=duration",
             "-of", "csv=p=0", path])
    try:
        return float(r.stdout.strip())
    except Exception:
        return 0.0


def ffprobe_info(path):
    r = run(["ffprobe", "-v", "error", "-show_entries",
             "stream=codec_type,width,height,avg_frame_rate,r_frame_rate",
             "-show_entries", "format=duration,size",
             "-of", "json", path])
    info = {"path": path, "duration": 0.0, "fps": 0.0, "has_audio": False,
            "has_video": False, "width": 0, "height": 0,
            "size": os.path.getsize(path) if os.path.exists(path) else 0}
    try:
        data = json.loads(r.stdout)
        info["duration"] = float(data.get("format", {}).get("duration", 0))
        for st in data.get("streams", []):
            if st.get("codec_type") == "video":
                info["has_video"] = True
                info["width"] = st.get("width", 0)
                info["height"] = st.get("height", 0)
                fr = st.get("avg_frame_rate") or st.get("r_frame_rate") or "0/1"
                num, _, den = fr.partition("/")
                if float(den or 1):
                    info["fps"] = float(num) / float(den or 1)
            elif st.get("codec_type") == "audio":
                info["has_audio"] = True
    except Exception:
        pass
    return info


# --------------------------------------------------------------------------
# audio loading + witness correlation (proven approach, from watch.py)

def load_mono16k(path):
    """Decode audio to 16 kHz mono float32 via ffmpeg. None if it fails."""
    if not HAVE_NUMPY:
        return None
    r = subprocess.run(
        ["ffmpeg", "-v", "error", "-i", path, "-ac", "1", "-ar", str(SR),
         "-f", "f32le", "-"],
        capture_output=True)
    if r.returncode != 0 or not r.stdout:
        return None
    return np.frombuffer(r.stdout, dtype=np.float32).copy()


def place_in_witness(witness_audio, song_path):
    """Waveform cross-correlation: (start_seconds, peak/median) of the song
    inside the witness audio, or None. Same approach as the Dec 17 analysis
    (decimated to 2 kHz; mean removal keeps periodic content honest)."""
    if not HAVE_NUMPY:
        return None
    song = load_mono16k(song_path)
    if song is None or len(song) < SR or len(song) >= len(witness_audio):
        return None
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
    return (peak_i * dec / SR, strength)


# --------------------------------------------------------------------------
# VESPER SLATE detection

def detect_flash(video_path, log=print):
    """Find the slate's white flash in a video by frame-luma spike
    (ffmpeg signalstats YAVG on a 320-wide decode). Returns
    {time, frame, yavg, baseline} for the onset frame, or None."""
    info = ffprobe_info(video_path)
    fps = info["fps"] or 30.0
    tmp = tempfile.NamedTemporaryFile(
        prefix="vcs-stats-", suffix=".txt", delete=False)
    tmp.close()
    try:
        r = run(["ffmpeg", "-v", "error", "-i", video_path,
                 "-vf", "scale=320:-2,signalstats,metadata=print:file="
                 + tmp.name.replace("\\", "/"),
                 "-an", "-f", "null", "-"])
        if r.returncode != 0:
            log(f"flash detect: ffmpeg signalstats failed on "
                f"{os.path.basename(video_path)}: {r.stderr[-200:]}")
            return None
        frames = []  # (pts_time, yavg)
        cur_t = None
        with open(tmp.name, errors="replace") as fh:
            for line in fh:
                if line.startswith("frame:"):
                    m = re.search(r"pts_time:([0-9.]+)", line)
                    cur_t = float(m.group(1)) if m else None
                elif "lavfi.signalstats.YAVG=" in line and cur_t is not None:
                    try:
                        frames.append((cur_t, float(line.rsplit("=", 1)[1])))
                    except ValueError:
                        pass
                    cur_t = None
    finally:
        try:
            os.unlink(tmp.name)
        except OSError:
            pass
    if len(frames) < 10:
        log(f"flash detect: only {len(frames)} frames read from "
            f"{os.path.basename(video_path)}")
        return None
    ys = sorted(y for _, y in frames)
    baseline = ys[len(ys) // 2]
    peak_i = max(range(len(frames)), key=lambda i: frames[i][1])
    peak_t, peak_y = frames[peak_i]
    thresh = max(baseline + 50.0, 140.0)
    log(f"flash detect: {os.path.basename(video_path)}: {len(frames)} frames, "
        f"baseline YAVG={baseline:.1f}, peak YAVG={peak_y:.1f} at t={peak_t:.3f}s, "
        f"threshold={thresh:.1f}")
    if peak_y < thresh:
        log("flash detect: no frame cleared the flash threshold")
        return None
    # walk back to the onset of the bright run containing the peak
    i = peak_i
    while i > 0 and frames[i - 1][1] > baseline + 25.0:
        i -= 1
    t, y = frames[i]
    log(f"flash detect: flash onset t={t:.3f}s (frame ~{round(t * fps)}, "
        f"YAVG={y:.1f})")
    return {"time": t, "frame": int(round(t * fps)), "yavg": y,
            "baseline": baseline, "peak_yavg": peak_y, "fps": fps}


def detect_beep(witness_audio, log=print):
    """Find the slate's 2 kHz beep onset in 16 kHz mono witness audio.
    Short-time spectra (16 ms window, 4 ms hop): the beep is a ~120 ms
    burst with most of its energy inside 1700-2300 Hz, which real program
    audio almost never does. Returns {time, peak_ratio} or None."""
    if not HAVE_NUMPY or witness_audio is None:
        return None
    x = witness_audio.astype(np.float64)
    x -= x.mean()
    nper, hop = 256, 64
    if len(x) < nper * 4:
        return None
    win = np.hanning(nper)
    nframes = 1 + (len(x) - nper) // hop
    idx = np.arange(nper)[None, :] + hop * np.arange(nframes)[:, None]
    frames = x[idx] * win
    spec = np.abs(np.fft.rfft(frames, axis=1)) ** 2  # (nframes, 129)
    freqs = np.fft.rfftfreq(nper, 1.0 / SR)
    band = (freqs >= 1700) & (freqs <= 2300)
    band_e = spec[:, band].sum(axis=1)
    total_e = spec.sum(axis=1) + 1e-12
    ratio = band_e / total_e
    med_band = float(np.median(band_e)) or 1.0
    hot = (ratio > 0.50) & (band_e > 20.0 * med_band)
    if not hot.any():
        log(f"beep detect: no 2 kHz burst found (peak band ratio "
            f"{ratio.max():.2f})")
        return None
    # first hot frame that stays hot-ish for a burst-length run (~120 ms)
    need = max(3, int(0.10 * SR / hop))  # ~100 ms of the next 120 ms
    for i in np.where(hot)[0]:
        window = hot[i:i + int(0.12 * SR / hop)]
        if len(window) and window.sum() >= need:
            t = i * hop / SR
            log(f"beep detect: beep onset t={t:.3f}s "
                f"(peak band ratio {ratio[i:i + len(window)].max():.2f})")
            return {"time": t, "peak_ratio": float(ratio[i])}
    log("beep detect: hot frames found but none sustained a burst")
    return None


# --------------------------------------------------------------------------
# sessions — the log folder Vesper reads to diagnose a cut

class Session:
    def __init__(self, kind):
        stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
        self.dir = os.path.join(SESSIONS_DIR, f"{stamp}-{kind}")
        os.makedirs(os.path.join(self.dir, "frames"), exist_ok=True)
        self.log_path = os.path.join(self.dir, "session.log")
        self.data = {"kind": kind, "created": datetime.now().isoformat(),
                     "app": "Vesper Cut Studio", "frames": []}
        self._fh = open(self.log_path, "a", encoding="utf-8")
        self.log(f"session opened: {self.dir}")

    def log(self, msg):
        line = f"[{datetime.now().strftime('%H:%M:%S')}] {msg}"
        print(line, flush=True)
        self._fh.write(line + "\n")
        self._fh.flush()

    def save(self):
        with open(os.path.join(self.dir, "session.json"), "w",
                  encoding="utf-8") as fh:
            json.dump(self.data, fh, indent=2)

    def close(self):
        self.save()
        self._fh.close()


def grab_frame(video_path, t, out_path, log=print):
    """One ffmpeg still at time t (input-seeked, 1280 wide)."""
    r = run(["ffmpeg", "-y", "-v", "error", "-ss", f"{max(t, 0):.3f}",
             "-i", video_path, "-frames:v", "1",
             "-vf", "scale=1280:-2", out_path])
    ok = r.returncode == 0 and os.path.exists(out_path) \
        and os.path.getsize(out_path) > 0
    if not ok:
        log(f"frame grab FAILED at t={t:.2f}s from "
            f"{os.path.basename(video_path)}")
    return ok


def grab_flight_frame(chapters, durations, t, out_path, log=print):
    """Grab at joined-timeline time t from the right chapter file."""
    acc = 0.0
    for path, dur in zip(chapters, durations):
        if t <= acc + dur or path == chapters[-1]:
            return grab_frame(path, t - acc, out_path, log)
        acc += dur
    return False


# --------------------------------------------------------------------------
# align

def do_align(flight, witness, songs, press=None):
    """flight: [paths in join order]; witness: path; songs: [paths];
    press: joined-timeline seconds of the visible press, or None.
    Returns (Session, result dict)."""
    s = Session("align")
    log = s.log
    result = {"ok": False}
    try:
        finfo = [ffprobe_info(p) for p in flight]
        fdurs = [f["duration"] for f in finfo]
        s.data["flight"] = finfo
        s.data["witness"] = ffprobe_info(witness) if witness else None
        s.data["press"] = press
        log(f"flight: {len(flight)} clip(s), total "
            f"{sum(fdurs):.2f}s — " + ", ".join(
                f"{os.path.basename(f['path'])} ({f['duration']:.2f}s)"
                for f in finfo))
        if press is not None:
            log(f"press anchor marked by Corey at flight t={press:.2f}s")
            out = os.path.join(s.dir, "frames", "press.jpg")
            if grab_flight_frame(flight, fdurs, press, out, log):
                s.data["frames"].append("frames/press.jpg")

        # --- slate detection (primary anchor)
        det = {"flash_flight": None, "flash_witness": None, "beep": None,
               "witness_skew_seconds": None, "anchor": None, "delta": 0.0}
        flash_flight = detect_flash(flight[0], log) if flight else None
        if flash_flight:
            det["flash_flight"] = flash_flight
            out = os.path.join(s.dir, "frames", "slate-flash-flight.jpg")
            if grab_frame(flight[0], flash_flight["time"], out, log):
                s.data["frames"].append("frames/slate-flash-flight.jpg")
        flash_wit = detect_flash(witness, log) if witness else None
        if flash_wit:
            det["flash_witness"] = flash_wit

        # --- witness audio: slate beep + song placement
        wa = load_mono16k(witness) if witness else None
        if witness and wa is None:
            log("witness audio would not decode"
                + ("" if HAVE_NUMPY else " (numpy missing — align needs it: "
                   "pip install numpy)"))
        beep = detect_beep(wa, log) if wa is not None else None
        if beep:
            det["beep"] = beep
        if flash_wit and beep:
            skew = flash_wit["time"] - beep["time"]
            det["witness_skew_seconds"] = skew
            log(f"witness A/V skew: flash shows at {flash_wit['time']:.3f}s "
                f"in the witness picture but its beep sits at "
                f"{beep['time']:.3f}s in the witness audio — the witness "
                f"audio runs {skew:+.2f}s against its own picture "
                f"(positive = audio ahead)")

        placements = []
        if wa is not None:
            for sp in songs:
                got = place_in_witness(wa, sp)
                si = ffprobe_info(sp)
                row = {"path": sp, "name": os.path.basename(sp),
                       "duration": si["duration"],
                       "witness_pos": None, "strength": None}
                if got:
                    row["witness_pos"], row["strength"] = got
                    log(f"song {row['name']}: witness t={got[0]:.2f}s "
                        f"(peak/median {got[1]:.1f})")
                else:
                    log(f"song {row['name']}: NOT placed in the witness")
                placements.append(row)
        s.data["songs"] = placements

        # --- choose the anchor, map witness positions onto the flight
        if flash_flight and beep:
            det["anchor"] = "slate"
            det["delta"] = flash_flight["time"] - beep["time"]
            log(f"anchor: VESPER SLATE — flight flash "
                f"{flash_flight['time']:.3f}s minus witness beep "
                f"{beep['time']:.3f}s gives delta {det['delta']:+.3f}s "
                f"applied to every witness position")
        elif press is not None:
            first = next((p for p in placements
                          if p["witness_pos"] is not None), None)
            if first:
                det["anchor"] = "press"
                det["delta"] = press - first["witness_pos"]
                log(f"anchor: MARK PRESS — press {press:.2f}s minus first "
                    f"song's witness position {first['witness_pos']:.2f}s "
                    f"gives delta {det['delta']:+.3f}s (witness internal "
                    f"spacing preserved)")
            else:
                det["anchor"] = "none"
                log("anchor: NONE — press marked but no song placed in "
                    "the witness; starts left at 0 for hand placement")
        else:
            det["anchor"] = "witness-from-zero"
            det["delta"] = 0.0
            log("anchor: NONE — no slate, no press. Witness positions "
                "mapped 1:1 onto the flight. WARNING: this trusts the "
                "witness audio's absolute timing, which bit us on "
                "Dec 17 — mark the press or use the slate.")
        for row in placements:
            if row["witness_pos"] is not None:
                row["start"] = round(row["witness_pos"] + det["delta"], 3)
            else:
                row["start"] = 0.0
            out = os.path.join(
                s.dir, "frames",
                "song-start-" + re.sub(r"[^A-Za-z0-9]+", "_",
                                       row["name"])[:40] + ".jpg")
            if grab_flight_frame(flight, fdurs, row["start"], out, log):
                s.data["frames"].append("frames/" + os.path.basename(out))
        s.data["detections"] = det
        result = {"ok": True, "session": s.dir, "detections": det,
                  "placements": placements,
                  "flight_total": sum(fdurs)}
        log(f"align done — anchor={det['anchor']}, "
            f"delta={det['delta']:+.3f}s")
    except Exception as e:
        log(f"ALIGN FAILED: {e}")
        result = {"ok": False, "error": str(e), "session": s.dir}
    s.data["result"] = result
    s.close()
    return result


# --------------------------------------------------------------------------
# render

def ffmpeg_join(chapter_paths, out, log=print):
    """Concat-join chapters, stream copy first, re-encode fallback.
    (Proven shape from watch.py.)"""
    lst = out + ".concat.txt"
    with open(lst, "w") as fh:
        for p in chapter_paths:
            fh.write(f"file '{p}'\n")
    cmd = ["ffmpeg", "-y", "-v", "error", "-f", "concat", "-safe", "0",
           "-i", lst, "-c", "copy", out]
    log("join: " + " ".join(cmd))
    r = run(cmd)
    if r.returncode != 0 or not os.path.exists(out):
        log(f"join stream-copy failed ({r.stderr[-200:]}); re-encoding")
        cmd = ["ffmpeg", "-y", "-v", "error", "-f", "concat", "-safe", "0",
               "-i", lst, "-c:v", "libx264", "-crf", "18", "-preset",
               "veryfast", "-an", out]
        log("join: " + " ".join(cmd))
        r = run(cmd)
    try:
        os.unlink(lst)
    except OSError:
        pass
    if r.returncode != 0 or not os.path.exists(out):
        raise RuntimeError(f"chapter join failed: {r.stderr[-400:]}")
    return out


def do_render(flight, songs, outdir, outname, press=None, job=None):
    """songs: [{path, start}] with final start times on the flight
    timeline. Renders locally; writes its own session folder."""
    s = Session("render")
    base_log = s.log
    log = base_log
    if job is not None:
        job["session"] = s.dir

        def jlog(msg):
            base_log(msg)
            job["log"] = (job.get("log", "") + msg + "\n")[-8000:]
        log = jlog
    try:
        os.makedirs(outdir, exist_ok=True)
        outpath = os.path.join(outdir, outname)
        fdurs = [ffprobe_duration(p) for p in flight]
        flight_dur = sum(fdurs)
        s.data.update({"flight": flight, "songs": songs, "press": press,
                       "flight_total": flight_dur, "output": outpath})
        log(f"render: {len(flight)} flight clip(s) ({flight_dur:.2f}s), "
            f"{len(songs)} song(s) -> {outpath}")
        joined = os.path.join(s.dir, "joined.mp4")
        ffmpeg_join(flight, joined, log)

        cmd = ["ffmpeg", "-y", "-v", "error", "-i", joined]
        for sg in songs:
            cmd += ["-i", sg["path"]]
        if songs:
            filters, labels = [], []
            for i, sg in enumerate(songs):
                ms = int(round(max(sg["start"], 0.0) * 1000))
                filters.append(f"[{i + 1}:a]adelay={ms}:all=1[s{i}]")
                labels.append(f"[s{i}]")
                log(f"song {os.path.basename(sg['path'])}: "
                    f"start {sg['start']:.3f}s (adelay {ms} ms)")
            if len(songs) == 1:
                mix = labels[0]
            else:
                filters.append("".join(labels)
                               + f"amix=inputs={len(songs)}:normalize=0[mix]")
                mix = "[mix]"
            cmd += ["-filter_complex", ";".join(filters),
                    "-map", "0:v:0", "-map", mix]
        cmd += ["-c:v", "copy", "-c:a", "aac", "-b:a", "192k",
                "-t", f"{flight_dur:.3f}", outpath]
        log("render: " + " ".join(cmd))
        r = run(cmd)
        if r.returncode != 0 or not os.path.exists(outpath):
            raise RuntimeError(f"render failed: {r.stderr[-500:]}")
        log(f"render output: {outpath} "
            f"({os.path.getsize(outpath)} bytes, "
            f"{ffprobe_duration(outpath):.2f}s)")

        if press is not None:
            out = os.path.join(s.dir, "frames", "press.jpg")
            if grab_frame(outpath, press, out, log):
                s.data["frames"].append("frames/press.jpg")
        for sg in songs:
            out = os.path.join(
                s.dir, "frames",
                "song-start-" + re.sub(r"[^A-Za-z0-9]+", "_",
                                       os.path.basename(sg["path"]))[:40]
                + ".jpg")
            if grab_frame(outpath, sg["start"], out, log):
                s.data["frames"].append("frames/" + os.path.basename(out))
        try:
            os.unlink(joined)
        except OSError:
            pass
        s.data["result"] = {"ok": True, "output": outpath}
        if job is not None:
            job.update({"status": "done", "output": outpath})
        log("render done")
    except Exception as e:
        log(f"RENDER FAILED: {e}")
        s.data["result"] = {"ok": False, "error": str(e)}
        if job is not None:
            job.update({"status": "failed", "error": str(e)})
    s.close()
    return s.dir


# --------------------------------------------------------------------------
# HTTP server

JOBS = {}
JOB_SEQ = [0]


def _json(handler, obj, code=200):
    body = json.dumps(obj).encode("utf-8")
    handler.send_response(code)
    handler.send_header("Content-Type", "application/json")
    handler.send_header("Content-Length", str(len(body)))
    handler.end_headers()
    handler.wfile.write(body)


class Handler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def log_message(self, *a):
        pass

    # -- GET ------------------------------------------------------------
    def do_GET(self):
        u = urlparse(self.path)
        q = parse_qs(u.query)
        try:
            if u.path in ("/", "/index.html"):
                return self._file(os.path.join(HERE, "studio.html"),
                                  "text/html; charset=utf-8")
            if u.path in ("/slate", "/slate.html"):
                return self._file(os.path.join(HERE, "slate.html"),
                                  "text/html; charset=utf-8")
            if u.path == "/api/probe":
                path = q.get("path", [""])[0]
                if not os.path.isfile(path):
                    return _json(self, {"ok": False, "error": "no such file"})
                info = ffprobe_info(path)
                info["ok"] = True
                info["name"] = os.path.basename(path)
                return _json(self, info)
            if u.path == "/api/listdir":
                return _json(self, self._listdir(q.get("path", [""])[0]))
            if u.path == "/media":
                return self._media(q.get("path", [""])[0])
            if u.path.startswith("/api/job/"):
                job = JOBS.get(u.path.rsplit("/", 1)[1])
                if job is None:
                    return _json(self, {"ok": False, "error": "no such job"},
                                 404)
                return _json(self, {"ok": True, **job})
            if u.path == "/api/sessionlog":
                d = q.get("dir", [""])[0]
                p = os.path.join(d, "session.log")
                if os.path.dirname(os.path.abspath(p)) != \
                        os.path.abspath(d) or not os.path.isfile(p):
                    return _json(self, {"ok": False, "error": "no session"},
                                 404)
                with open(p, encoding="utf-8", errors="replace") as fh:
                    body = fh.read().encode("utf-8")
                self.send_response(200)
                self.send_header("Content-Type", "text/plain; charset=utf-8")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)
                return
            return _json(self, {"ok": False, "error": "not found"}, 404)
        except BrokenPipeError:
            pass
        except Exception as e:
            return _json(self, {"ok": False, "error": str(e)}, 500)

    def _listdir(self, path):
        if not path or not os.path.isdir(path):
            path = os.path.expanduser("~")
        path = os.path.abspath(path)
        entries = []
        try:
            names = sorted(os.listdir(path), key=lambda n: n.lower())
        except OSError as e:
            return {"ok": False, "error": str(e), "path": path}
        for name in names:
            full = os.path.join(path, name)
            if os.path.isdir(full):
                entries.append({"name": name, "path": full, "dir": True})
            elif os.path.splitext(name)[1].lower() in MEDIA_EXTS:
                entries.append({"name": name, "path": full, "dir": False,
                                "size": os.path.getsize(full)})
        parent = os.path.dirname(path)
        return {"ok": True, "path": path,
                "parent": parent if parent != path else None,
                "entries": entries}

    def _file(self, path, ctype):
        if not os.path.isfile(path):
            return _json(self, {"ok": False, "error": "missing file"}, 404)
        with open(path, "rb") as fh:
            body = fh.read()
        self.send_response(200)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def _media(self, path):
        if not path or not os.path.isfile(path):
            return _json(self, {"ok": False, "error": "no such file"}, 404)
        size = os.path.getsize(path)
        start, end = 0, size - 1
        status = 200
        rng = self.headers.get("Range")
        if rng:
            m = re.match(r"bytes=(\d*)-(\d*)", rng)
            if m:
                if m.group(1):
                    start = int(m.group(1))
                if m.group(2):
                    end = int(m.group(2))
                end = min(end, size - 1)
                status = 206
        length = end - start + 1
        ext = os.path.splitext(path)[1].lower()
        ctype = {".mp4": "video/mp4", ".mov": "video/quicktime",
                 ".webm": "video/webm", ".mkv": "video/x-matroska",
                 ".mp3": "audio/mpeg", ".wav": "audio/wav",
                 ".m4a": "audio/mp4", ".aac": "audio/aac",
                 ".flac": "audio/flac", ".ogg": "audio/ogg"}.get(
                     ext, "application/octet-stream")
        self.send_response(status)
        self.send_header("Content-Type", ctype)
        self.send_header("Accept-Ranges", "bytes")
        self.send_header("Content-Length", str(length))
        if status == 206:
            self.send_header("Content-Range",
                             f"bytes {start}-{end}/{size}")
        self.end_headers()
        with open(path, "rb") as fh:
            fh.seek(start)
            left = length
            while left > 0:
                chunk = fh.read(min(1 << 18, left))
                if not chunk:
                    break
                self.wfile.write(chunk)
                left -= len(chunk)

    # -- POST -----------------------------------------------------------
    def do_POST(self):
        u = urlparse(self.path)
        try:
            n = int(self.headers.get("Content-Length") or 0)
            body = json.loads(self.rfile.read(n) or b"{}")
            if u.path == "/api/align":
                result = do_align(body.get("flight") or [],
                                  body.get("witness") or None,
                                  body.get("songs") or [],
                                  body.get("press"))
                return _json(self, result)
            if u.path == "/api/render":
                JOB_SEQ[0] += 1
                jid = str(JOB_SEQ[0])
                job = {"status": "running", "log": "", "session": None,
                       "output": None}
                JOBS[jid] = job
                args = (body.get("flight") or [], body.get("songs") or [],
                        body.get("outdir") or HERE,
                        body.get("outname") or "vesper-cut-studio.mp4",
                        body.get("press"), job)
                def _run_render(a=args, j=job):
                    try:
                        do_render(*a)
                    except Exception as e:
                        j.update({"status": "failed", "error": str(e)})
                threading.Thread(target=_run_render, daemon=True).start()
                return _json(self, {"ok": True, "job": jid})
            return _json(self, {"ok": False, "error": "not found"}, 404)
        except Exception as e:
            return _json(self, {"ok": False, "error": str(e)}, 500)


def main():
    port = 8765
    if "--port" in sys.argv:
        port = int(sys.argv[sys.argv.index("--port") + 1])
    os.makedirs(SESSIONS_DIR, exist_ok=True)
    srv = ThreadingHTTPServer(("127.0.0.1", port), Handler)
    print(f"Vesper Cut Studio on http://127.0.0.1:{port}/ "
          f"(numpy: {'yes' if HAVE_NUMPY else 'NO — align needs it'})",
          flush=True)
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        pass


if __name__ == "__main__":
    main()
