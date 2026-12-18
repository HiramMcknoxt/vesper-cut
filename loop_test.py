#!/usr/bin/env python3
#  ___
# (o o)   VESPER · the evening watch
# (   )   Vesper Cut loop test, for Corey Spangler — Cabot, Arkansas
#  ^^^
"""LEGACY / SUPERSEDED (Dec 17, 2026): belonged to the retired watcher + R2 design — see README.md.
End-to-end test of the hosted Vesper Cut loop, using the tiny synthetic
pile in /tmp/vctest/in (2 DJI chapters + witness + 2 songs):

  upload through the site's own API (same calls the phone page makes)
  -> watcher --once chops it -> download the cut from the site
  -> byte-compare against the watcher's local output.

Base URL: LOOP_BASE env, else the production domain; if that redirects to
Access, fall back to the latest deployment URL (previews are not behind
the apex Access app).

Run: ~/workspace/venvs/vespercut/bin/python loop_test.py
"""
import glob
import hashlib
import json
import os
import subprocess
import sys
import urllib.request
import urllib.error

HERE = os.path.dirname(os.path.abspath(__file__))
PILE = "/tmp/vctest/in"
ACC = "4acdd1876646650e0e0a832c61611bc0"
CF = os.path.expanduser("~/workspace/custom-connectors/custom.cloudflare-api/bin/cf_request.py")
PY = os.path.expanduser("~/workspace/venvs/cfdeploy/bin/python")
VPY = os.path.expanduser("~/workspace/venvs/vespercut/bin/python")


def http(method, url, body=None, ctype=None):
    req = urllib.request.Request(url, method=method, data=body)
    if ctype:
        req.add_header("Content-Type", ctype)
    try:
        with urllib.request.urlopen(req, timeout=120) as r:
            return r.status, r.read()
    except urllib.error.HTTPError as e:
        return e.code, e.read()


def jhttp(method, url, obj=None):
    body = json.dumps(obj).encode() if obj is not None else None
    st, data = http(method, url, body, "application/json")
    if st >= 300:
        raise RuntimeError(f"{method} {url} -> {st}: {data[:200]}")
    return json.loads(data)


def pick_base():
    base = os.environ.get("LOOP_BASE")
    if base:
        return base.rstrip("/")
    st, _ = http("GET", "https://vesper-cut.pages.dev/api/jobs")
    if st in (200, 503):
        return "https://vesper-cut.pages.dev"
    r = subprocess.run([PY, CF, "GET",
                        f"/accounts/{ACC}/pages/projects/vesper-cut/deployments"],
                       capture_output=True, text=True)
    deps = json.loads(r.stdout).get("result") or []
    if not deps:
        raise RuntimeError("no deployments found")
    return deps[0]["url"]


def main():
    base = pick_base()
    print("base:", base)
    files = []
    for name in sorted(os.listdir(PILE)):
        p = os.path.join(PILE, name)
        if os.path.isfile(p):
            files.append({"name": name, "size": os.path.getsize(p), "path": p})
    assert files, "empty test pile"

    job = jhttp("POST", base + "/api/jobs",
                {"note": "loop test", "files": [{ "name": f["name"], "size": f["size"]} for f in files]})
    jid = job["id"]
    print("job:", jid)
    for f in files:
        data = open(f["path"], "rb").read()
        c = jhttp("POST", f"{base}/api/jobs/{jid}/mp/create",
                  {"name": f["name"], "type": "application/octet-stream"})
        st, resp = http("PUT", f"{base}/api/jobs/{jid}/mp/part?key={c['key']}&uploadId={c['uploadId']}&n=1", data, "application/octet-stream")
        if st != 200:
            raise RuntimeError(f"part upload {f['name']} -> {st}: {resp[:200]}")
        part = json.loads(resp)
        done = jhttp("POST", f"{base}/api/jobs/{jid}/mp/complete",
                     {"key": c["key"], "uploadId": c["uploadId"],
                      "parts": [{"partNumber": part["partNumber"], "etag": part["etag"]}]})
        print(f"  uploaded {f['name']} -> job status {done['status']}")

    r = subprocess.run([VPY, os.path.join(HERE, "watch.py"), "--once"],
                       capture_output=True, text=True)
    print("watcher:", (r.stdout or "").strip().splitlines()[-3:])
    if r.returncode != 0:
        raise RuntimeError("watcher failed: " + r.stderr[-400:])

    jobs = jhttp("GET", base + "/api/jobs")["jobs"]
    mine = [j for j in jobs if j["id"] == jid]
    assert mine, "job vanished from list"
    mine = mine[0]
    print("final status:", mine["status"], "|", mine["message"])
    assert mine["status"] == "Ready", mine
    assert mine["output"], "no output on job"

    st, data = http("GET", f"{base}/api/jobs/{jid}/download")
    assert st == 200, f"download -> {st}"
    local = glob.glob(os.path.join(HERE, "work", jid, "*.mp4"))
    assert local, "watcher output file not found locally"
    ldata = open(local[0], "rb").read()
    same = hashlib.sha256(data).hexdigest() == hashlib.sha256(ldata).hexdigest()
    print(f"downloaded {len(data):,} B; watcher output {len(ldata):,} B; "
          f"byte-identical: {same}")
    assert same and len(data) == mine["output"]["size"]
    print("LOOP TEST: PASS")


if __name__ == "__main__":
    main()
