#!/bin/bash
# macOS / Linux:  ./stop.sh      (Mac: double-click "Stop Sales Analysis.command")
cd "$(dirname "$0")" || exit 1
# shellcheck source=installer/common.sh
. ./installer/common.sh

docker_installed || fail "Docker is not installed, so there is nothing to stop."
ensure_docker_running || { echo "Docker is not running, so the app is already stopped."; exit 0; }
compose down
echo "The app is stopped."
exit 0
