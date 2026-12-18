#!/usr/bin/env python3
#  ___
# (o o)   VESPER · the evening watch
# (   )   Vesper Cut finish-setup, for Corey Spangler — Cabot, Arkansas
#  ^^^
"""LEGACY / SUPERSEDED (Dec 17, 2026): belonged to the retired watcher + R2 design — see README.md.
Run AFTER Corey enables R2 in the Cloudflare dashboard (see README.md).

Steps:
  1. Create the `vesper-cut` R2 bucket (API; if the API token refuses,
     create it in the dashboard during the same visit as the API token).
  2. Merge the R2 binding (BUCKET -> vesper-cut) into the Pages project's
     production deployment_configs (GET first, merge, PATCH — never clobber).
  3. Redeploy the site (deploy.py) so the binding takes effect.
  4. If r2-creds.json exists, run the full loop test: upload the tiny test
     pile in /tmp/vctest through the site's own API on the deployment URL,
     run the watcher once, download the cut back, compare bytes.
  5. Verify the Access gate on https://vesper-cut.pages.dev (expect a 302
     to the Cloudflare Access login).

Run: ~/workspace/venvs/cfdeploy/bin/python finish_setup.py
"""
import json, os, subprocess, sys, time, urllib.request

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "custom-connectors",
                                "custom.cloudflare-api", "bin"))
import importlib.util
spec = importlib.util.spec_from_file_location(
    "cf_request", os.path.expanduser(
        "~/workspace/custom-connectors/custom.cloudflare-api/bin/cf_request.py"))
# cf_request.py is a CLI, not a library — shell out to it instead.
CF = os.path.expanduser("~/workspace/custom-connectors/custom.cloudflare-api/bin/cf_request.py")
PY = os.path.expanduser("~/workspace/venvs/cfdeploy/bin/python")
ACC = "4acdd1876646650e0e0a832c61611bc0"


def cf(method, path, body=None):
    cmd = [PY, CF, method, path]
    if body is not None:
        cmd.append(json.dumps(body))
    r = subprocess.run(cmd, capture_output=True, text=True)
    try:
        return json.loads(r.stdout)
    except Exception:
        return {"raw": r.stdout, "stderr": r.stderr, "rc": r.returncode}


def main():
    # 1. Bucket
    got = cf("GET", f"/accounts/{ACC}/r2/buckets")
    names = [b.get("name") for b in (got.get("result") or {}).get("buckets", [])] \
        if isinstance(got.get("result"), dict) else []
    if "vesper-cut" in names:
        print("bucket vesper-cut: exists")
    else:
        made = cf("POST", f"/accounts/{ACC}/r2/buckets", {"name": "vesper-cut"})
        if made.get("success"):
            print("bucket vesper-cut: created")
        else:
            print("bucket create FAILED:", json.dumps(made)[:400])
            print("-> create bucket 'vesper-cut' in the dashboard "
                  "(R2 -> Create bucket), then re-run this script.")
            return 1

    # 2. Binding (merge into existing production config)
    proj = cf("GET", f"/accounts/{ACC}/pages/projects/vesper-cut")
    if not proj.get("success"):
        print("project GET failed:", json.dumps(proj)[:300])
        return 1
    dc = proj["result"].get("deployment_configs") or {}
    prod = dc.get("production") or {}
    r2b = prod.get("r2_buckets") or {}
    if r2b.get("BUCKET", {}).get("name") == "vesper-cut":
        print("binding BUCKET -> vesper-cut: already set")
    else:
        r2b["BUCKET"] = {"name": "vesper-cut"}
        prod["r2_buckets"] = r2b
        dc["production"] = prod
        patched = cf("PATCH", f"/accounts/{ACC}/pages/projects/vesper-cut",
                     {"deployment_configs": dc})
        if patched.get("success"):
            print("binding BUCKET -> vesper-cut: set")
        else:
            print("binding PATCH FAILED:", json.dumps(patched)[:400])
            return 1

    # 3. Redeploy
    r = subprocess.run([PY, os.path.join(HERE, "deploy.py")],
                       capture_output=True, text=True)
    print(r.stdout.strip().splitlines()[-1] if r.stdout else r.stderr[:300])

    # 4. Full loop test (needs watcher creds for the S3 side of the watcher;
    #    the upload half goes through the site's API either way)
    creds = os.path.join(HERE, "r2-creds.json")
    if not os.path.exists(creds):
        print("loop test SKIPPED: r2-creds.json missing — create the R2 API "
              "token (dashboard: R2 -> Manage R2 API Tokens, Object Read & "
              "Write, bucket vesper-cut) and save r2-creds.json, then run "
              "loop_test.py.")
        return 0
    r = subprocess.run([os.path.expanduser("~/workspace/venvs/vespercut/bin/python"),
                        os.path.join(HERE, "loop_test.py")],
                       capture_output=True, text=True)
    print(r.stdout)
    if r.returncode != 0:
        print("loop test FAILED:", r.stderr[-500:])
        return 1

    # 5. Access gate check
    try:
        req = urllib.request.Request("https://vesper-cut.pages.dev/",
                                     method="GET")
        class NoRedir(urllib.request.HTTPRedirectHandler):
            def redirect_request(self, *a):
                return None
        with urllib.request.build_opener(NoRedir()).open(req, timeout=30) as resp:
            print("access gate: HTTP", resp.status, "(200 = NOT gated!)")
    except urllib.error.HTTPError as e:
        print("access gate: HTTP", e.code,
              "->", e.headers.get("Location", "")[:80])
    return 0


if __name__ == "__main__":
    sys.exit(main())
