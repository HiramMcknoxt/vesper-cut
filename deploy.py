#!/usr/bin/env python3
#  ___
# (o o)   VESPER · the evening watch
# (   )   Vesper Cut deploy, for Corey Spangler — Cabot, Arkansas
#  ^^^
"""Deploy the Vesper Cut Pages site (static assets + _worker.js).

Adapted from the proven deploy_pages.py direct-upload flow, with the one
piece that script lacks: the `_worker.js` form part on deployment create
(per the Pages deployments API spec, the worker travels as a multipart
file part named `_worker.js`, NOT as a static asset).

Locked to this project on purpose (Nov 29, 2026 lesson): PROJECT is always
vesper-cut and SITE_DIR is always this folder's site/ — no env overrides.

Run: ~/workspace/venvs/cfdeploy/bin/python deploy.py
"""
import base64, json, mimetypes, os, sys, time, urllib.request, urllib.error, uuid
import blake3

sys.path.insert(0, "/opt/muse/skills/custom-connector-setup/bin")
from dynamic_credentials import add_surrogate_to_request

ACCOUNT = "4acdd1876646650e0e0a832c61611bc0"
PROJECT = "vesper-cut"
BASE = "https://api.cloudflare.com/client/v4"
SITE_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "site")
WORKER = os.path.join(SITE_DIR, "_worker.js")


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
            if isinstance(value, tuple):  # (filename, bytes[, content-type])
                fname, data_bytes = value[0], value[1]
                ctype = value[2] if len(value) > 2 else "application/octet-stream"
                chunks.append(f"--{boundary}\r\nContent-Disposition: form-data; name=\"{name}\"; filename=\"{fname}\"\r\nContent-Type: {ctype}\r\n\r\n".encode())
                chunks.append(data_bytes)
                chunks.append(b"\r\n")
                continue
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
            if n == "_worker.js" or ".bak-" in n:
                continue  # the worker ships as a form part, never an asset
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
    for h in missing:
        batch.append(h)
        if len(batch) >= 25:
            flush(batch); batch = []
    if batch:
        flush(batch)
    api("POST", "/pages/assets/upsert-hashes", jwt=jwt, json_body={"hashes": hashes})
    print("assets ok", flush=True)

    worker_bytes = open(WORKER, "rb").read()
    manifest = {rel: h for rel, (h, _) in files.items()}
    form = [("manifest", json.dumps(manifest)),
            ("branch", "main"),
            ("_worker.js", ("_worker.js", worker_bytes, "application/javascript+module"))]
    dep = api("POST", f"/accounts/{ACCOUNT}/pages/projects/{PROJECT}/deployments", form=form)
    r = dep["result"]
    print("DEPLOYMENT:", json.dumps({"id": r.get("id"), "url": r.get("url"),
          "stage": (r.get("latest_stage") or {}).get("status"), "env": r.get("environment")}), flush=True)


if __name__ == "__main__":
    main()
