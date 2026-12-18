#!/usr/bin/env python3
#  ___
# (o o)   VESPER · the evening watch
# (   )   Vesper Cut PUBLIC deploy, for Corey Spangler — Cabot, Arkansas
#  ^^^
"""Deploy the PUBLIC Vesper Cut site (pure static, no worker).

The public tool runs entirely in the visitor's browser (FFmpeg.wasm), so
this project is static assets only — no worker, no bindings, no storage.
Locked to this project on purpose (Nov 29, 2026 lesson): PROJECT is always
vesper-cut-public and SITE_DIR is always this folder's public/.

Run: ~/workspace/venvs/cfdeploy/bin/python deploy_public.py
"""
import base64, json, mimetypes, os, sys, time, urllib.request, urllib.error, uuid
import blake3

sys.path.insert(0, "/opt/muse/skills/custom-connector-setup/bin")
from dynamic_credentials import add_surrogate_to_request

ACCOUNT = "4acdd1876646650e0e0a832c61611bc0"
PROJECT = "vesper-cut-public"
BASE = "https://api.cloudflare.com/client/v4"
SITE_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "public")


def api(method, path, jwt=None, json_body=None, form=None, retries=3):
    url = BASE + path
    data = None
    headers = {}
    if json_body is not None:
        data = json.dumps(json_body).encode()
        headers["Content-Type"] = "application/json"
    if form is not None:
        boundary = "----vesper" + uuid.uuid4().hex
        chunks = []
        for name, value in form:
            chunks.append(f"--{boundary}\r\nContent-Disposition: form-data; name=\"{name}\"\r\n\r\n".encode())
            chunks.append(value if isinstance(value, bytes) else value.encode())
            chunks.append(b"\r\n")
        chunks.append(f"--{boundary}--\r\n".encode())
        data = b"".join(chunks)
        headers["Content-Type"] = f"multipart/form-data; boundary={boundary}"
    last = None
    for attempt in range(retries):
        req = urllib.request.Request(url, data=data, method=method, headers=headers)
        if jwt:
            req.add_header("Authorization", "Bearer " + jwt)
        else:
            add_surrogate_to_request(req, "custom.cloudflare-api", allowed_hosts=["api.cloudflare.com"])
        try:
            with urllib.request.build_opener().open(req, timeout=300) as resp:
                return json.loads(resp.read().decode())
        except urllib.error.HTTPError as e:
            body = e.read().decode(errors="replace")[:800]
            last = RuntimeError(f"{method} {path} -> HTTP {e.code}: {body}")
            if e.code < 500:
                raise last
        except Exception as e:
            last = e
        time.sleep(2 * (attempt + 1))
    raise last


def file_hash(full):
    content = open(full, "rb").read()
    ext = os.path.splitext(full)[1].lstrip(".")
    return blake3.blake3(base64.b64encode(content) + ext.encode()).hexdigest()[:32], content


def main():
    files = {}
    for root, dirs, names in os.walk(SITE_DIR):
        dirs.sort()
        for n in sorted(names):
            if ".bak-" in n:
                continue
            full = os.path.join(root, n)
            rel = "/" + os.path.relpath(full, SITE_DIR).replace(os.sep, "/")
            h, _ = file_hash(full)
            files[rel] = (h, full)
    hashes = sorted({h for h, _ in files.values()})
    print(f"static files: {len(files)} unique hashes: {len(hashes)}", flush=True)

    tok = api("GET", f"/accounts/{ACCOUNT}/pages/projects/{PROJECT}/upload-token")
    jwt = tok["result"]["jwt"]
    missing = api("POST", "/pages/assets/check-missing", jwt=jwt, json_body={"hashes": hashes})["result"]
    print(f"missing assets: {len(missing)}", flush=True)

    by_hash = {}
    for rel, (h, full) in files.items():
        by_hash.setdefault(h, full)
    batch = []
    def flush(batch):
        payload = []
        for h in batch:
            _, content = file_hash(by_hash[h])
            ctype = mimetypes.guess_type(by_hash[h])[0] or "application/octet-stream"
            payload.append({"key": h, "value": base64.b64encode(content).decode(),
                            "metadata": {"contentType": ctype}, "base64": True})
        api("POST", "/pages/assets/upload", jwt=jwt, json_body=payload)
    # Batch by bytes, not count: one 43 MB base64 payload killed the upload
    # worker (HTTP 500 / error 1101, Dec 17, 2026). ~6 MB raw per call is safe.
    batch_bytes = 0
    for h in missing:
        sz = os.path.getsize(by_hash[h])
        if batch and batch_bytes + sz > 6_000_000:
            flush(batch); batch = []; batch_bytes = 0
        batch.append(h); batch_bytes += sz
    if batch:
        flush(batch)
    api("POST", "/pages/assets/upsert-hashes", jwt=jwt, json_body={"hashes": hashes})
    print("assets ok", flush=True)

    manifest = {rel: h for rel, (h, _) in files.items()}
    form = [("manifest", json.dumps(manifest)), ("branch", "main")]
    dep = api("POST", f"/accounts/{ACCOUNT}/pages/projects/{PROJECT}/deployments", form=form)
    r = dep["result"]
    print("DEPLOYMENT:", json.dumps({"id": r.get("id"), "url": r.get("url"),
          "stage": (r.get("latest_stage") or {}).get("status"), "env": r.get("environment")}), flush=True)


if __name__ == "__main__":
    main()
