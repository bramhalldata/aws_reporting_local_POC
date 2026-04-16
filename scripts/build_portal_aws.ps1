$ErrorActionPreference = "Stop"

Write-Host "Building Portal (AWS hosted mode)..."

$ScriptDir = Split-Path -Parent $MyInvocation.MyCommand.Path
$RepoRoot = Resolve-Path (Join-Path $ScriptDir "..")
$EnvFile = Join-Path $RepoRoot "config\portal.env.aws"
$PortalDir = Join-Path $RepoRoot "portal"

Write-Host "Loading env file: $EnvFile"

if (-not (Test-Path $EnvFile)) {
    throw "Env file not found: $EnvFile"
}

Get-Content $EnvFile | ForEach-Object {
    if ($_ -match "^\s*([^#][^=]*)=(.*)$") {
        [System.Environment]::SetEnvironmentVariable($matches[1].Trim(), $matches[2].Trim(), "Process")
    }
}

if (-not (Get-Command npm -ErrorAction SilentlyContinue)) {
    throw "npm was not found on PATH. Install Node.js or open a shell where npm is available."
}

Write-Host "PORTAL_HOSTED_BUILD=$env:PORTAL_HOSTED_BUILD"
Write-Host "VITE_ARTIFACT_BASE_URL=$env:VITE_ARTIFACT_BASE_URL"
Write-Host "Portal dir: $PortalDir"

Set-Location $PortalDir
npm run build

Write-Host "Build complete."
Write-Host "Deploy with: scripts\run_demo_end_to_end.ps1 -SkipPublisher -SkipCloudFrontInvalidation"
Write-Host "Deploy target: s3://kpi-contexture-playbooks-prod/portal/ (scoped prefix — source_data/ and artifacts/ are not affected)"