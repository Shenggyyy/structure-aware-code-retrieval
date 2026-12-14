# One-command local start for the SACR workbench on Windows.
#   powershell -ExecutionPolicy Bypass -File scripts\start-workbench.ps1
# Installs the optional Dense extra and the pinned embedding model on first run,
# then serves http://127.0.0.1:<Port>/. API keys come only from this project's .env.local
# (git-ignored), so each project can use its own OpenAI and Anthropic keys.
param(
    [string]$Workspace = "artifacts/workbench",
    [string]$ModelCache = "artifacts/models",
    [int]$Port = 8765,
    # Empty: reuse HTTPS_PROXY/HTTP_PROXY when it points at this machine.
    [string]$GitProxy = "",
    [switch]$NoProxy
)
$ErrorActionPreference = "Stop"
Set-Location (Split-Path -Parent $PSScriptRoot)

# Per-project keys: drop any inherited global keys, then load .env.local for this process only.
$keyNames = @("OPENAI_API_KEY", "ANTHROPIC_API_KEY")
foreach ($name in $keyNames) { Remove-Item "Env:$name" -ErrorAction SilentlyContinue }
if (-not (Test-Path ".env.local")) {
    Copy-Item ".env.example" ".env.local"
    Write-Host "Created .env.local. Add this project's API keys there, then run this script again."
}
foreach ($line in Get-Content ".env.local") {
    if ($line -match '^\s*([A-Z_]+)\s*=\s*(.*?)\s*$' -and $keyNames -contains $Matches[1]) {
        $value = $Matches[2].Trim('"').Trim("'")
        if ($value) { Set-Item "Env:$($Matches[1])" $value }
    }
}
foreach ($name in $keyNames) {
    $state = if (Test-Path "Env:$name") { "set" } else { "not set" }
    Write-Host "$name from .env.local: $state"
}

uv sync --locked --dev --extra dense
if ($LASTEXITCODE -ne 0) { throw "uv sync failed" }

if (-not (Test-Path (Join-Path $ModelCache "*"))) {
    Write-Host "Downloading the pinned embedding model once..."
    uv run --locked --extra dense sacr prepare-model --cache $ModelCache
    if ($LASTEXITCODE -ne 0) { throw "Model preparation failed" }
}

$arguments = @("--workspace", $Workspace, "--model-cache", $ModelCache, "--port", $Port)
if (-not $NoProxy) {
    if (-not $GitProxy) {
        foreach ($candidate in @($env:HTTPS_PROXY, $env:HTTP_PROXY, $env:ALL_PROXY)) {
            if ($candidate -match '^(http|socks5h?)://(127\.0\.0\.1|localhost|\[::1\]):\d+/?$') {
                $GitProxy = $candidate.TrimEnd("/"); break
            }
        }
    }
    if (-not $GitProxy) {
        # Windows system proxy, as set by most desktop proxy clients.
        $settings = Get-ItemProperty "HKCU:\Software\Microsoft\Windows\CurrentVersion\Internet Settings" -ErrorAction SilentlyContinue
        if ($settings.ProxyEnable -eq 1 -and $settings.ProxyServer -match '(?:^|=)(127\.0\.0\.1|localhost):(\d+)') {
            $GitProxy = "http://$($Matches[1]):$($Matches[2])"
        }
    }
    if ($GitProxy) {
        $arguments += @("--git-proxy", $GitProxy)
        # Model API calls (OpenAI, Anthropic) use the standard proxy variables.
        if (-not $env:HTTPS_PROXY) { $env:HTTPS_PROXY = $GitProxy }
    }
}

Write-Host "Open http://127.0.0.1:$Port/"
uv run --locked --extra dense sacr workbench serve @arguments
