#!/usr/bin/env python3
#  ___
# (o o)   VESPER · the evening watch
# (   )   Vesper Cut personal job runner, for Corey Spangler — Cabot, Arkansas
#  ^^^
"""Run one personal Vesper Cut job from a slip the page printed.

The personal page (Access-gated, Corey only) is a slip printer: Corey lines
up his Drive files in three lanes, drags them into order, presses GO, and
pastes the slip to Vesper. THIS script is the runner. It uses Vesper's own
connected Drive access (hatch_gws_cli) — the page never holds credentials.

Slip shape (JSON):
  {"version": 1, "code": "VC-XXXXXX", "created": "<iso>",
   "videos":  [{"driveId": "...", "name": "..."} ...],   # in cut order
   "witness": [{"driveId": "...", "name": "..."} ...],   # carried, unused
   "songs":   [{"kind": "drive", "driveId": "...", "name": "..."} |
               {"kind": "link",  "url": "https://..."} ...]}  # in play order

Video comes from Drive only — never from a YouTube link: YouTube re-encodes
uploads (crushes D-Log, merges chapters, strips original timestamps).
Songs may be Drive files OR YouTube/Rumble links; link songs are extracted
with yt-dlp (the Sonus mechanism) and the job report says so, because
YouTube audio is lossy — Corey's accepted workflow.

The finished cut is uploaded to the "Vesper Cut — Finished" Drive folder.

Run:  ~/workspace/venvs/vespercut/bin/python run_job.py slip.json
      (or pipe the slip JSON on stdin with "-")

AGPLv3 — see LICENSE in this folder.
"""
import json, os, shutil, subprocess, sys
from urllib.parse import urlparse

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
from watch import ffmpeg_join, ffprobe_duration  # legacy module, proven logic

CONFIG = os.path.join(HERE, "drive_config.json")
GWS = "/opt/hatch/bin/hatch_gws_cli"
WORK = os.path.join(HERE, "work")
LINK_HOSTS = ("youtube.com", "youtu.be", "rumble.com")


def log(msg):
    print(f"[run_job] {msg}", flush=True)


def gws_download(file_id, dest):
    r = subprocess.run(
        [GWS, "drive", "files", "get", "--params",
         json.dumps({"fileId": file_id, "alt": "media"}), "-o", dest],
        capture_output=True, text=True)
    if r.returncode != 0 or not os.path.exists(dest) or os.path.getsize(dest) == 0:
        raise RuntimeError(f"Drive download failed for {file_id}: {r.stderr[-300:]}")


def gws_upload(path, parent):
    r = subprocess.run([GWS, "drive", "+upload", path, "--parent", parent],
                       capture_output=True, text=True)
    if r.returncode != 0:
        raise RuntimeError(f"Drive upload failed: {r.stderr[-300:]}")
    return json.loads(r.stdout)


def ytdlp_bin():
    cand = os.path.expanduser("~/workspace/venvs/vespercut/bin/yt-dlp")
    return cand if os.path.exists(cand) else shutil.which("yt-dlp")


def fetch_link_song(url, dest_noext):
    host = (urlparse(url).hostname or "").lower()
    if not any(host == h or host.endswith("." + h) for h in LINK_HOSTS):
        raise RuntimeError(f"song link host not allowed (YouTube/Rumble only): {host}")
    yt = ytdlp_bin()
    if not yt:
        raise RuntimeError("yt-dlp not found — cannot extract a link song")
    r = subprocess.run(
        [yt, "-x", "--audio-format", "mp3", "--audio-quality", "0",
         "--no-playlist", "-o", dest_noext + ".%(ext)s", url],
        capture_output=True, text=True)
    out = dest_noext + ".mp3"
    if r.returncode != 0 or not os.path.exists(out):
        raise RuntimeError(f"yt-dlp failed for {url}: {(r.stderr or r.stdout)[-300:]}")
    return out


def run(cmd):
    return subprocess.run(cmd, capture_output=True, text=True)


