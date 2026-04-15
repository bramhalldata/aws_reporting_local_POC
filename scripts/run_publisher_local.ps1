Write-Host "Starting Publisher (LOCAL mode)..."

# Load env file
Get-Content ../config/publisher.env.local | ForEach-Object {
    if ($_ -match "^\s*([^#][^=]*)=(.*)$") {
        [System.Environment]::SetEnvironmentVariable($matches[1].Trim(), $matches[2].Trim(), "Process")
    }
}

# Run publisher
publisher run `
  --mode local `
  --output local `
  --client contexture `
  --env local `
  --dashboard sent_to_udm
  