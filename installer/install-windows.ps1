# =====================================================================
#  Sales Analysis - Windows installer  (started by Install-Windows.bat)
#
#  What it does, in order:
#    1. Turns on Windows' built-in virtual-machine support (WSL 2)
#       -> may need ONE restart; the installer then continues by itself
#    2. Downloads and installs Docker Desktop
#    3. Starts Docker, builds the app inside it, creates a Desktop icon
#    4. Starts the app in your browser
#  Safe to run again at any time: finished steps are skipped.
#
#  NOTE: this file contains plain ASCII only on purpose (older Windows
#  PowerShell misreads other characters).
# =====================================================================
param([switch]$Resume)

$ErrorActionPreference = 'Stop'
$ProgressPreference    = 'SilentlyContinue'
try { [Net.ServicePointManager]::SecurityProtocol = [Net.SecurityProtocolType]::Tls12 } catch { }

$ScriptPath = $MyInvocation.MyCommand.Path
$AppDir     = Split-Path -Parent (Split-Path -Parent $ScriptPath)
$DockerDir  = Join-Path $env:ProgramFiles 'Docker\Docker'
$DockerExe  = Join-Path $DockerDir 'Docker Desktop.exe'
$DockerBin  = Join-Path $DockerDir 'resources\bin'
$RunOnceKey = 'HKLM:\SOFTWARE\Microsoft\Windows\CurrentVersion\RunOnce'
$AppUrl     = 'http://localhost:6080/vnc.html?autoconnect=true&resize=scale&reconnect=true'
$ProbeUrl   = 'http://localhost:6080/vnc.html'

$Host.UI.RawUI.WindowTitle = 'Sales Analysis - Installer'

function Write-Step($msg) { Write-Host ''; Write-Host "==> $msg" -ForegroundColor Cyan }
function Write-Ok($msg)   { Write-Host "    [OK] $msg" -ForegroundColor Green }
function Write-Note($msg) { Write-Host "    $msg" }
function Write-Warn($msg) { Write-Host "    [!] $msg" -ForegroundColor Yellow }
function Wait-Enter($msg) { Write-Host ''; [void](Read-Host $msg) }

# ---------------------------------------------------------------------
# 0. Administrator rights (needed to turn on Windows features + install Docker)
# ---------------------------------------------------------------------
$identity  = [Security.Principal.WindowsIdentity]::GetCurrent()
$principal = New-Object Security.Principal.WindowsPrincipal($identity)
if (-not $principal.IsInRole([Security.Principal.WindowsBuiltInRole]::Administrator)) {
    Write-Host ''
    Write-Host 'Windows is about to ask for permission to make changes.'
    Write-Host 'Please click YES. A new window will open and continue the installation.'
    $argList = @('-NoProfile', '-ExecutionPolicy', 'Bypass', '-File', ('"' + $ScriptPath + '"'))
    if ($Resume) { $argList += '-Resume' }
    try {
        Start-Process -FilePath 'powershell.exe' -ArgumentList $argList -Verb RunAs
    } catch {
        Write-Host ''
        Write-Host 'Permission was not given, so nothing was installed.' -ForegroundColor Yellow
        Write-Host 'Please run the installer again and click YES when Windows asks.'
        Wait-Enter 'Press ENTER to close'
    }
    exit 0
}

# From here on we are running as administrator.
Set-Location -LiteralPath $AppDir
$LogDir = Join-Path $AppDir 'logs'
if (-not (Test-Path $LogDir)) { New-Item -ItemType Directory -Path $LogDir | Out-Null }
try { Start-Transcript -Path (Join-Path $LogDir 'install-windows.log') -Append | Out-Null } catch { }

# ---------------------------------------------------------------------
# helpers
# ---------------------------------------------------------------------
function Test-DockerReady {
    $old = $ErrorActionPreference
    $ErrorActionPreference = 'Continue'
    try {
        & docker info *> $null
        return ($LASTEXITCODE -eq 0)
    } catch {
        return $false
    } finally {
        $ErrorActionPreference = $old
    }
}

