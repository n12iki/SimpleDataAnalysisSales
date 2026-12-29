#!/bin/bash
# macOS / Linux launcher:  ./launch.sh      (Mac: double-click "Launch Sales Analysis.command")
# Starts Docker if needed, starts the app, opens it in your browser.
cd "$(dirname "$0")" || exit 1
# shellcheck source=installer/common.sh
. ./installer/common.sh

docker_installed || fail "Docker is not installed yet. Please run the installer first (Install-Mac.command on a Mac, Install-Linux.sh on Linux)."
ensure_docker_running || fail "Docker did not start. Mac: open the Docker app and wait for the whale icon to stop moving. Linux: run  sudo systemctl start docker  - then try again."
start_app || fail "Something went wrong while starting the app (see the last log lines above)."

echo
echo "You can close this window. Closing the dashboard (inside the browser) stops the app."
exit 0
