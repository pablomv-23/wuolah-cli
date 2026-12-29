[CmdletBinding()]
param(
    [switch]$Yes,
    [switch]$InstallDeps,
    [switch]$NoDeps,
    [switch]$Shell,
    [switch]$NoShell,
    [switch]$Uninstall,
    [switch]$Help
)

$ErrorActionPreference = "Stop"

$ScriptDir = Split-Path -Parent $MyInvocation.MyCommand.Path
$LocalBase = if ($env:LOCALAPPDATA) { $env:LOCALAPPDATA } else { Join-Path $HOME "AppData\Local" }
$InstallRoot = Join-Path $LocalBase "wuolah"
$AppDir = Join-Path $InstallRoot "app"
$BinDir = Join-Path $InstallRoot "bin"
$VenvDir = Join-Path $InstallRoot "venv"
$StateDir = Join-Path $InstallRoot "state"
$CleanerDir = Join-Path $AppDir "cleaner"
$PkgDir = Join-Path $AppDir "wuolah_cli"

$MarkerStart = "# >>> wuolah-cli >>>"
$MarkerEnd = "# <<< wuolah-cli <<<"

function Show-Usage {
    @'
Usage: .\install.ps1 [options]

Options:
  -Yes           Accept dependency installation and shell shortcuts automatically
  -InstallDeps   Install missing dependencies via winget without prompting
  -NoDeps        Skip winget package installation
  -Shell         Create quick wp and wi shortcuts (CMD + PowerShell profile) without prompting
  -NoShell       Do not create wp/wi helpers or modify PowerShell $PROFILE
  -Uninstall     Remove wuolah installation, PATH entry and shell shortcuts
  -Help          Show this help message
'@ | Write-Host
}

if ($Help) {
    Show-Usage
    exit 0
}

function Confirm-Action {
    param([string]$Prompt)
    if ($Yes) { return $true }
    if ([Console]::IsInputRedirected) { return $false }
    $resp = Read-Host "$Prompt [Y/n]"
    return ($resp -eq "" -or $resp -match '^(y|yes|s|si)$')
}

function Refresh-SessionPath {
    $machinePath = [Environment]::GetEnvironmentVariable("Path", "Machine")
    $userPath = [Environment]::GetEnvironmentVariable("Path", "User")
    $parts = @()
    if ($machinePath) { $parts += $machinePath }
    if ($userPath) { $parts += $userPath }
    if ($parts.Count -gt 0) {
        $env:Path = ($parts -join ";")
    }
}

function Strip-MarkerBlock {
    param([string]$FilePath)
    if (-not $FilePath -or -not (Test-Path $FilePath)) { return }
    $lines = @(Get-Content -Path $FilePath -Encoding UTF8 -ErrorAction SilentlyContinue)
    if (-not ($lines -contains $MarkerStart)) { return }
    $out = New-Object System.Collections.Generic.List[string]
    $skip = $false
    foreach ($line in $lines) {
        if ($line -eq $MarkerStart) { $skip = $true; continue }
        if ($line -eq $MarkerEnd) { $skip = $false; continue }
        if (-not $skip) { $out.Add($line) }
    }
    Set-Content -Path $FilePath -Value $out -Encoding UTF8
    Write-Host "[OK] Removed wuolah-cli block from $FilePath"
}

