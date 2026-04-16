param(
    [string]$Client = "contexture",
    [string]$EnvName = "prod",
    [string]$Dashboard = "sent_to_udm",
    [switch]$SkipPublisher,
    [switch]$SkipPortalBuild,
    [switch]$SkipPortalDeploy,
    [switch]$SkipCloudFrontInvalidation,
    [switch]$NoBrowser
)

$ErrorActionPreference = "Stop"

function Write-Step {
    param([string]$Message)
    Write-Host ""
    Write-Host "==================================================" -ForegroundColor Cyan
    Write-Host $Message -ForegroundColor Cyan
    Write-Host "==================================================" -ForegroundColor Cyan
}

function Load-EnvFile {
    param([string]$Path)

    if (-not (Test-Path $Path)) {
        throw "Env file not found: $Path"
    }

    Get-Content $Path | ForEach-Object {
        $line = $_.Trim()

        if ([string]::IsNullOrWhiteSpace($line)) { return }
        if ($line.StartsWith("#")) { return }

        if ($line -match "^\s*([^=]+?)\s*=\s*(.*)\s*$") {
            $name = $matches[1].Trim()
            $value = $matches[2].Trim()

            # Strip optional surrounding quotes
            if (
                ($value.StartsWith('"') -and $value.EndsWith('"')) -or
                ($value.StartsWith("'") -and $value.EndsWith("'"))
            ) {
                $value = $value.Substring(1, $value.Length - 2)
            }

            [System.Environment]::SetEnvironmentVariable($name, $value, "Process")
        }
    }
}

function Require-Command {
    param([string]$CommandName)

    if (-not (Get-Command $CommandName -ErrorAction SilentlyContinue)) {
        throw "Required command not found on PATH: $CommandName"
    }
}

function Require-Env {
    param([string[]]$Names)

    foreach ($name in $Names) {
        $value = [System.Environment]::GetEnvironmentVariable($name, "Process")
        if ([string]::IsNullOrWhiteSpace($value)) {
            throw "Required environment variable is missing or empty: $name"
        }
    }
}

# Resolve repo-relative paths from the script directory
$ScriptDir = Split-Path -Parent $MyInvocation.MyCommand.Path
$RepoRoot = Resolve-Path (Join-Path $ScriptDir "..")
$ConfigDir = Join-Path $RepoRoot "config"
$PortalDir = Join-Path $RepoRoot "portal"

$PublisherEnvFile = Join-Path $ConfigDir "publisher.env.aws"
$PortalEnvFile    = Join-Path $ConfigDir "portal.env.aws"

Write-Step "Pre-flight checks"

Require-Command "aws"
Require-Command "npm"
Require-Command "publisher"

Load-EnvFile -Path $PublisherEnvFile
Load-EnvFile -Path $PortalEnvFile

Require-Env @(
    "ATHENA_DATABASE",
    "ATHENA_OUTPUT_LOCATION",
    "ARTIFACT_BUCKET",
    "PORTAL_HOSTED_BUILD",
    "PORTAL_WEB_BUCKET",
    "PORTAL_DEMO_URL"
)

# Optional vars
$ArtifactS3Prefix       = [System.Environment]::GetEnvironmentVariable("ARTIFACT_S3_PREFIX", "Process")
$PortalWebPrefix        = [System.Environment]::GetEnvironmentVariable("PORTAL_WEB_PREFIX", "Process")
$CloudFrontDistribution = [System.Environment]::GetEnvironmentVariable("PORTAL_CLOUDFRONT_DISTRIBUTION_ID", "Process")
$AwsProfile             = [System.Environment]::GetEnvironmentVariable("AWS_PROFILE", "Process")
$PortalDemoUrl          = [System.Environment]::GetEnvironmentVariable("PORTAL_DEMO_URL", "Process")
$PortalWebBucket        = [System.Environment]::GetEnvironmentVariable("PORTAL_WEB_BUCKET", "Process")

if (-not [string]::IsNullOrWhiteSpace($AwsProfile)) {
    $env:AWS_PROFILE = $AwsProfile
}

Write-Host "Repo root: $RepoRoot"
Write-Host "Client: $Client"
Write-Host "Env: $EnvName"
Write-Host "Dashboard: $Dashboard"
Write-Host "Artifact bucket: $env:ARTIFACT_BUCKET"
Write-Host "Portal web bucket: $PortalWebBucket"
Write-Host "Portal demo URL: $PortalDemoUrl"

if (-not $SkipPublisher) {
    Write-Step "Run publisher (Athena -> S3 artifacts)"

    Push-Location $RepoRoot
    try {
        publisher run `
          --mode aws `
          --output s3 `
          --client $Client `
          --env $EnvName `
          --dashboard $Dashboard
    }
    finally {
        Pop-Location
    }
}
else {
    Write-Host "Skipping publisher run."
}

if (-not $SkipPortalBuild) {
    Write-Step "Build portal for hosted deployment"

    Push-Location $PortalDir
    try {
        $env:PORTAL_HOSTED_BUILD = "true"
        npm run build
    }
    finally {
        Pop-Location
    }
}
else {
    Write-Host "Skipping portal build."
}

if (-not $SkipPortalDeploy) {
    Write-Step "Deploy portal dist/ to S3"

    $DistDir = Join-Path $PortalDir "dist"
    if (-not (Test-Path $DistDir)) {
        throw "Portal dist directory not found: $DistDir"
    }

    # Safety guard: PORTAL_WEB_PREFIX must be set explicitly.
    # Syncing to bucket root with --delete would destroy source_data/ and artifacts/.
    # Set PORTAL_WEB_PREFIX=portal in config/portal.env.aws.
    if ([string]::IsNullOrWhiteSpace($PortalWebPrefix)) {
        throw "PORTAL_WEB_PREFIX must be set in config/portal.env.aws. " +
              "Refusing to sync to bucket root — --delete would destroy source_data/ and artifacts/."
    }

    # Sync is intentionally scoped to the portal/ prefix only.
    # --delete is safe here: it removes stale files within portal/ and cannot
    # reach source_data/ or artifacts/ at separate prefixes.
    $portalTarget = "s3://$PortalWebBucket/$PortalWebPrefix/"

    Write-Host "Sync target: $portalTarget"
    Write-Host "(source_data/ and artifacts/ are at separate prefixes and are not affected)"

    aws s3 sync $DistDir $portalTarget --delete
}
else {
    Write-Host "Skipping portal deploy."
}

if (-not $SkipCloudFrontInvalidation) {
    if (-not [string]::IsNullOrWhiteSpace($CloudFrontDistribution)) {
        Write-Step "Create CloudFront invalidation"

        aws cloudfront create-invalidation `
          --distribution-id $CloudFrontDistribution `
          --paths "/*"
    }
    else {
        Write-Host "Skipping CloudFront invalidation because PORTAL_CLOUDFRONT_DISTRIBUTION_ID is not set."
    }
}
else {
    Write-Host "Skipping CloudFront invalidation."
}

if (-not $NoBrowser) {
    Write-Step "Open demo URL"

    $normalizedBase = $PortalDemoUrl.TrimEnd("/")
    $demoUrl = "$normalizedBase/$Client/$EnvName/$Dashboard"

    Write-Host "Opening: $demoUrl"
    Start-Process $demoUrl
}
else {
    $normalizedBase = $PortalDemoUrl.TrimEnd("/")
    $demoUrl = "$normalizedBase/$Client/$EnvName/$Dashboard"

    Write-Host "Demo URL: $demoUrl"
}

Write-Step "Demo flow complete"