#!/bin/bash
# =====================================================================
#  Sales Analysis - Linux installer
#  Installs Docker Engine (Linux runs containers natively, so no extra
#  virtual machine is needed), then builds and starts the app.
#  Safe to run again at any time.
#
#  How to run:  open a Terminal in this folder and type   ./Install-Linux.sh
#               (or right-click the file > "Run as a Program", on desktops that offer it)
# =====================================================================
cd "$(dirname "$0")" || exit 1
APP_DIR="$(pwd)"
# shellcheck source=installer/common.sh
. ./installer/common.sh

mkdir -p logs
LOG="$APP_DIR/logs/install-linux.log"
exec > >(tee -a "$LOG") 2>&1

echo "=========================================================="
echo "   SALES ANALYSIS - installer for Linux"
echo "=========================================================="

[ "$OS_NAME" = "Linux" ] || fail "This installer is for Linux. On a Mac use Install-Mac.command, on Windows use Install-Windows.bat."
[ -f "$APP_DIR/docker-compose.yml" ] || fail "Could not find the app files. Please unzip the whole folder first, then run this again from inside it."

# ---------------------------------------------------------------- who are we / sudo
if [ "$(id -u)" -eq 0 ]; then
    SUDO=""
    TARGET_USER="${SUDO_USER:-}"
else
    command -v sudo >/dev/null 2>&1 || fail "The 'sudo' command is missing. Log in as an administrator (or run:  su -  ) and run this installer from there."
    SUDO="sudo"
    TARGET_USER="$(id -un)"
fi

# Detect the package manager (used only to fetch curl if it is missing)
if   command -v apt-get >/dev/null 2>&1; then PKG="apt"
elif command -v dnf     >/dev/null 2>&1; then PKG="dnf"
elif command -v yum     >/dev/null 2>&1; then PKG="yum"
elif command -v zypper  >/dev/null 2>&1; then PKG="zypper"
elif command -v pacman  >/dev/null 2>&1; then PKG="pacman"
else PKG=""
fi

DISTRO="unknown"
if [ -r /etc/os-release ]; then
    DISTRO="$(. /etc/os-release; echo "${PRETTY_NAME:-${NAME:-unknown}}")"
fi

# ---------------------------------------------------------------- what this will do
echo
echo "This will set up everything on this computer ($DISTRO):"
echo "  1. Docker (the program that runs the app in its own sealed container -"
echo "     nothing else like Python is installed on your computer)"
echo "  2. The Sales Analysis app itself (built inside Docker)"
echo
echo "It needs an internet connection, about 5 GB of free space and 10-20 minutes."
echo "You may be asked for your password (nothing shows on screen while you type it - that is normal)."
echo
read -r -p "Press ENTER to start (or press Ctrl+C to cancel)... " _

# ---------------------------------------------------------------- checks
step "Checking this computer"
ARCH="$(uname -m)"
case "$ARCH" in
    x86_64|amd64|aarch64|arm64) ok "Processor type: $ARCH" ;;
    *) fail "Unsupported processor type '$ARCH'. Docker needs a 64-bit Intel/AMD or ARM computer." ;;
esac

FREE_GB=$(( $(df -k "$HOME" | awk 'NR==2 {print $4}') / 1024 / 1024 ))
if [ "$FREE_GB" -lt 10 ]; then
    warn "Only about ${FREE_GB} GB free. About 10 GB is recommended - the installation may fail if the disk fills up."
else
    ok "Free disk space: about ${FREE_GB} GB"
fi

# ---------------------------------------------------------------- a download tool
if ! command -v curl >/dev/null 2>&1 && ! command -v wget >/dev/null 2>&1; then
    step "Installing curl (needed to download Docker)"
    case "$PKG" in
        apt)    $SUDO apt-get update -y && $SUDO apt-get install -y curl ca-certificates ;;
        dnf)    $SUDO dnf install -y curl ca-certificates ;;
        yum)    $SUDO yum install -y curl ca-certificates ;;
        zypper) $SUDO zypper --non-interactive install curl ca-certificates ;;
        pacman) $SUDO pacman -Sy --noconfirm curl ca-certificates ;;
        *)      fail "Neither curl nor wget is installed and I could not install one. Please install 'curl' and run this again." ;;
    esac
fi

fetch() { # fetch <url> <file>
    if command -v curl >/dev/null 2>&1; then curl -fsSL --retry 3 -o "$2" "$1"; else wget -q -O "$2" "$1"; fi
}

PROBE_FILE="$(mktemp)"
fetch https://get.docker.com "$PROBE_FILE" \
    || fail "Cannot reach the internet (get.docker.com). Please check your connection and run this again."
rm -f "$PROBE_FILE"
ok "Internet connection works"

# ---------------------------------------------------------------- Docker Engine
step "Docker"
if docker_cli_exists && docker compose version >/dev/null 2>&1; then
    ok "Already installed - skipping"
