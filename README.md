# Vesper Cut — two versions, one cutter

Vesper Cut lines up flight videos and songs and renders one finished cut:
videos joined in your order, songs laid in from t=0 in your order.

**The watcher design is retired.** The first build (Dec 17, 2026) polled an
R2 bucket from Vesper's VM and kept jobs around. Corey killed it the same
day: no persistent monitoring, nothing stored, nothing running on his
compute for other people. What replaced it:

| Version | Where | Who | How it runs |
|---|---|---|---|
| **Public** | https://vesper-cut-public.pages.dev (a GaiusFPV tool) | anyone | Entirely in the visitor's browser (FFmpeg.wasm). Files never leave their device. Nothing uploaded, nothing stored, no server compute — Corey funds **zero** storage and **zero** compute for the public tool. |
| **Personal** | https://vesper-cut.pages.dev (Cloudflare Access, Corey only) | Corey | A slip printer over his Google Drive. Vesper's runner (`run_job.py`) executes slips with her connected Drive access. |

Produced and Directed by Corey Spangler, Coded by Vesper. AGPLv3 (LICENSE).

Source: https://github.com/thestoicopposition/vesper-cut — this folder is that
repo's content, and the Cloudflare Pages deploys below are built from it.
One exception: the four binary engine parts
(`public/vendor/core/ffmpeg-core.wasm.part00–03`) cannot travel through
the GitHub connector (text-only), so they arrive in the repo via web
upload; until they land, a fresh clone's public page is missing its
engine.

---

## PUBLIC version — in-browser, device-local only

- `public/index.html` — one static page, three lanes (Videos / Witness /
  Songs), drag-to-reorder plus ↑/↓ buttons, one GO button, progress readout,
  download button. No worker, no bindings, no accounts, no uploads.
- On GO it loads FFmpeg.wasm (`@ffmpeg/ffmpeg` 0.12.15 + single-thread
  `@ffmpeg/core` 0.12.10) **vendored onto the page's own origin** under
  `public/vendor/` — browsers refuse to construct a Web Worker from a
  cross-origin script, so the engine can NOT be pointed at a CDN (that was
  the Dec 17 defect, below). The ~31 MB core wasm exceeds Pages' 25 MB
  per-file limit, so it ships as four 8 MB parts
  (`vendor/core/ffmpeg-core.wasm.part00–03`, split from the pristine copy
  in `vendor-src/`) which the page fetches same-origin and stitches into
  one blob before load. Still zero of Corey's compute/storage: static
  Pages serving only. It then runs the exact pipeline proven for the watcher: concat-join the
  videos in lane order (`-c copy`, with a re-encode fallback when clips
  don't share a format), then lay the songs in lane order from t=0
  (`-c:v copy -c:a aac 192k`). Output is handed back as a download; the
  in-tab workbench (MEMFS) is wiped and closing the tab ends everything.
- The single-thread core is deliberate: the multi-thread core needs
  cross-origin isolation (COOP/COEP + SharedArrayBuffer), which breaks
  embeds and is flaky on phones. Single-thread is slower and works
  everywhere.
- **Links are NOT supported, by design.** Fetching a linked file would take
  a server — Corey's rule is $0 of his compute/storage for others — so the
  page says plainly that it works on files from your own device.
- **The witness lane** keeps a witness recording with the pile. This version
  cuts by the order the user sets, so the witness is not used for ordering;
  the self-host kit (below) is the version that can use it.

### Measured limits (state them, don't discover them mid-cut)

- The wasm core's linear memory is capped at **2 GiB** (build-time limit of
  `@ffmpeg/core`); inputs AND the output live in that memory (MEMFS), on top
  of the browser's own copy of each file. A production browser tool using
  the same core caps single-pass inputs at 1.5 GiB for this reason, and a
  1.2 GB single file has been observed crashing a tab outright.
