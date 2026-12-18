#!/usr/bin/env python3
#  ___
# (o o)   VESPER · the evening watch
# (   )   Vesper Cut inbox refresh, for Corey Spangler — Cabot, Arkansas
#  ^^^
"""Refresh the Vesper Cut inbox index.

The personal Vesper Cut page cannot hold Corey's Google credentials, so it
cannot list his Drive itself. Instead Vesper (who HAS the Drive connector)
publishes a small index of the "Vesper Cut Inbox" folder as a JSON file in
the "Vesper Cut System" Drive folder, shared anyone-with-the-link. The
gated page's worker fetches that index server-side and shows Corey his own
files as the picker. The index holds names, ids, types and sizes only.

Run whenever Corey adds files to the Inbox and wants them on the page:
    ~/workspace/venvs/vespercut/bin/python refresh_inbox.py

AGPLv3 — see LICENSE in this folder.
"""
import json, os, subprocess, sys
from datetime import datetime, timezone

HERE = os.path.dirname(os.path.abspath(__file__))
CONFIG = os.path.join(HERE, "drive_config.json")
GWS = "/opt/hatch/bin/hatch_gws_cli"


def gws(*args):
    r = subprocess.run([GWS, "drive", *args], capture_output=True, text=True)
    if r.returncode != 0:
        raise RuntimeError(f"gws {' '.join(args[:3])} failed: {r.stderr[-300:]}")
    return json.loads(r.stdout)


def main():
    cfg = json.load(open(CONFIG))
    inbox = cfg["inbox_folder"]
    q = f"'{inbox}' in parents and trashed = false"
    res = gws("files", "list", "--params", json.dumps({
        "q": q,
        "fields": "files(id,name,mimeType,size,modifiedTime)",
        "orderBy": "name",
        "pageSize": 1000,
    }))
    files = []
    for f in res.get("files", []):
        mt = f.get("mimeType", "")
        kind = "video" if mt.startswith("video/") else \
               "audio" if mt.startswith("audio/") else "other"
        files.append({
            "id": f["id"], "name": f["name"], "mimeType": mt,
            "size": int(f.get("size", 0)), "kind": kind,
            "modified": f.get("modifiedTime", ""),
        })
    index = {
        "updated": datetime.now(timezone.utc).isoformat(),
        "folder": inbox,
        "files": files,
    }
    tmp = "/tmp/vesper-cut-inbox.json"
    with open(tmp, "w") as fh:
        json.dump(index, fh, indent=2)

    if cfg.get("index_file_id"):
        # Replace the index content in place so the file ID (and therefore
        # the worker's fetch URL) never changes.
        gws("files", "update", "--params",
            json.dumps({"fileId": cfg["index_file_id"]}),
            "--upload", tmp)
        print(f"index updated in place: {cfg['index_file_id']}")
    else:
        up = gws("+upload", tmp, "--parent", cfg["system_folder"],
                 "--name", "vesper-cut-inbox.json")
        fid = up["id"]
        gws("permissions", "create", "--params", json.dumps({"fileId": fid}),
            "--json", json.dumps({"role": "reader", "type": "anyone"}))
        cfg["index_file_id"] = fid
        with open(CONFIG, "w") as fh:
            json.dump(cfg, fh, indent=2)
        print(f"index created + shared: {fid} (saved to drive_config.json)")
    print(f"{len(files)} file(s) indexed")
    return 0


if __name__ == "__main__":
    sys.exit(main())