else
    echo "Installing Docker (this takes a few minutes)..."
    SCRIPT_FILE="$(mktemp)"
    if ! fetch https://get.docker.com "$SCRIPT_FILE"; then
        fail "Could not download Docker's official installer (get.docker.com). Check your internet and run this again."
    fi
    if ! $SUDO sh "$SCRIPT_FILE"; then
        # Docker's script does not cover every distribution (for example Arch Linux): try the distro's own packages
        if [ "$PKG" = "pacman" ]; then
            echo "Trying the Arch Linux packages instead..."
            $SUDO pacman -Sy --noconfirm docker docker-compose docker-buildx || fail "Docker could not be installed. See the messages above."
        else
            fail "Docker could not be installed automatically on this Linux version. See the messages above, or install Docker following https://docs.docker.com/engine/install/ and then run this installer again."
        fi
    fi
    rm -f "$SCRIPT_FILE"
    docker_cli_exists || fail "Docker installation finished but the 'docker' command is still missing."
    ok "Docker installed"
fi

# make sure it starts now and at every boot
if command -v systemctl >/dev/null 2>&1; then
    $SUDO systemctl enable --now docker >/dev/null 2>&1 || $SUDO service docker start >/dev/null 2>&1 || true
else
    $SUDO service docker start >/dev/null 2>&1 || true
fi

# let this user run Docker without typing a password every time (takes effect after the next log out / log in)
if [ -n "$TARGET_USER" ] && [ "$TARGET_USER" != "root" ]; then
    if ! id -nG "$TARGET_USER" | tr ' ' '\n' | grep -qx docker; then
        $SUDO usermod -aG docker "$TARGET_USER" \
            && ok "Added '$TARGET_USER' to the docker group (takes effect after you next log out and in)"
    fi
fi

step "Checking that Docker works"
ensure_docker_running || fail "Docker is installed but is not answering. Try:  sudo systemctl start docker   then run this installer again."
docker_ver="$("${DOCKER[@]}" --version 2>/dev/null)"
ok "${docker_ver:-Docker is running}"
"${DOCKER[@]}" compose version >/dev/null 2>&1 || fail "Docker is missing its 'compose' part. Install the 'docker-compose-plugin' package for your system and run this again."

# ---------------------------------------------------------------- build the app
step "Building the app inside Docker (first time: 5-15 minutes, please wait)"
if ! compose build; then
    fail "The build failed. The messages above say why. If it mentions the network, check your internet and run this installer again - it continues where it left off."
fi
ok "App built"

# ---------------------------------------------------------------- launcher shortcut (best effort)
step "Creating a launcher icon"
DESKTOP_FILE_CONTENT="[Desktop Entry]
Type=Application
Name=Sales Analysis
Comment=Start the Sales & Inventory Analysis app
Exec=\"$APP_DIR/launch.sh\"
Path=$APP_DIR
Terminal=true
Categories=Office;Finance;
"
ICON_PNG="$APP_DIR/installer/sales-analysis.png"
[ -f "$ICON_PNG" ] && DESKTOP_FILE_CONTENT="${DESKTOP_FILE_CONTENT}Icon=$ICON_PNG
"
MADE=""
for DIR in "$HOME/.local/share/applications" "$(xdg-user-dir DESKTOP 2>/dev/null)" "$HOME/Desktop"; do
    [ -n "$DIR" ] && [ -d "$DIR" ] || [ "$DIR" = "$HOME/.local/share/applications" ] || continue
    mkdir -p "$DIR" 2>/dev/null
    if printf '%s' "$DESKTOP_FILE_CONTENT" > "$DIR/sales-analysis.desktop" 2>/dev/null; then
        chmod +x "$DIR/sales-analysis.desktop" 2>/dev/null
        command -v gio >/dev/null 2>&1 && gio set "$DIR/sales-analysis.desktop" metadata::trusted true >/dev/null 2>&1
        MADE="$MADE $DIR"
    fi
done
if [ -n "$MADE" ]; then
    ok "\"Sales Analysis\" is in your applications menu and on your Desktop (if you have one)"
    note "(If the Desktop icon shows a warning: right-click it and choose 'Allow Launching'.)"
else
    warn "Could not create an icon - just run ./launch.sh in this folder instead."
fi

# ---------------------------------------------------------------- go
step "Starting Sales Analysis"
start_app || fail "The app did not start (see the last log lines above)."

echo
echo "=========================================================="
echo "   ALL DONE!"
echo "=========================================================="
echo " - The app is open in your browser."
echo " - Put your Excel file in the 'data' folder:"
echo "     $APP_DIR/data"
echo "   then click 'Browse...' in the app."
echo " - Next time start it from your applications menu ('Sales Analysis') or with ./launch.sh"
echo " - Your results are saved in the 'exports' folder."
if [ "${DOCKER[0]}" = "sudo" ]; then
    echo
    echo " Tip: log out and log back in once, and Docker will no longer ask for your password."
fi
echo
pause_and_exit 0
