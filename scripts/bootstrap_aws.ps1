$ErrorActionPreference = "Stop"

Write-Host "Bootstrapping (AWS)..."

$ScriptDir = Split-Path -Parent $MyInvocation.MyCommand.Path
$RepoRoot = Resolve-Path (Join-Path $ScriptDir "..")
$EnvFile = Join-Path $RepoRoot "config\publisher.env.aws"

Write-Host "Loading env file: $EnvFile"

if (-not (Test-Path $EnvFile)) {
    throw "Env file not found: $EnvFile"
}

Get-Content $EnvFile | ForEach-Object {
    if ($_ -match "^\s*([^#][^=]*)=(.*)$") {
        [System.Environment]::SetEnvironmentVariable($matches[1].Trim(), $matches[2].Trim(), "Process")
    }
}

Write-Host "ATHENA_DATABASE=$env:ATHENA_DATABASE"
Write-Host "ARTIFACT_BUCKET=$env:ARTIFACT_BUCKET"

python -m publisher.cli bootstrap `
  --client contexture `
  --env prod `
  --mode aws `
  --output s3