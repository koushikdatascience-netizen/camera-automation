# Build the manager-reviewable, single-file Windows executable.
param (
    [string]$OutputDir = "dist",
    [bool]$CleanBuild = $true,
    [ValidateSet("review", "production")][string]$BuildChannel = "review",
    [string]$Version = ""
)

$ErrorActionPreference = "Stop"
$ProjectRoot = (Resolve-Path (Join-Path $PSScriptRoot "..\..")).Path
Set-Location $ProjectRoot

$PythonPath = Join-Path $ProjectRoot ".venv311\Scripts\python.exe"
if (-not (Test-Path $PythonPath)) {
    $PythonPath = (Get-Command python -ErrorAction Stop).Source
}

$ResolvedOutputDir = Join-Path $ProjectRoot $OutputDir
$SpecFile = "packaging/windows/CameraAutomation.spec"
$ExpectedExePath = Join-Path $ResolvedOutputDir "Evergreen.exe"
if ([string]::IsNullOrWhiteSpace($Version)) {
    $Version = & $PythonPath -c "from camera_service.version import APP_VERSION; print(APP_VERSION)"
}
if ($Version -notmatch '^\d+\.\d+\.\d+$') {
    throw "Version must use MAJOR.MINOR.PATCH format. Got: $Version"
}
$GeneratedVersionPath = Join-Path $ProjectRoot "camera_service\_build_version.py"
if (Test-Path -LiteralPath $GeneratedVersionPath) {
    throw "A generated build version already exists: $GeneratedVersionPath"
}
Set-Content -LiteralPath $GeneratedVersionPath -Value "APP_VERSION = '$Version'" -Encoding Ascii
$PreviousBuildChannel = $env:EVERGREEN_BUILD_CHANNEL
$env:EVERGREEN_BUILD_CHANNEL = $BuildChannel

if ($CleanBuild) {
    foreach ($Target in @($ResolvedOutputDir, (Join-Path $ProjectRoot "build"))) {
        if (Test-Path -LiteralPath $Target) {
            Remove-Item -LiteralPath $Target -Recurse -Force
        }
    }
}
New-Item -ItemType Directory -Force -Path $ResolvedOutputDir | Out-Null

& $PythonPath -c "import PyInstaller"
if ($LASTEXITCODE -ne 0) {
    throw "PyInstaller is missing. Install the project requirements, then run this build again."
}

$MissingSafetyModels = @()
foreach ($ModelPath in @("models\fire_smoke_yolo26s.pt", "models\cigarette_yolo11m.pt", "models\inr_currency_yolov8n.pt")) {
    if (-not (Test-Path -LiteralPath (Join-Path $ProjectRoot $ModelPath))) {
        $MissingSafetyModels += $ModelPath
    }
}
if ($MissingSafetyModels.Count -gt 0) {
    Write-Warning "Building without these model files: $($MissingSafetyModels -join ', '). Corresponding local detection features will not run in this EXE."
}

Write-Host "Building the single-file Evergreen executable..."
$PyInstallerArgs = @("-m", "PyInstaller", "--noconfirm", "--distpath", $ResolvedOutputDir, "--workpath", (Join-Path $ProjectRoot "build"), $SpecFile)
if ($CleanBuild) {
    $PyInstallerArgs = @("-m", "PyInstaller", "--clean", "--noconfirm", "--distpath", $ResolvedOutputDir, "--workpath", (Join-Path $ProjectRoot "build"), $SpecFile)
}
try {
    & $PythonPath @PyInstallerArgs
    if ($LASTEXITCODE -ne 0) {
        throw "PyInstaller failed with exit code $LASTEXITCODE."
    }
} finally {
    Remove-Item -LiteralPath $GeneratedVersionPath -Force -ErrorAction SilentlyContinue
    if ($null -eq $PreviousBuildChannel) { Remove-Item Env:EVERGREEN_BUILD_CHANNEL -ErrorAction SilentlyContinue }
    else { $env:EVERGREEN_BUILD_CHANNEL = $PreviousBuildChannel }
}

if (-not (Test-Path -LiteralPath $ExpectedExePath)) {
    throw "Build completed without the expected executable: $ExpectedExePath"
}

$ExeInfo = Get-Item -LiteralPath $ExpectedExePath
Write-Host "Single-file EXE ready: $ExpectedExePath"
Write-Host "Build channel: $BuildChannel; version: $Version"
Write-Host ("Size: {0:N1} MB" -f ($ExeInfo.Length / 1MB))
