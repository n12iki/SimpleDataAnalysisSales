#!/bin/bash
# Shared helpers for the macOS / Linux scripts (launch.sh, stop.sh, Install-Mac.command, Install-Linux.sh).
# This file is "sourced" by them - it is not meant to be run on its own.
# Written for bash 3.2 (the version that ships with macOS).

# Where Docker's command-line program lives after installation (Mac: Docker Desktop, Linux: /usr/bin)
export PATH="$PATH:$HOME/.docker/bin:/usr/local/bin:/Applications/Docker.app/Contents/Resources/bin"

OS_NAME="$(uname -s)"
APP_URL="http://localhost:6080/vnc.html?autoconnect=true&resize=scale&reconnect=true"
PROBE_URL="http://localhost:6080/vnc.html"

# The docker command to use. On Linux, right after installation the user is not yet allowed to talk to
# Docker without a password, so ensure_docker_running may switch this to "sudo docker".
DOCKER=(docker)

# ---------------------------------------------------------------- messages
step() { printf '\n==> %s\n' "$*"; }
ok()   { printf '    [OK] %s\n' "$*"; }
note() { printf '    %s\n' "$*"; }
warn() { printf '    [!] %s\n' "$*"; }

pause_and_exit() {
    local code="${1:-1}"
    if [ -t 0 ]; then
        echo
        read -r -p "Press ENTER to close this window..." _
    fi
    exit "$code"
}

fail() {
    echo
    echo "ERROR: $*"
    pause_and_exit 1
}

# ---------------------------------------------------------------- docker
docker_cli_exists() { command -v docker >/dev/null 2>&1; }

# Mac: Docker Desktop may only create its "docker" command the first time it is started, so the app itself counts.
docker_installed() {
    docker_cli_exists && return 0
    [ "$OS_NAME" = "Darwin" ] && [ -d "/Applications/Docker.app" ]
}

# Make sure the Docker engine answers. Mac: starts Docker Desktop. Linux: starts the service and,
# if needed, falls back to "sudo docker". Returns 0 when Docker is usable, 1 otherwise.
ensure_docker_running() {
    DOCKER=(docker)

    if docker_cli_exists && docker info >/dev/null 2>&1; then
        return 0
    fi

    local i
    if [ "$OS_NAME" = "Darwin" ]; then
        [ -d "/Applications/Docker.app" ] || return 1
        echo "Starting Docker Desktop (this can take a minute or two)..."
        open -a Docker >/dev/null 2>&1 || return 1
        for i in $(seq 1 150); do
            if docker_cli_exists && docker info >/dev/null 2>&1; then return 0; fi
            sleep 2
        done
        return 1
    fi

    # Linux
    docker_cli_exists || return 1
    local out
    out="$(docker info 2>&1)"
    if echo "$out" | grep -qi "permission denied"; then
        # Docker is running, this user just is not in the "docker" group yet (needs a log out / in).
        DOCKER=(sudo docker)
        echo "Using administrator rights for Docker (you may be asked for your password)."
        "${DOCKER[@]}" info >/dev/null 2>&1
        return $?
    fi

    echo "Docker is not running. Starting it (you may be asked for your password)..."
    sudo systemctl start docker 2>/dev/null || sudo service docker start 2>/dev/null || true
    for i in $(seq 1 20); do
        docker info >/dev/null 2>&1 && return 0
        if sudo docker info >/dev/null 2>&1; then DOCKER=(sudo docker); return 0; fi
        sleep 1
    done
    return 1
}

# docker compose, with an extra settings file when Linux SELinux (Fedora/RHEL) would block the shared folders
compose() {
    local files=(-f docker-compose.yml)
    if [ "$OS_NAME" = "Linux" ] && command -v getenforce >/dev/null 2>&1 \
       && [ "$(getenforce 2>/dev/null)" = "Enforcing" ]; then
        files+=(-f installer/docker-compose.selinux.yml)
    fi
    "${DOCKER[@]}" compose "${files[@]}" "$@"
}

url_answers() {
    if command -v curl >/dev/null 2>&1; then
        curl -s -o /dev/null --max-time 3 "$PROBE_URL"
    elif command -v wget >/dev/null 2>&1; then
        wget -q -O /dev/null --timeout=3 "$PROBE_URL"
    else
        return 1
    fi
}

open_in_browser() {
    # NB: on Debian/Ubuntu "open" is an unrelated console tool, so only use it on a Mac
    if [ "$OS_NAME" = "Darwin" ] && command -v open >/dev/null 2>&1; then
        open "$1" >/dev/null 2>&1
    elif command -v xdg-open >/dev/null 2>&1; then
        (xdg-open "$1" >/dev/null 2>&1 &)
    else
        return 1
    fi
}

# Build (first time only; later runs are cached), start the app and open it in the browser.
# Must be run from the app folder.
start_app() {
    mkdir -p data exports logs
    echo "Building / starting the app. The first time takes a few minutes (it downloads its own tools)..."
    if ! compose up -d --build; then
        echo
        compose logs --tail 40
        return 1
    fi

    echo "Waiting for the app to be ready..."
    local i ready=0
    for i in $(seq 1 90); do
        if url_answers; then ready=1; break; fi
        # no curl/wget at all: just give it a moment
        if ! command -v curl >/dev/null 2>&1 && ! command -v wget >/dev/null 2>&1; then sleep 15; ready=1; break; fi
        sleep 1
    done
    if [ "$ready" != 1 ]; then
        compose logs --tail 40
        return 1
    fi

    if open_in_browser "$APP_URL"; then
        echo "The app is open in your browser."
    else
        echo "Open this address in your web browser:  $APP_URL"
    fi
    return 0
}
