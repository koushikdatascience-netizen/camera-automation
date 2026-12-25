# Evergreen Windows Installer Build Script

param (
    [bool]$CleanBuild = $true,
    [ValidateSet("review", "production")][string]$BuildChannel = "review",
    [string]$Version = ""
)

$ErrorActionPreference = "Stop"
$ProjectRoot = Resolve-Path (Join-Path $PSScriptRoot "..\..")
Set-Location $ProjectRoot

$PythonPath = Join-Path $ProjectRoot ".venv311\Scripts\python.exe"
if (-not (Test-Path $PythonPath)) {
    $PythonPath = (Get-Command python -ErrorAction Stop).Source
}

$BuildScript = Join-Path $ProjectRoot "packaging\windows\build_windows.ps1"
$InstallerScript = Join-Path $ProjectRoot "packaging\windows\CameraAutomationInstaller.iss"
$ExpectedAppExe = Join-Path $ProjectRoot "dist\Evergreen.exe"
$ExpectedInstaller = Join-Path $ProjectRoot "dist\installer\EvergreenSetup.exe"

Write-Host "Building application package..."
& $BuildScript -CleanBuild $CleanBuild -BuildChannel $BuildChannel -Version $Version
if ($LASTEXITCODE -ne 0) {
    throw "Application build failed."
}

if (-not (Test-Path $ExpectedAppExe)) {
    throw "Expected application EXE not found: $ExpectedAppExe"
}

$IsccCommand = @(
    "ISCC.exe",
    "${env:ProgramFiles(x86)}\Inno Setup 6\ISCC.exe",
    "$env:ProgramFiles\Inno Setup 6\ISCC.exe"
) | ForEach-Object {
    if ($_) {
        Get-Command $_ -ErrorAction SilentlyContinue
    }
} | Select-Object -First 1

if (-not $IsccCommand) {
    Write-Error @"
Inno Setup compiler was not found.

Install Inno Setup 6 on the build machine:
https://jrsoftware.org/isdl.php

Then run:
.\packaging\windows\build_installer.ps1
"@
    exit 1
}

$Iscc = $IsccCommand.Source
Write-Host "Building installer with Inno Setup: $Iscc"
if ([string]::IsNullOrWhiteSpace($Version)) {
    $Version = & $PythonPath -c "from camera_service.version import APP_VERSION; print(APP_VERSION)"
}
& $Iscc "/DMyAppVersion=$Version" $InstallerScript
if ($LASTEXITCODE -ne 0) {
    throw "Installer build failed."
}

if (-not (Test-Path $ExpectedInstaller)) {
    throw "Expected installer not found: $ExpectedInstaller"
}

$InstallerInfo = Get-Item $ExpectedInstaller
Write-Host "Installer created:"
Write-Host $ExpectedInstaller
Write-Host "Build channel: $BuildChannel; version: $Version"
Write-Host ("Size: {0:N2} MB" -f ($InstallerInfo.Length / 1MB))