def main():
    if len(sys.argv) < 2:
        sys.exit("usage: run_job.py <slip.json | ->")
    raw = sys.stdin.read() if sys.argv[1] == "-" else open(sys.argv[1]).read()
    slip = json.loads(raw)
    cfg = json.load(open(CONFIG))
    code = slip.get("code", "VC-UNKNOWN")
    videos = slip.get("videos") or []
    songs = slip.get("songs") or []
    if not videos:
        sys.exit("slip has no videos — nothing to cut")

    jdir = os.path.join(WORK, code)
    indir = os.path.join(jdir, "in")
    os.makedirs(indir, exist_ok=True)
    notes = []
    try:
        # ---- gather videos, in the slip's declared order
        vpaths = []
        for i, v in enumerate(videos):
            dest = os.path.join(indir, f"v{i:02d}_" + os.path.basename(v["name"]))
            log(f"video {i + 1}/{len(videos)}: {v['name']}")
            gws_download(v["driveId"], dest)
            vpaths.append(dest)

        # ---- gather songs, in the slip's declared order
        spaths = []
        for i, s in enumerate(songs):
            if s.get("kind") == "link":
                log(f"song {i + 1}/{len(songs)}: LINK {s['url']}")
                p = fetch_link_song(s["url"], os.path.join(indir, f"s{i:02d}"))
                host = (urlparse(s["url"]).hostname or "").lower()
                notes.append(
                    f"song {i + 1} came from a link ({host}) — audio "
                    "extracted with yt-dlp; link audio is lossy, as accepted")
                spaths.append(p)
            else:
                dest = os.path.join(indir, f"s{i:02d}_" + os.path.basename(s["name"]))
                log(f"song {i + 1}/{len(songs)}: {s['name']}")
                gws_download(s["driveId"], dest)
                spaths.append(dest)

        # ---- the chop (same shapes as watch.py's proven process_pile,
        #      but the ORDER IS THE SLIP'S — no auto-sort, no witness call)
        outname = f"vesper-cut-{code}.mp4"
        outpath = os.path.join(jdir, outname)
        joined = outpath + ".joined.mp4"
        ffmpeg_join(vpaths, joined)
        flight_dur = ffprobe_duration(joined)

        if spaths:
            plist = outpath + ".playlist.txt"
            with open(plist, "w") as fh:
                for p in spaths:
                    fh.write(f"file '{p}'\n")
            r = run(["ffmpeg", "-y", "-v", "error",
                     "-i", joined,
                     "-f", "concat", "-safe", "0", "-i", plist,
                     "-map", "0:v:0", "-map", "1:a:0",
                     "-c:v", "copy", "-c:a", "aac", "-b:a", "192k", outpath])
            os.unlink(plist)
            if r.returncode != 0 or not os.path.exists(outpath):
                raise RuntimeError(f"music lay-in failed: {r.stderr[-400:]}")
            music_dur = sum(ffprobe_duration(p) for p in spaths)
            if music_dur < flight_dur - 1:
                notes.append(f"music runs {music_dur:.0f}s of the "
                             f"{flight_dur:.0f}s flight; the tail flies quiet")
            elif music_dur > flight_dur + 1:
                notes.append(f"songs run {music_dur:.0f}s, longer than the "
                             f"{flight_dur:.0f}s flight — the extra audio "
                             "hangs past the picture")
        else:
            os.replace(joined, outpath)
            notes.append("no songs in the slip — cut is silent")
            music_dur = 0.0
        if os.path.exists(joined):
            os.unlink(joined)

        up = gws_upload(outpath, cfg["finished_folder"])
        report = {
            "code": code,
            "output": {"name": outname, "driveId": up.get("id"),
                       "bytes": os.path.getsize(outpath)},
            "videos": len(vpaths), "songs": len(spaths),
            "flight_seconds": round(flight_dur, 1),
            "music_seconds": round(music_dur, 1),
            "notes": notes,
        }
        print(json.dumps(report, indent=2))
        shutil.rmtree(jdir, ignore_errors=True)
        log(f"DONE — {outname} is in 'Vesper Cut — Finished' ({up.get('id')})")
        return 0
    except Exception as e:
        log(f"FAILED ({code}): {e} — work kept in {jdir} for a look")
        raise


if __name__ == "__main__":
    sys.exit(main())
