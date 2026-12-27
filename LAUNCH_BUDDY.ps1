# BUDDY by HackLab — Standalone Windows App Launcher (zero console window)
$ErrorActionPreference = "SilentlyContinue"
$ROOT = $PSScriptRoot

$env:SKYDIVE_ROOT = $ROOT
$env:TEMP = "$ROOT\cache\temp"
$env:TMP = "$ROOT\cache\temp"
$env:PIP_CACHE_DIR = "$ROOT\cache\pip"
$env:HF_HOME = "$ROOT\cache\hf"
$env:XDG_CACHE_HOME = "$ROOT\cache\xdg"
$env:PYTHONDONTWRITEBYTECODE = "1"
$env:PYTHONPATH = $ROOT

foreach ($d in @("logs", "models", "cache", "cache\temp", "cache\hf", "cache\pip", "cache\xdg", "data", "data\screenshots")) {
    $p = Join-Path $ROOT $d
    if (-not (Test-Path $p)) { New-Item -ItemType Directory -Path $p -Force | Out-Null }
}

function Test-HubReady {
    try {
        $r = Invoke-WebRequest -Uri "http://127.0.0.1:9000/health" -UseBasicParsing -TimeoutSec 1
        return ($r.StatusCode -eq 200)
    } catch {
        return $false
    }
}

if (-not (Test-HubReady)) {
    $venvPythonW = Join-Path $ROOT ".venv\Scripts\pythonw.exe"
    if (Test-Path $venvPythonW) {
        $pythonw = $venvPythonW
    } else {
        $pythonw = "pythonw.exe"
    }
    Start-Process -FilePath $pythonw -ArgumentList "-m", "pc.main" -WorkingDirectory $ROOT -WindowStyle Hidden
    for ($i = 0; $i -lt 35; $i++) {
        Start-Sleep -Milliseconds 300
        if (Test-HubReady) { break }
    }
}

$ts = [DateTimeOffset]::UtcNow.ToUnixTimeSeconds()
$appUrl = "http://127.0.0.1:9000/?v=$ts"
$chromeCandidates = @(
    "C:\Program Files\Google\Chrome\Application\chrome.exe",
    "C:\Program Files (x86)\Google\Chrome\Application\chrome.exe",
    "$env:LOCALAPPDATA\Google\Chrome\Application\chrome.exe"
)
$edgeCandidates = @(
    "C:\Program Files\Microsoft\Edge\Application\msedge.exe",
    "C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe"
)
$browser = ($chromeCandidates + $edgeCandidates) | Where-Object { Test-Path $_ } | Select-Object -First 1
if ($browser) {
    Start-Process -FilePath $browser -ArgumentList "--app=$appUrl", "--window-size=1366,768"
} else {
    Start-Process $appUrl
}
