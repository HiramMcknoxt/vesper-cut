# Vesper Cut Studio — the local edition

Vesper Cut, running on **your own PC** (built for Goliath). You lay the
clips on their tracks, the Studio lines the songs up, renders on the
machine, and writes a session log for every cut. Nothing travels to a
server; the giant flight files never move.

Produced and Directed by Corey Spangler, Coded by Vesper. AGPLv3.

## Launch

Double-click **`launch_studio.pyw`** in this folder. A small window opens
("Vesper Cut Studio is running") and the Studio opens in your browser at
`http://127.0.0.1:8765/`. Keep the little window open while you work;
closing it stops the Studio.

Needs: Python 3 with **numpy** (`pip install numpy`) for the ALIGN step —
the app still opens, previews and renders without it, but aligning songs
to the witness is numpy math. ffmpeg/ffprobe must be on the PATH.

## The loop

1. **Files panel (left):** open the folder holding the flight, add clips
   to the tracks — FLIGHT clips in join order (DJI chapters chain into
   one flight), one WITNESS, SONGS in play order.
2. **Preview:** scrub the flight video. If you pressed play on camera,
   park the playhead on the press and tap **MARK PRESS**.
3. **ALIGN:** the Studio decodes the witness audio, cross-correlates each
   song into it, and proposes a start time for every song on the flight
   timeline. Anchoring, in order:
   - **VESPER SLATE** (best): if you slated the take, the flash in the
     flight video and the beep in the witness audio tie the timelines
     together — no press-hunting.
   - **MARK PRESS**: songs keep their witness spacing, shifted so the
     first song starts at your marked press.
   - Neither: witness positions mapped 1:1, with a warning in the log —
     a witness's audio can sit seconds off its own picture (Dec 17,
     2026: ~6 s), so this is the fallback, not the plan.
4. **Nudge** each song (±0.05 s / ±0.5 s buttons or type the number).
5. **RENDER:** chapters join (stream copy), songs land at your numbers
   (AAC 192k), output MP4 goes to the folder you picked.
6. **Test it in DaVinci.** Off by a hair? Tell Vesper how it's off — she
   reads the **session folder** and tunes from evidence, not memory.

## Session folders — the feedback channel

Every ALIGN and RENDER writes `sessions/<date>-<time>-<kind>/` beside the
app:

- `session.json` — every input path, duration, correlation peak, chosen
  offset, the anchor and delta, the exact ffmpeg commands' results.
- `session.log` — the same story in words, including what the slate
  detector measured and the witness A/V skew when a slate was found.
- `frames/` — stills at the press, at the slate flash, and at each song's
  start in the flight video.

## VESPER SLATE (companion, in this folder: `slate.html`)

A digital clapboard for the phone — the slate Corey ordered never
arrived, so the phone is the slate. Open it live at
**https://vesper-slate.pages.dev** (its own Cloudflare Pages project),
or from this folder's `slate.html` (the Studio also serves it at
`/slate`), add it to the home screen, and at the start of a flight:

1. Start the witness recording and the drone recording.
2. Hold the phone where **both** cameras can see the screen.
3. Tap **SLATE** → 3-2-1 → white/red flash + a loud 2 kHz beep at the
   same instant, then a running take timer.
4. Wrapping up, **END MARKER** gives a double flash + double beep for a
   tail slate.

The flash lands in every video and the beep in every audio track at the
same instant, so the Studio's ALIGN can weld the timelines exactly —
that replaces press-hunting for every flight from now on. (The Dec 17
flight has no slate; the press method stays for it.)

An Android build of the same slate (for the Galaxy A16) ships as
`vesper-slate.apk` — same page, wrapped: package
`org.stoicopposition.vesperslate`, debug-signed for sideloading.