function Invoke-DockerCmd([string[]]$DockerArgs) {
    # Runs docker with its output shown on screen and returns the exit code. ("Continue" because docker prints
    # normal progress text on the error stream, which Windows PowerShell 5.1 would treat as a failure otherwise.)
    $old = $ErrorActionPreference
    $ErrorActionPreference = 'Continue'
    try {
        & docker @DockerArgs | Out-Host
        return $LASTEXITCODE
    } finally {
        $ErrorActionPreference = $old
    }
}

function Test-FeatureEnabled([string]$name) {
    try {
        return ((Get-WindowsOptionalFeature -Online -FeatureName $name).State -eq 'Enabled')
    } catch {
        return $false
    }
}

function Test-Internet {
    try {
        [void](Invoke-WebRequest -Uri 'https://desktop.docker.com/' -UseBasicParsing -TimeoutSec 20)
        return $true
    } catch {
        if ($_.Exception.Response) { return $true }   # got an answer, just not a 200
        return $false
    }
}

function Request-Restart([string]$why) {
    # After the restart Windows starts this installer again by itself (it asks for permission again).
    $cmd = 'powershell.exe -NoProfile -ExecutionPolicy Bypass -File "' + $ScriptPath + '" -Resume'
    New-ItemProperty -Path $RunOnceKey -Name 'SalesAnalysisInstaller' -Value $cmd -PropertyType String -Force | Out-Null
    Write-Host ''
    Write-Host '==========================================================' -ForegroundColor Yellow
    Write-Host '  YOUR COMPUTER NEEDS TO RESTART' -ForegroundColor Yellow
    Write-Host '==========================================================' -ForegroundColor Yellow
    Write-Host "  Reason: $why"
    Write-Host '  - Save any open work first.'
    Write-Host '  - After the restart and sign-in, this installer opens again by itself'
    Write-Host '    (click YES when Windows asks) and continues where it stopped.'
    Write-Host '  - If it does not appear, just double-click Install-Windows.bat again.'
    Wait-Enter 'Press ENTER to restart now'
    try { Stop-Transcript | Out-Null } catch { }
    Restart-Computer -Force
    exit 0
}