function Remove-UserPathEntry {
    param([string]$Entry)
    $current = [Environment]::GetEnvironmentVariable("Path", "User")
    if (-not $current) { return }
    $normTarget = $Entry.TrimEnd('\').ToLowerInvariant()
    $filtered = $current -split ";" | Where-Object {
        $_.Trim() -ne "" -and $_.Trim().TrimEnd('\').ToLowerInvariant() -ne $normTarget
    }
    $newVal = $filtered -join ";"
    if ($newVal -ne $current) {
        [Environment]::SetEnvironmentVariable("Path", $newVal, "User")
        Write-Host "[OK] Removed $Entry from User PATH"
    }
}

function Add-UserPathEntry {
    param([string]$Entry)
    $current = [Environment]::GetEnvironmentVariable("Path", "User")
    $items = @()
    if ($current) {
        $items = $current -split ";" | Where-Object { $_.Trim() -ne "" }
    }
    $normTarget = $Entry.TrimEnd('\').ToLowerInvariant()
    foreach ($item in $items) {
        if ($item.Trim().TrimEnd('\').ToLowerInvariant() -eq $normTarget) {
            return
        }
    }
    $updated = if ($items.Count -gt 0) { ($items + $Entry) -join ";" } else { $Entry }
    [Environment]::SetEnvironmentVariable("Path", $updated, "User")
    Write-Host "[OK] Added $Entry to User PATH"
}

function Invoke-Uninstall {
    Remove-Item -Path (Join-Path $BinDir "wuolah.cmd") -Force -ErrorAction SilentlyContinue
    Remove-Item -Path (Join-Path $BinDir "wp.cmd") -Force -ErrorAction SilentlyContinue
    Remove-Item -Path (Join-Path $BinDir "wi.cmd") -Force -ErrorAction SilentlyContinue
    if ((Test-Path $BinDir) -and ((Get-ChildItem -Force $BinDir | Measure-Object).Count -eq 0)) {
        Remove-Item -Path $BinDir -Force -ErrorAction SilentlyContinue
    }
    Remove-Item -Path $AppDir -Recurse -Force -ErrorAction SilentlyContinue
    Remove-Item -Path $VenvDir -Recurse -Force -ErrorAction SilentlyContinue
    Remove-UserPathEntry -Entry $BinDir
    Strip-MarkerBlock -FilePath $PROFILE
    if ((Test-Path $InstallRoot) -and ((Get-ChildItem -Force $InstallRoot | Measure-Object).Count -eq 0)) {
        Remove-Item -Path $InstallRoot -Force -ErrorAction SilentlyContinue
    }
    Write-Host "[OK] Uninstalled wuolah from $InstallRoot"
    if (Test-Path $StateDir) {
        Write-Host "[i] Tokens and history kept in $StateDir (delete manually if desired)."
    }
    exit 0
}

if ($Uninstall) {
    Invoke-Uninstall
}

function Invoke-QuietCheck {
    param([string]$Exe, [string[]]$CmdArgs)
    $prev = $ErrorActionPreference
    $ErrorActionPreference = "Continue"
    try {
        & $Exe @CmdArgs *> $null
        return ($LASTEXITCODE -eq 0)
    } catch {
        return $false
    } finally {
        $ErrorActionPreference = $prev
    }
}

function Invoke-Native {
    param([string]$Exe, [string[]]$CmdArgs)
    $prev = $ErrorActionPreference
    $ErrorActionPreference = "Continue"
    try {
        & $Exe @CmdArgs
        return $LASTEXITCODE
    } finally {
        $ErrorActionPreference = $prev
    }
}

function Test-RealPython {
    param([string]$Exe, [string[]]$PrefixArgs = @())
    if (-not $Exe -or $Exe -like "*\WindowsApps\*") { return $false }
    $allArgs = $PrefixArgs + @("-c", "import sys; raise SystemExit(0 if sys.version_info >= (3, 9) else 1)")
    return (Invoke-QuietCheck -Exe $Exe -CmdArgs $allArgs)
}

function Find-PythonInvocation {
    foreach ($pair in @(
        @{ Exe = "python"; Prefix = @() },
        @{ Exe = "python3"; Prefix = @() },
        @{ Exe = "py"; Prefix = @("-3") }
    )) {
        $cmd = Get-Command $pair.Exe -ErrorAction SilentlyContinue
        if ($cmd -and (Test-RealPython -Exe $cmd.Source -PrefixArgs $pair.Prefix)) {
            return @{ Exe = $cmd.Source; Prefix = $pair.Prefix }
        }
    }

    $candidates = @()
    $candidates += Get-ChildItem -Path (Join-Path $LocalBase "Programs\Python\Python3*\python.exe") -ErrorAction SilentlyContinue
    if ($env:ProgramFiles) {
        $candidates += Get-ChildItem -Path (Join-Path $env:ProgramFiles "Python3*\python.exe") -ErrorAction SilentlyContinue
    }
    $candidates += Get-Item -Path (Join-Path $HOME "scoop\shims\python.exe") -ErrorAction SilentlyContinue
    if ($env:ChocolateyInstall) {
        $candidates += Get-Item -Path (Join-Path $env:ChocolateyInstall "bin\python.exe") -ErrorAction SilentlyContinue
    }
    foreach ($cand in ($candidates | Sort-Object FullName -Descending)) {
        if (Test-RealPython -Exe $cand.FullName) {
            return @{ Exe = $cand.FullName; Prefix = @() }
        }
    }
    return $null
}

function Find-NodeBinary {
    foreach ($name in @("node", "nodejs")) {
        $cmd = Get-Command $name -ErrorAction SilentlyContinue
        if ($cmd) { return $cmd.Source }
    }
    $staticPaths = @(
        (Join-Path $LocalBase "Programs\nodejs\node.exe"),
        (Join-Path $LocalBase "Volta\bin\node.exe"),
        (Join-Path $HOME "scoop\shims\node.exe")
    )
    if ($env:ProgramFiles) {
        $staticPaths += Join-Path $env:ProgramFiles "nodejs\node.exe"
    }
    if (${env:ProgramFiles(x86)}) {
        $staticPaths += Join-Path ${env:ProgramFiles(x86)} "nodejs\node.exe"
    }
    if ($env:ChocolateyInstall) {
        $staticPaths += Join-Path $env:ChocolateyInstall "bin\node.exe"
    }
    foreach ($path in $staticPaths) {
        if ($path -and (Test-Path $path -PathType Leaf)) { return $path }
    }
    return $null
}

function Find-QpdfBinary {
    $cmd = Get-Command "qpdf" -ErrorAction SilentlyContinue
    if ($cmd) { return $cmd.Source }
    $staticPaths = @(
        (Join-Path $HOME "scoop\shims\qpdf.exe"),
        "C:\ProgramData\chocolatey\bin\qpdf.exe",
        "C:\msys64\ucrt64\bin\qpdf.exe",
        "C:\msys64\mingw64\bin\qpdf.exe"
    )
    if ($env:ChocolateyInstall) {
        $staticPaths += Join-Path $env:ChocolateyInstall "bin\qpdf.exe"
    }
    foreach ($path in $staticPaths) {
        if ($path -and (Test-Path $path -PathType Leaf)) { return $path }
    }
    $globs = @()
    if ($env:ProgramFiles) {
        $globs += Get-ChildItem -Path (Join-Path $env:ProgramFiles "qpdf*\bin\qpdf.exe") -ErrorAction SilentlyContinue
    }
    if (${env:ProgramFiles(x86)}) {
        $globs += Get-ChildItem -Path (Join-Path ${env:ProgramFiles(x86)} "qpdf*\bin\qpdf.exe") -ErrorAction SilentlyContinue
    }
    $winGetPkgs = Join-Path $LocalBase "Microsoft\WinGet\Packages"
    if (Test-Path $winGetPkgs) {
        $globs += Get-ChildItem -Path $winGetPkgs -Filter "qpdf.exe" -Recurse -ErrorAction SilentlyContinue
    }
    if ($globs.Count -gt 0) {
        return ($globs | Sort-Object FullName -Descending | Select-Object -First 1).FullName
    }
    return $null
}

function Ensure-RepoFiles {
    $required = @(
        (Join-Path $ScriptDir "wuolah_cli\__init__.py"),
        (Join-Path $ScriptDir "wuolah_cli\__main__.py"),
        (Join-Path $ScriptDir "wuolah_cli\cli.py"),
        (Join-Path $ScriptDir "cleaner\clean.mjs"),
        (Join-Path $ScriptDir "cleaner\package.json"),
        (Join-Path $ScriptDir "cleaner\gulagcleaner_wasm.js"),
        (Join-Path $ScriptDir "cleaner\gulagcleaner_wasm_bg.wasm")
    )
    foreach ($item in $required) {
        if (-not (Test-Path $item -PathType Leaf)) {
            throw "Missing required repository file: $item"
        }
    }
}

function Install-MissingDeps {
    $missing = New-Object System.Collections.Generic.List[hashtable]
    if (-not (Find-PythonInvocation)) {
        $missing.Add(@{ Label = "Python 3.12"; WingetId = "Python.Python.3.12" })
    }
    if (-not (Find-NodeBinary)) {
        $missing.Add(@{ Label = "Node.js LTS"; WingetId = "OpenJS.NodeJS.LTS" })
    }
    if (-not (Find-QpdfBinary)) {
        $missing.Add(@{ Label = "qpdf"; WingetId = "QPDF.QPDF" })
    }
    if ($missing.Count -eq 0) { return }

    $labels = ($missing | ForEach-Object { $_.Label }) -join ", "
    Write-Host "[*] Missing recommended/required tools: $labels"

    if ($NoDeps) { return }

    $winget = Get-Command "winget" -ErrorAction SilentlyContinue
    if (-not $winget) {
        Write-Host "[!] winget not found. Install manually: $labels"
        return
    }

    $shouldInstall = $false
    if ($InstallDeps -or $Yes) {
        $shouldInstall = $true
    } elseif (-not [Console]::IsInputRedirected) {
        $ids = ($missing | ForEach-Object { $_.WingetId }) -join ", "
        $shouldInstall = Confirm-Action "Install missing tools via winget ($ids)?"
    }

    if (-not $shouldInstall) { return }

    foreach ($pkg in $missing) {
        Write-Host "[*] Installing $($pkg.Label) ($($pkg.WingetId))..."
        $exitCode = Invoke-Native -Exe $winget.Source -CmdArgs @(
            "install", "--id", $pkg.WingetId, "--exact",
            "--accept-package-agreements", "--accept-source-agreements"
        )
        if ($exitCode -ne 0) {
            Write-Host "[!] winget returned exit code $exitCode for $($pkg.WingetId) (continuing)."
        }
    }
    Refresh-SessionPath
}

function Configure-PowerShellProfile {
    if (-not $PROFILE) { return }
    $profileDir = Split-Path -Parent $PROFILE
    if (-not (Test-Path $profileDir)) {
        New-Item -ItemType Directory -Path $profileDir -Force | Out-Null
    }
    if (-not (Test-Path $PROFILE)) {
        New-Item -ItemType File -Path $PROFILE -Force | Out-Null
    }
    $existing = Get-Content -Path $PROFILE -Raw -Encoding UTF8 -ErrorAction SilentlyContinue
    if ($existing -and $existing.Contains($MarkerStart)) {
        Write-Host "[OK] Shortcuts already present in $PROFILE"
        return
    }
    $block = @"

$MarkerStart
function wp { wuolah -p @args }
function wi { wuolah -p -i @args }
$MarkerEnd
"@
    Add-Content -Path $PROFILE -Value $block -Encoding UTF8
    Write-Host "[OK] Added wp and wi functions to $PROFILE"
}

Ensure-RepoFiles
Install-MissingDeps

$pyInfo = Find-PythonInvocation
if (-not $pyInfo) {
    Write-Error "Python >= 3.9 is required. Install Python (winget install --id Python.Python.3.12 -e) and re-run install.ps1."
    exit 1
}

New-Item -ItemType Directory -Path $AppDir, $BinDir -Force | Out-Null
if (Test-Path $PkgDir) { Remove-Item -Path $PkgDir -Recurse -Force }
if (Test-Path $CleanerDir) { Remove-Item -Path $CleanerDir -Recurse -Force }
New-Item -ItemType Directory -Path $PkgDir, $CleanerDir -Force | Out-Null

Copy-Item -Path (Join-Path $ScriptDir "wuolah_cli\*.py") -Destination $PkgDir -Force
Copy-Item -Path `
    (Join-Path $ScriptDir "cleaner\clean.mjs"), `
    (Join-Path $ScriptDir "cleaner\package.json"), `
    (Join-Path $ScriptDir "cleaner\gulagcleaner_wasm.js"), `
    (Join-Path $ScriptDir "cleaner\gulagcleaner_wasm_bg.wasm") `
    -Destination $CleanerDir -Force

$venvPython = Join-Path $VenvDir "Scripts\python.exe"
if ((Test-Path $VenvDir) -and -not (Test-RealPython -Exe $venvPython)) {
    Remove-Item -Path $VenvDir -Recurse -Force
}
if (-not (Test-Path $venvPython)) {
    Write-Host "[*] Creating Python virtual environment in $VenvDir..."
    $venvArgs = $pyInfo.Prefix + @("-m", "venv", $VenvDir)
    $venvExit = Invoke-Native -Exe $pyInfo.Exe -CmdArgs $venvArgs
    if ($venvExit -ne 0 -or -not (Test-Path $venvPython)) {
        throw "Failed to create Python venv in $VenvDir"
    }
}

if (-not (Invoke-QuietCheck -Exe $venvPython -CmdArgs @("-c", "import requests"))) {
    Write-Host "[*] Installing requests inside virtual environment..."
    $pipExit = Invoke-Native -Exe $venvPython -CmdArgs @(
        "-m", "pip", "install", "--quiet", "--disable-pip-version-check", "--upgrade", "pip", "requests"
    )
    if ($pipExit -ne 0) {
        throw "Failed to install Python dependencies in $VenvDir"
    }
}

$wuolahCmdContent = @'
@echo off
setlocal
set "APP_DIR=%~dp0..\app"
if defined PYTHONPATH (
    set "PYTHONPATH=%APP_DIR%;%PYTHONPATH%"
) else (
    set "PYTHONPATH=%APP_DIR%"
)
"%~dp0..\venv\Scripts\python.exe" -m wuolah_cli %*
exit /b %ERRORLEVEL%
'@
[System.IO.File]::WriteAllText((Join-Path $BinDir "wuolah.cmd"), ($wuolahCmdContent -replace "`r?`n", "`r`n"), [System.Text.Encoding]::ASCII)

Write-Host "[OK] Launcher installed at $(Join-Path $BinDir 'wuolah.cmd')"
Write-Host "[OK] Python package installed at $PkgDir"
Write-Host "[OK] GulagCleaner installed at $CleanerDir"

$missingRuntime = @()
if (-not (Find-NodeBinary)) { $missingRuntime += "Node.js" }
if (-not (Find-QpdfBinary)) { $missingRuntime += "qpdf" }
if ($missingRuntime.Count -gt 0) {
    Write-Host "[!] Warning: without $($missingRuntime -join ', '), PDF ad cleaning is disabled (raw PDF will be saved)."
}

Add-UserPathEntry -Entry $BinDir
if (($env:Path -split ";") -notcontains $BinDir) {
    $env:Path = "$BinDir;$env:Path"
}

$configureShell = $false
if ($Shell -or $Yes) {
    $configureShell = $true
} elseif (-not $NoShell -and -not [Console]::IsInputRedirected) {
    $configureShell = Confirm-Action "Create quick clipboard shortcuts 'wp' and 'wi' (CMD + PowerShell profile)?"
}

if ($configureShell) {
    $wpCmd = "@echo off`r`n`"%~dp0wuolah.cmd`" -p %*`r`nexit /b %ERRORLEVEL%`r`n"
    $wiCmd = "@echo off`r`n`"%~dp0wuolah.cmd`" -p -i %*`r`nexit /b %ERRORLEVEL%`r`n"
    [System.IO.File]::WriteAllText((Join-Path $BinDir "wp.cmd"), $wpCmd, [System.Text.Encoding]::ASCII)
    [System.IO.File]::WriteAllText((Join-Path $BinDir "wi.cmd"), $wiCmd, [System.Text.Encoding]::ASCII)
    Write-Host "[OK] Created wp.cmd and wi.cmd in $BinDir"
    try {
        Configure-PowerShellProfile
    } catch {
        Write-Host "[!] Could not update PowerShell profile ($($_.Exception.Message)); wp.cmd and wi.cmd still work."
    }
}

Write-Host ""
Write-Host "Open a new terminal (or run 'wuolah --help' here) to verify."
Write-Host "First-time setup (once every 30 days):"
Write-Host "  1. Copy your 'refreshToken' cookie from wuolah.com in your browser"
Write-Host "  2. Run: wuolah --set-refresh"
