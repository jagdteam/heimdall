#!/usr/bin/env bash
# Runs the server for the 72 h run and starts it again whenever it exits.
#
# The server ends on purpose on some errors (a refused password, a broker
# certificate that no longer checks out, another copy taking its session) and
# on any unexpected error on its worker thread. Unattended, that would leave
# it down until someone noticed. This loop starts it again 5 s later, and
# every line it prints goes to a log file, never to a terminal that can close
# (a closed terminal would itself crash the server with a broken pipe).
#
# The broker keeps every reading while the server is down, so a restart loses
# nothing; it only shows as a short gap in node state and acks.
#
# Usage, from the repo root, in Git Bash on Windows or a shell on macOS/Linux:
#   bash server/run-forever.sh            # runs in this terminal
#   nohup bash server/run-forever.sh &    # keeps running after it closes
# Stop it with Ctrl-C (or kill the loop's process), not by stopping the server.
#
# Log: server/logs/server-<start time>.log (gitignored). Each start and each
# exit, with its exit code, is a line there starting with "run-forever:", so
# every restart in the run has a time and a reason.
set -uo pipefail

cd "$(dirname "$0")" || exit 1

if [ -x .venv/Scripts/python.exe ]; then
  python=.venv/Scripts/python.exe   # Windows virtualenv
elif [ -x .venv/bin/python ]; then
  python=.venv/bin/python           # macOS and Linux virtualenv
else
  echo "run-forever: no virtualenv in server/.venv; see server/README.md, Set up" >&2
  exit 1
fi

mkdir -p logs
log="logs/server-$(date -u +%Y%m%dT%H%M%SZ).log"
echo "run-forever: logging to server/$log"

stamp() { date -u +%Y-%m-%dT%H:%M:%SZ; }

trap 'echo "run-forever: $(stamp) stopped by hand" >> "$log"; exit 0' INT TERM

starts=0
while true; do
  starts=$((starts + 1))
  echo "run-forever: $(stamp) start $starts" >> "$log"
  PYTHONUNBUFFERED=1 "$python" -m heimdall_server >> "$log" 2>&1 < /dev/null
  code=$?
  echo "run-forever: $(stamp) server exited with code $code; starting again in 5 s" >> "$log"
  sleep 5
done