# ---------------------------------------------------------------------
# main
# ---------------------------------------------------------------------
try {
    Write-Host '=========================================================='
    Write-Host '   SALES ANALYSIS - installer for Windows'
    Write-Host '=========================================================='

    if (-not (Test-Path (Join-Path $AppDir 'docker-compose.yml'))) {
        throw 'Could not find the app files. Please extract (unzip) the whole folder first, then run the installer from inside it.'
    }

    # we finished a restart and nothing is left to do for the user to confirm
    if ($Resume) {
        Write-Host ''
        Write-Host 'Welcome back - continuing the installation.' -ForegroundColor Green
        Remove-ItemProperty -Path $RunOnceKey -Name 'SalesAnalysisInstaller' -ErrorAction SilentlyContinue
    } else {
        Write-Host ''
        Write-Host 'This will set up everything on this computer:'
        Write-Host '  1. Windows virtual-machine support (WSL 2) - built into Windows'
        Write-Host '  2. Docker Desktop - the program that runs the app in its own sealed'
        Write-Host '     virtual machine (nothing else like Python is installed on your PC)'
        Write-Host '  3. The Sales Analysis app itself, built inside Docker'
        Write-Host ''
        Write-Host 'It needs an internet connection, about 10 GB of free space and 20-40 minutes.'
        Write-Host 'Your computer may need to restart ONCE; the installer then continues by itself.'
        Write-Host ''
        Write-Host 'Docker Desktop is free for personal use, education, open-source projects and'
        Write-Host 'small businesses; larger companies need a paid Docker subscription. By continuing'
        Write-Host 'you accept the Docker Subscription Service Agreement (https://www.docker.com/legal/).'
        Wait-Enter 'Press ENTER to start (or close this window to cancel)'
    }

    # ---------------- checks
    Write-Step 'Checking this computer'
    $os = Get-CimInstance Win32_OperatingSystem
    $build = [int]$os.BuildNumber
    Write-Ok ("$($os.Caption) (build $build)")
    if (-not [Environment]::Is64BitOperatingSystem) {
        throw 'This needs a 64-bit version of Windows 10 or 11.'
    }
    if ($build -lt 19041) {
        throw 'This Windows version is too old. Please update to Windows 10 (version 22H2) or Windows 11 first: Settings > Update & Security > Windows Update.'
    }
    if ($os.ProductType -ne 1) {
        Write-Warn 'This looks like Windows Server. Docker Desktop is not supported there - the installation may fail.'
    }

    $drive = Get-PSDrive -Name ($env:SystemDrive.TrimEnd(':'))
    $freeGb = [math]::Round($drive.Free / 1GB)
    if ($freeGb -lt 15) {
        Write-Warn "Only about $freeGb GB free on drive $env:SystemDrive. About 15 GB is recommended - the installation may fail if the disk fills up."
    } else {
        Write-Ok "Free disk space: about $freeGb GB"
    }

    $virtOk = $true
    try {
        $cs = Get-CimInstance Win32_ComputerSystem
        if (-not $cs.HypervisorPresent) {
            $cpu = Get-CimInstance Win32_Processor | Select-Object -First 1
            $virtOk = [bool]$cpu.VirtualizationFirmwareEnabled
        }
    } catch { $virtOk = $true }
    if (-not $virtOk) {
        Write-Warn 'Hardware virtualization looks switched OFF in this computer''s BIOS/UEFI settings.'
        Write-Warn 'Docker cannot run without it. If the installation fails at the end, restart the computer,'
        Write-Warn 'open the BIOS/UEFI settings (usually F2, F10 or DEL at start-up) and turn on'
        Write-Warn '"Virtualization", "Intel VT-x" or "AMD-V" / "SVM Mode".'
    } else {
        Write-Ok 'Virtualization is available'
    }

    # right after a restart the network can take a moment to come up, so try a few times
    $online = Test-Internet
    for ($i = 0; $i -lt 6 -and -not $online; $i++) {
        Write-Note 'Waiting for the internet connection...'
        Start-Sleep -Seconds 5
        $online = Test-Internet
    }
    if (-not $online) {
        throw 'Cannot reach the internet (desktop.docker.com). Please check your connection and run the installer again.'
    }
    Write-Ok 'Internet connection works'

    # ---------------- 1. Windows virtual-machine support
    Write-Step 'Windows virtual-machine support (WSL 2)'
    $needRestart = $false
    $features = @('Microsoft-Windows-Subsystem-Linux', 'VirtualMachinePlatform')
    foreach ($f in $features) {
        if (Test-FeatureEnabled $f) {
            Write-Ok "$f is already on"
        } else {
            Write-Note "Turning on $f ..."
            & dism.exe /online /enable-feature "/featurename:$f" /all /norestart | Out-Null
            if ($LASTEXITCODE -eq 3010) {
                $needRestart = $true
            } elseif ($LASTEXITCODE -ne 0) {
                throw "Windows could not turn on '$f' (code $LASTEXITCODE). Please run Windows Update, restart, and try again."
            }
        }
    }
    if ($needRestart) {
        Request-Restart 'Windows needs to finish switching on its virtual-machine support.'
    }

    # Docker needs the Windows Server service (LanmanServer) set to Automatic
    try {
        Set-Service -Name LanmanServer -StartupType Automatic
        Start-Service -Name LanmanServer -ErrorAction SilentlyContinue
    } catch { }

    # Newer WSL version (Docker Desktop needs 2.1.5 or later). Failure here is not fatal.
    if (-not (Test-Path $DockerExe)) {
        Write-Note 'Updating the Windows Subsystem for Linux (a minute or two)...'
        try {
            $p = Start-Process -FilePath 'wsl.exe' -ArgumentList '--update' -Wait -PassThru -WindowStyle Hidden
            if ($p.ExitCode -ne 0) {
                $p = Start-Process -FilePath 'wsl.exe' -ArgumentList @('--update', '--web-download') -Wait -PassThru -WindowStyle Hidden
            }
        } catch { }
        try { Start-Process -FilePath 'wsl.exe' -ArgumentList @('--set-default-version', '2') -Wait -WindowStyle Hidden } catch { }
    }
    Write-Ok 'Virtual-machine support is ready'

    # ---------------- 2. Docker Desktop
    Write-Step 'Docker Desktop'
    if (Test-Path $DockerExe) {
        Write-Ok 'Already installed - skipping'
    } else {
        $cpuArch = (Get-CimInstance Win32_Processor | Select-Object -First 1).Architecture   # 9 = Intel/AMD, 12 = ARM
        if ($cpuArch -eq 12) {
            $url = 'https://desktop.docker.com/win/main/arm64/Docker%20Desktop%20Installer.exe'
            Write-Note 'ARM processor detected (Docker support for Windows on ARM is still early-access).'
        } else {
            $url = 'https://desktop.docker.com/win/main/amd64/Docker%20Desktop%20Installer.exe'
        }
        $installer = Join-Path $env:TEMP 'DockerDesktopInstaller.exe'

        Write-Note 'Downloading Docker Desktop (about 600 MB, please wait - there is no progress bar)...'
        $downloaded = $false
        for ($attempt = 1; $attempt -le 3 -and -not $downloaded; $attempt++) {
            try {
                if (Test-Path $installer) { Remove-Item $installer -Force }
                Invoke-WebRequest -Uri $url -OutFile $installer -UseBasicParsing
                if ((Get-Item $installer).Length -gt 100MB) { $downloaded = $true }
            } catch {
                Write-Warn "Download attempt $attempt failed: $($_.Exception.Message)"
                Start-Sleep -Seconds 5
            }
        }
        if (-not $downloaded) {
            throw 'Could not download Docker Desktop. Check your internet connection and run the installer again. (Or install Docker Desktop yourself from https://www.docker.com/products/docker-desktop/ and then run this installer again.)'
        }

        # only run it if it is really signed by Docker
        $sig = Get-AuthenticodeSignature -FilePath $installer
        if ($sig.Status -ne 'Valid' -or $sig.SignerCertificate.Subject -notmatch 'Docker') {
            throw 'The downloaded Docker file did not pass the safety check, so it was NOT run. Please install Docker Desktop yourself from https://www.docker.com/products/docker-desktop/ and then run this installer again.'
        }
        Write-Ok 'Download verified (signed by Docker Inc.)'

        Write-Note 'Installing Docker Desktop (3-10 minutes; the window may look frozen - please wait)...'
        $p = Start-Process -FilePath $installer -ArgumentList @('install', '--quiet', '--accept-license', '--backend=wsl-2') -Wait -PassThru
        Remove-Item $installer -Force -ErrorAction SilentlyContinue
        if ($p.ExitCode -eq 3010) {
            Request-Restart 'Docker Desktop finished installing and Windows needs to restart.'
        }
        if ($p.ExitCode -ne 0) {
            throw "The Docker Desktop installer stopped with code $($p.ExitCode). The Windows virtual-machine features may still need a restart: restart the computer and run this installer again."
        }
        if (-not (Test-Path $DockerExe)) {
            throw 'Docker Desktop did not install correctly. Please restart the computer and run this installer again.'
        }
        Write-Ok 'Docker Desktop installed'
    }

    # the docker command is not on this window's PATH yet
    if (Test-Path $DockerBin) { $env:Path = "$env:Path;$DockerBin" }

    # ---------------- 3. start Docker
    Write-Step 'Starting Docker (the first start can take several minutes)'
    if (Test-DockerReady) {
        Write-Ok 'Docker is already running'
    } else {
        # "explorer.exe <file>" opens it as the normal user rather than as administrator
        Start-Process -FilePath 'explorer.exe' -ArgumentList ('"' + $DockerExe + '"')
        $ready = $false
        $deadline = (Get-Date).AddMinutes(12)
        while ((Get-Date) -lt $deadline) {
            if (Test-DockerReady) { $ready = $true; break }
            Write-Host '.' -NoNewline
            Start-Sleep -Seconds 5
        }
        Write-Host ''
        if (-not $ready) {
            throw ('Docker did not finish starting. Open "Docker Desktop" from the Start menu, accept anything it asks, wait until it says it is running, then run this installer again. ' +
                   'If Docker shows a message about virtualization, restart the computer and switch on "Virtualization" in the BIOS/UEFI settings.')
        }
        Write-Ok 'Docker is running'
    }

    # ---------------- 4. build the app
    Write-Step 'Building the app inside Docker (first time: 5-15 minutes, please wait)'
    $code = Invoke-DockerCmd @('compose', 'build')
    if ($code -ne 0) {
        throw 'The build failed. The messages above say why. If it mentions the network, check your internet and run this installer again - it continues where it left off.'
    }
    Write-Ok 'App built'

    # ---------------- 5. desktop icon
    Write-Step 'Creating a Desktop icon'
    try {
        & powershell.exe -NoProfile -ExecutionPolicy Bypass -File (Join-Path $AppDir 'Create Desktop Shortcut.ps1') | Out-Null
        Write-Ok '"Sales Analysis" is now on your Desktop'
    } catch {
        Write-Warn 'Could not create the Desktop icon - use "Launch Sales Analysis.bat" in this folder instead.'
    }

    # ---------------- 6. start the app
    Write-Step 'Starting Sales Analysis'
    foreach ($d in 'data', 'exports', 'logs') {
        if (-not (Test-Path (Join-Path $AppDir $d))) { New-Item -ItemType Directory -Path (Join-Path $AppDir $d) | Out-Null }
    }
    $code = Invoke-DockerCmd @('compose', 'up', '-d')
    if ($code -ne 0) { throw 'The app did not start. See the messages above.' }

    $up = $false
    for ($i = 0; $i -lt 90 -and -not $up; $i++) {
        try { [void](Invoke-WebRequest -Uri $ProbeUrl -UseBasicParsing -TimeoutSec 3); $up = $true } catch { Start-Sleep -Seconds 1 }
    }
    if (-not $up) {
        [void](Invoke-DockerCmd @('compose', 'logs', '--tail', '40'))
        throw 'The app did not answer in time. See the log lines above.'
    }
    Start-Process -FilePath 'explorer.exe' -ArgumentList ('"' + $AppUrl + '"')
    Start-Process -FilePath 'explorer.exe' -ArgumentList ('"' + (Join-Path $AppDir 'data') + '"')

    Write-Host ''
    Write-Host '==========================================================' -ForegroundColor Green
    Write-Host '   ALL DONE!' -ForegroundColor Green
    Write-Host '==========================================================' -ForegroundColor Green
    Write-Host ' - The app is open in your browser.'
    Write-Host ' - Copy your Excel file into the "data" folder (it just opened), then click "Browse..." in the app.'
    Write-Host ' - Next time, double-click "Sales Analysis" on your Desktop.'
    Write-Host ' - Your results are saved in the "exports" folder.'
    Wait-Enter 'Press ENTER to close this window'
}
catch {
    Write-Host ''
    Write-Host '==========================================================' -ForegroundColor Red
    Write-Host '   SOMETHING WENT WRONG' -ForegroundColor Red
    Write-Host '==========================================================' -ForegroundColor Red
    Write-Host $_.Exception.Message -ForegroundColor Red
    Write-Host ''
    Write-Host "A detailed log was saved here: $(Join-Path $LogDir 'install-windows.log')"
    Write-Host 'You can simply run the installer again - it skips what is already done.'
    Wait-Enter 'Press ENTER to close this window'
    try { Stop-Transcript | Out-Null } catch { }
    exit 1
}
try { Stop-Transcript | Out-Null } catch { }
