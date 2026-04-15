Write-Host "Starting Publisher (AWS mode)..."

$ScriptDir = Split-Path -Parent $MyInvocation.MyCommand.Path
$RepoRoot = Resolve-Path (Join-Path $ScriptDir "..")
$EnvFile = Join-Path $RepoRoot "config\publisher.env.aws"

Write-Host "Loading env file: $EnvFile"

Get-Content $EnvFile | ForEach-Object {
    if ($_ -match "^\s*([^#][^=]*)=(.*)$") {
        [System.Environment]::SetEnvironmentVariable($matches[1].Trim(), $matches[2].Trim(), "Process")
    }
}

publisher run `
  --mode aws `
  --output s3 `
  --client contexture `
  --env prod `
  --dashboard sent_to_udm