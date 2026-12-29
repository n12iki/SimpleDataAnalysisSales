#!/bin/bash
# =====================================================================
#  Sales Analysis - Mac installer     (double-click me)
#  Installs Docker Desktop (it brings its own small virtual machine),
#  then builds and starts the app. Safe to run again at any time.
# =====================================================================
cd "$(dirname "$0")" || exit 1
APP_DIR="$(pwd)"
# shellcheck source=installer/common.sh
. ./installer/common.sh

mkdir -p logs
LOG="$APP_DIR/logs/install-mac.log"
exec > >(tee -a "$LOG") 2>&1

clear 2>/dev/null
echo "=========================================================="
echo "   SALES ANALYSIS - installer for Mac"
echo "=========================================================="

[ "$OS_NAME" = "Darwin" ] || fail "This installer is for Mac. On Linux use Install-Linux.sh, on Windows use Install-Windows.bat."
[ -f "$APP_DIR/docker-compose.yml" ] || fail "Could not find the app files. Please unzip the whole folder first, then run this again from inside it."

# ---------------------------------------------------------------- what this will do
echo
echo "This will set up everything on this Mac:"
echo "  1. Docker Desktop (the program that runs the app in its own sealed"
echo "     virtual machine - nothing else like Python is installed on your Mac)"
echo "  2. The Sales Analysis app itself (built inside Docker)"
echo
echo "It needs an internet connection, about 5 GB of free space and 10-25 minutes."
echo "Your Mac will ask for your password once. When you type it, NOTHING appears"
echo "on screen - that is normal. Just type it and press ENTER."
echo
echo "Docker Desktop is free for personal use, education, open-source projects and"
echo "small businesses; larger companies need a paid Docker subscription. By continuing"
echo "you accept the Docker Subscription Service Agreement (https://www.docker.com/legal/)."
echo
read -r -p "Press ENTER to start (or close this window to cancel)... " _

# ---------------------------------------------------------------- checks
step "Checking this Mac"
MACOS_VER="$(sw_vers -productVersion 2>/dev/null)"
MACOS_MAJOR="${MACOS_VER%%.*}"
ok "macOS $MACOS_VER"
if [ -n "$MACOS_MAJOR" ] && [ "$MACOS_MAJOR" -lt 14 ] 2>/dev/null; then
    warn "This macOS version is quite old. Docker Desktop only supports the newest three macOS versions;"
    warn "if the installation fails, please update macOS first (Apple menu > System Settings > General > Software Update)."
fi

if [ "$(sysctl -n hw.optional.arm64 2>/dev/null)" = "1" ]; then
    DMG_URL="https://desktop.docker.com/mac/main/arm64/Docker.dmg"
    ok "Apple silicon Mac (M1/M2/M3/M4...)"
else
    DMG_URL="https://desktop.docker.com/mac/main/amd64/Docker.dmg"
    ok "Intel Mac"
fi

FREE_GB=$(( $(df -k "$HOME" | awk 'NR==2 {print $4}') / 1024 / 1024 ))
if [ "$FREE_GB" -lt 10 ]; then
    warn "Only about ${FREE_GB} GB free. About 10 GB is recommended - the installation may fail if the disk fills up."
else
    ok "Free disk space: about ${FREE_GB} GB"
fi

curl -fsSI --max-time 20 https://desktop.docker.com >/dev/null 2>&1 \
    || fail "Cannot reach the internet (desktop.docker.com). Please check your connection and run this again."
ok "Internet connection works"

# ---------------------------------------------------------------- Docker Desktop
if [ -d "/Applications/Docker.app" ]; then
    step "Docker Desktop"
    ok "Already installed - skipping"
else
    step "Downloading Docker Desktop (about 600 MB)"
    TMP_DIR="$(mktemp -d)"
    DMG="$TMP_DIR/Docker.dmg"
    curl -fL --retry 3 --progress-bar -o "$DMG" "$DMG_URL" \
        || fail "The download failed. Please check your internet connection and run this again."

    step "Installing Docker Desktop (your password is needed now)"
    sudo -v || fail "The password was not accepted, so nothing was installed. Please run this again."
    MNT="$TMP_DIR/mnt"
    mkdir -p "$MNT"
    sudo hdiutil attach "$DMG" -nobrowse -readonly -quiet -mountpoint "$MNT" \
        || fail "Could not open the Docker installer file."
    sudo "$MNT/Docker.app/Contents/MacOS/install" --accept-license --user="$USER"
    INSTALL_CODE=$?
    sudo hdiutil detach "$MNT" -quiet >/dev/null 2>&1
    rm -rf "$TMP_DIR"
    [ "$INSTALL_CODE" -eq 0 ] || fail "The Docker Desktop installation failed (code $INSTALL_CODE). See the messages above."
    ok "Docker Desktop installed"
fi

# ---------------------------------------------------------------- start Docker
step "Starting Docker Desktop (the first start can take a few minutes)"
if ! ensure_docker_running; then
    fail "Docker Desktop did not finish starting. Open the Docker app from your Applications folder, accept any message it shows, wait until it says it is running, then double-click this installer again."
fi
ok "Docker is running"

# ---------------------------------------------------------------- build the app
step "Building the app inside Docker (first time: 5-15 minutes, please wait)"
if ! compose build; then
    fail "The build failed. The messages above say why. If it mentions the network, check your internet and run this installer again - it continues where it left off."
fi
ok "App built"

# ---------------------------------------------------------------- desktop shortcut
step "Creating a Desktop shortcut"
SHORTCUT="$HOME/Desktop/Sales Analysis.command"
if {
    printf '#!/bin/bash\n'
    printf 'cd %q && exec ./launch.sh\n' "$APP_DIR"
} > "$SHORTCUT" 2>/dev/null && chmod +x "$SHORTCUT" 2>/dev/null; then
    ok "\"Sales Analysis\" is now on your Desktop"
else
    warn "Could not create the Desktop shortcut - use \"Launch Sales Analysis.command\" in this folder instead."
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
echo " - Next time, double-click 'Sales Analysis' on your Desktop."
echo " - Your results are saved in the 'exports' folder."
echo
open "$APP_DIR/data" >/dev/null 2>&1
pause_and_exit 0
