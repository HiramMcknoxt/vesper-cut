#!/bin/sh
# LEGACY / SUPERSEDED (Dec 17, 2026): the watcher design is retired — see README.md. Do not start.
# VESPER · the evening watch — start the Vesper Cut watcher (idempotent:
# watch.py holds a lock and refuses a second copy).
cd "$(dirname "$0")" || exit 1
if [ -f watcher.pid ] && kill -0 "$(cat watcher.pid)" 2>/dev/null; then
  echo "watcher already running (pid $(cat watcher.pid))"
  exit 0
fi
nohup "$HOME/workspace/venvs/vespercut/bin/python" watch.py >> watcher.log 2>&1 &
echo $! > watcher.pid
echo "watcher started (pid $!), log: watcher.log"