- This page therefore: refuses any single file over **2 GB**, warns at
  **400 MB total** (150 MB on phones/small-memory devices), and disables GO
  past **1.5 GB total**, pointing at the self-host kit instead of crashing.
- Stream-copy joins are fast and light. Re-encodes in wasm run at a
  fraction of native speed and eat far more memory — another reason big
  piles belong in the kit.
- Phones are the weak end: less tab memory, aggressive tab killing. The
  page's small-device warning is set from `navigator.deviceMemory` / UA.

### The self-host kit (jobs too big for a browser)

The same cutter ships as a kit a visitor runs on **their own** machine and
account — that was always the watcher code's destination. `watch.py`
(legacy, in this folder) is the kit's core: it watches a folder/bucket the
owner controls, auto-joins DJI chapters, and can order songs from a
witness recording by waveform cross-correlation. The public page points to
it for piles past the browser ceiling. Kit packaging (installer +
quickstart under the AGPL, name/trademark rules per Corey's house license
terms) is a follow-up Corey has queued after the hosted personal version
proves out.

---

## PERSONAL version — Drive-mapped, Corey only

Corey's flight days run ~11 GB — past small storage tiers — and Drive is
his big-storage home. So the personal version stores nothing on Cloudflare
at all:

- **Inputs by pointing, not uploading.** Corey drops flight files into the
  Drive folder **“Vesper Cut Inbox”** from his phone (the Drive app uploads
  in the background). On the page he picks from that folder — the picker is
  the primary path. (He can also paste a Drive file link to add a file the
  snapshot missed.)
