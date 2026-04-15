Write-Host "Building Portal (LOCAL mode)..."

# Load env
Get-Content ../config/portal.env.local | ForEach-Object {
    if ($_ -match "^\s*([^#][^=]*)=(.*)$") {
        [System.Environment]::SetEnvironmentVariable($matches[1].Trim(), $matches[2].Trim(), "Process")
    }
}

cd ../portal

npm run dev