- **The page can't hold his Google credentials** — so the picker list is a
  small **index JSON** in the Drive folder “Vesper Cut System”, shared
  anyone-with-the-link, which **Vesper maintains** (`refresh_inbox.py`,
  run on Corey's word or after a job). The gated worker (`site/_worker.js`)
  fetches it server-side at `/api/inbox` and the page renders names/ids/
  sizes only. Access app `2d0f0c2a-bb2e-4b33-af0c-a0d9e9f325fa`, policy
  “Corey only” (coreyspangler@gmail.com) — verified still gating after the
  redesign redeploy (every path 302s to the Access login).
- **GO prints a job slip** (JSON + short code, e.g. `VC-TEST01`): the three
  lanes in order. Corey pastes the slip to Vesper in chat.
- **The runner is Vesper** (`run_job.py`, using her connected Drive access
  via `hatch_gws_cli`): downloads the slip's Drive files in order, joins,
  lays songs, uploads the cut to **“Vesper Cut — Finished”**, and reports
  back — including which songs came from links. Local scratch is deleted
  after a successful upload.
- **Songs may be links.** Each song slot is a Drive file OR a YouTube/
  Rumble link. Link songs are extracted at run time with **yt-dlp** — the
  exact job Corey's Sonus app was built for on Dec 4 — and the job report
  notes every link-sourced song (YouTube audio is lossy; his accepted
  workflow). yt-dlp lives in `~/workspace/venvs/vespercut` (v2026.12.12).
- **Video is never by YouTube link — Drive is the link route for video.**
  YouTube re-encodes every upload: it crushes D-Log footage, merges DJI
  chapters into one blob, and strips the original timestamps the chapter
  logic depends on. A Drive file is the original bytes; a YouTube link is
  a copy of a copy. Songs are consumable audio, so links are fine there;
  video is the master, so it travels as files.

Drive IDs live in `drive_config.json` (Inbox / Finished / System folders +
the index file ID). `refresh_inbox.py` updates the index **in place** so
the worker's fetch URL never changes.

---

## STUDIO — the local edition (added Dec 18, 2026)

A third edition, for Corey's own PC (deployed to Goliath at
`C:\Muse\vesper-cut-studio\`; source in this repo under
`vesper-cut-studio/`). Corey directed it on a voice call after the
press-anchored Dec 17 rebuild: he wants to lay the tracks himself, test
the cut, and hand Vesper evidence instead of descriptions.

- **Localhost web app** (`vesper_cut_studio.py`, stdlib + numpy): tracks
  for FLIGHT chapters (auto-joined, DJI chapters chain), one WITNESS, and
  ordered SONGS; he adds files from a built-in folder browser, drags the
  order, scrubs previews of the flight and witness, and taps
  **MARK PRESS** at the visible press.
- **ALIGN** cross-correlates each song into the witness audio (the proven
  Dec 17 method — verified Dec 18 against the session's own numbers:
  Real Life at witness 101.26 s, Oxis at 244.68 s, press-anchored to
  107.20 / 250.61 s, exactly the delivered build). Anchors, in order:
  the **VESPER SLATE** (below), then MARK PRESS, then witness-from-zero
  with a warning — a witness's audio can sit seconds off its picture.
- **RENDER** joins and lays the songs locally at his nudged numbers.
- **The feedback loop is the session folder:** every align/render writes
  `sessions/<stamp>-<kind>/` with `session.json`, `session.log` (inputs,
  correlation peaks, anchor + delta, ffmpeg commands) and `frames/`
  stills at the press, the slate flash, and each song start. Corey tests
  in DaVinci, says how it's off, and Vesper reads the session over the
  share and tunes. No giant files travel.
- **Launch:** double-click `launch_studio.pyw` (a small GUI window holds
  the server; the Studio opens in the browser at 127.0.0.1:8765).

### VESPER SLATE — the digital clapboard

Corey's physical slate never arrived, so the phone is the slate:
`slate.html` inside the Studio folder in this repo, deployed as its own
Cloudflare Pages project at **https://vesper-slate.pages.dev** (project
`vesper-slate`, live since Dec 18, 2026), and also served by the Studio
itself at `/slate`. One big button → 3-2-1 countdown → at zero, a
white/red full-screen flash (~120 ms per color) and a loud 2 kHz beep
fire at the same instant, then a running take timer; END MARKER fires a
double flash/beep for tail slates. He starts the witness and drone
recordings, holds the phone where both cameras see it, and taps — the
flash lands in every video and the beep in every audio track at one
instant, and the Studio's ALIGN welds the timelines to it (frame-luma
spike in the flight video + 2 kHz burst onset in the witness audio;
synthetic-test error Dec 18: flash exact to the frame, beep within
8–24 ms). The slate workflow replaces press-hunting for future flights;
the Dec 17 flight has no slate, so the press method stays for it. An
Android build of the same page for Corey's Galaxy A16 ships as
`vesper-slate.apk` (package `org.stoicopposition.vesperslate`,
debug-signed for sideloading).

---

## Verified (Dec 17, 2026, this redesign)

- **Pipeline commands** (join in declared order → song lay-in) proven with
  native FFmpeg 8.1.2 using the identical argument shapes: two 2 s clips
  joined B-then-A against filename order — frame checks show clip B's blue
  at 1 s and clip A's red at 3 s; output audio is the song (660 Hz),
  AAC. ✔
- **Personal loop, end to end, real Drive:** slip `VC-TEST01` (videos
  clipB+clipA from the Inbox, songs = one Drive MP3 + one YouTube link)
  ran through `run_job.py`: yt-dlp extracted the link song, the cut
  uploaded to “Vesper Cut — Finished” (375,384 B), downloaded back and
  frame-verified in the slip's order. The job report flagged the link song
  and the songs-overrun note. ✔
- **Index mechanism:** `refresh_inbox.py` created + shared the index; the
  exact URL the worker fetches returns the JSON. ✔
- **Deploys:** public project `vesper-cut-public` serves the new page
  (HTTP 200, byte-identical); personal project redeployed and the Access
  gate still 302s every path. Both pages' inline scripts pass
  `node --check`. ✔
- **Cross-origin Worker defect — FOUND in a real browser Dec 17, ~16:55,
  and FIXED the same evening.** First browser pass reproduced it in two
  browsers: GO died at engine load with `Failed to construct 'Worker':
  Script at 'https://unpkg.com/@ffmpeg/ffmpeg@0.12.15/dist/esm/worker.js'
  cannot be accessed from origin 'https://vesper-cut-public.pages.dev'` —
  a Worker cannot be constructed from a cross-origin script URL, and the
  loader's default class-worker URL resolves against the module's origin
  (unpkg). Fix: the whole engine is vendored same-origin
  (`public/vendor/ffmpeg/` = @ffmpeg/ffmpeg 0.12.15 esm, `public/vendor/
  util/` = @ffmpeg/util 0.12.2 esm, `public/vendor/core/` = @ffmpeg/core
  0.12.10 esm js + wasm in 4 parts — Pages rejects any single file over
  25 MB; the 32 MB wasm fails upload solo with HTTP 500/1101, so it
  travels in parts and the page reassembles it; `deploy_public.py` now
  batches uploads by bytes after a 43 MB single payload died the same
  way). The page's load call now passes `classWorkerURL`, `coreURL`, and
  a blob `wasmURL` built only from same-origin fetches — **zero unpkg
  URLs remain in the page**. Deployed (production deployment
  `32a6843c-344c-4ff8-917e-dd4afd41ba94`) and verified from the live
  origin: all 17 vendored paths return HTTP 200 at exact expected sizes,
  and the four wasm parts downloaded from the live site reassemble to
  sha256 `9f57947a5bd530d8f00c5b3f2cb2a3492faa7e5d823315342d6a8656d0a6b7b7`,
  identical to the pristine @ffmpeg/core 0.12.10 wasm. ✔ (The in-browser
  GO run itself still needs a re-test after this fix — see below.)

## Not yet verified (needs a real browser — this builder had none)

- The public page's **in-browser GO run, post-fix**. The first real-
  browser pass (Dec 17, ~16:55) ran and caught the cross-origin Worker
  defect recorded above; the vendoring fix is deployed and verified at
  the HTTP level (paths, sizes, wasm hash), but the GO click itself has
  not been re-run in a browser since. The 0.12 wasm packages refuse
  non-browser runtimes by design (`ffmpeg.wasm does not support
  nodejs`), so this seat cannot click it. Re-test: load the page, add
  the two test clips + a song, press GO, confirm the download plays
  B-then-A with the song on top.
- The personal page **rendered while signed in** through Access (the gate,
  the index fetch, and the runner are each verified; the signed-in page
  render is not).

## Retired with this redesign

- **R2 is gone from the design entirely** — no bucket, no binding, and the
  “Corey must enable R2 in the dashboard” step from the watcher build no
  longer exists. Nothing in either version needs it.
- `watch.py` — LEGACY (kept: `run_job.py` imports its ffmpeg helpers; the
  self-host kit builds on it). `run-watcher.sh`, `finish_setup.py`,
  `loop_test.py` — LEGACY, do not run.
- `deploy.py` — personal project deploy (still current).
  `deploy_public.py` — public project deploy (static only).

## Still Corey's / a follow-up

- **gaiusfpv.com hookup:** the public tool lives at
  vesper-cut-public.pages.dev. Putting it on a gaiusfpv.com path/subdomain
  needs the gaiusfpv.com zone, which this API token cannot see (zones list
  is empty for it) — a dashboard step or a token with zone access.
- Self-host kit packaging (queued by Corey after the personal version
  proves out on a real flight day).
- **GitHub Pages mirror:** the repo ships an Actions workflow
  (`.github/workflows/pages.yml`) that serves the `public/` folder, so
  the public page can also live at thestoicopposition.github.io/vesper-cut.
  It goes live once the repo's Pages source is set to "GitHub Actions"
  (Settings → Pages) and the four wasm parts (above) have been uploaded.
