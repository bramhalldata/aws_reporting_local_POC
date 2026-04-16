param(
    [switch]$SkipPublisher,
    [switch]$SkipBootstrap,
    [switch]$SkipBuild,
    [switch]$SkipDeploy,
    [switch]$SkipInvalidate,
    [switch]$NoBrowser
)

$ErrorActionPreference = "Stop"

$TotalSteps = 7

function Write-Step {
    param([int]$Step, [string]$Message)
    Write-Host ""
    Write-Host "[$Step/$TotalSteps] $Message" -ForegroundColor Cyan
    Write-Host ("-" * 60) -ForegroundColor DarkGray
}

function Load-EnvFile {
    param([string]$Path)
    if (-not (Test-Path $Path)) {
        throw "Env file not found: $Path"
    }
    Get-Content $Path | ForEach-Object {
        $line = $_.Trim()
        if ([string]::IsNullOrWhiteSpace($line)) { return }
        if ($line.StartsWith("#"))               { return }
        if ($line -match "^\s*([^=]+?)\s*=\s*(.*)\s*$") {
            $name  = $matches[1].Trim()
            $value = $matches[2].Trim()
            if (($value.StartsWith('"') -and $value.EndsWith('"')) -or
                ($value.StartsWith("'") -and $value.EndsWith("'"))) {
                $value = $value.Substring(1, $value.Length - 2)
            }
            [System.Environment]::SetEnvironmentVariable($name, $value, "Process")
        }
    }
}

function Require-Env {
    param([string[]]$Names)
    foreach ($name in $Names) {
        $value = [System.Environment]::GetEnvironmentVariable($name, "Process")
        if ([string]::IsNullOrWhiteSpace($value)) {
            throw "Required environment variable is not set: $name`nCheck config/publisher.env.aws and config/portal.env.aws"
        }
    }
}

function Get-Elapsed {
    param([System.Diagnostics.Stopwatch]$Timer)
    return "$([math]::Round($Timer.Elapsed.TotalSeconds, 1))s"
}

# ---------------------------------------------------------------------------
# Paths
# ---------------------------------------------------------------------------

$ScriptDir = Split-Path -Parent $MyInvocation.MyCommand.Path
$RepoRoot  = Resolve-Path (Join-Path $ScriptDir "..")
$PortalDir = Join-Path $RepoRoot "portal"
$DistDir   = Join-Path $PortalDir "dist"

# ---------------------------------------------------------------------------
# [1/7] Load environment
# ---------------------------------------------------------------------------

Write-Step 1 "Loading environment"

Load-EnvFile (Join-Path $RepoRoot "config\publisher.env.aws")
Load-EnvFile (Join-Path $RepoRoot "config\portal.env.aws")

Require-Env @(
    "ATHENA_DATABASE",
    "ATHENA_OUTPUT_LOCATION",
    "ARTIFACT_BUCKET",
    "PORTAL_WEB_BUCKET",
    "PORTAL_WEB_PREFIX",
    "PORTAL_DEMO_URL",
    "PORTAL_CLOUDFRONT_DISTRIBUTION_ID"
)

$ArtifactBucket  = $env:ARTIFACT_BUCKET
$PortalBucket    = $env:PORTAL_WEB_BUCKET
$PortalPrefix    = $env:PORTAL_WEB_PREFIX
$PortalDemoUrl   = $env:PORTAL_DEMO_URL.TrimEnd("/")
$CloudFrontId    = $env:PORTAL_CLOUDFRONT_DISTRIBUTION_ID
$AwsProfile      = $env:AWS_PROFILE

# Safety: refuse to continue if PORTAL_WEB_PREFIX is empty -- would risk bucket-root --delete.
if ([string]::IsNullOrWhiteSpace($PortalPrefix)) {
    throw "PORTAL_WEB_PREFIX is empty in config/portal.env.aws. " +
          "A bucket-root sync with --delete would destroy source_data/ and artifacts/. Aborting."
}

if (-not [string]::IsNullOrWhiteSpace($AwsProfile)) {
    $env:AWS_PROFILE = $AwsProfile
    Write-Host "  AWS profile      : $AwsProfile"
}

Write-Host "  Artifact bucket  : s3://$ArtifactBucket/artifacts/"
Write-Host "  Portal target    : s3://$PortalBucket/$PortalPrefix/"
Write-Host "  CloudFront ID    : $CloudFrontId"
Write-Host "  Demo URL base    : $PortalDemoUrl"

# ---------------------------------------------------------------------------
# [2/7] Run publisher (all dashboards)
# ---------------------------------------------------------------------------

Write-Step 2 "Running publisher (all dashboards)"

if (-not $SkipPublisher) {
    $dashboards = @("sent_to_udm", "dlq_operations", "pipeline_health")
    $nDash = $dashboards.Count

    Push-Location $RepoRoot
    try {
        for ($i = 0; $i -lt $nDash; $i++) {
            $d  = $dashboards[$i]
            $t0 = [System.Diagnostics.Stopwatch]::StartNew()
            Write-Host "  [$($i + 1)/$nDash] $d ..."
            publisher run --mode aws --output s3 --client contexture --env prod --dashboard $d
            $t0.Stop()
            Write-Host "        done ($(Get-Elapsed $t0))"
        }
    }
    finally {
        Pop-Location
    }
}
else {
    Write-Host "  Skipped (-SkipPublisher)."
}

# ---------------------------------------------------------------------------
# [3/7] Bootstrap metadata
# ---------------------------------------------------------------------------

Write-Step 3 "Bootstrapping metadata"

if (-not $SkipBootstrap) {
    $t0 = [System.Diagnostics.Stopwatch]::StartNew()

    Push-Location $RepoRoot
    try {
        python -m publisher.cli bootstrap `
          --client contexture `
          --env    prod `
          --mode   aws `
          --output s3 `
          --metadata-only
    }
    finally {
        Pop-Location
    }

    $t0.Stop()
    Write-Host "  done ($(Get-Elapsed $t0))"
}
else {
    Write-Host "  Skipped (-SkipBootstrap)."
}

# ---------------------------------------------------------------------------
# [4/7] Build portal (hosted mode)
# ---------------------------------------------------------------------------

Write-Step 4 "Building portal (hosted mode)"

if (-not $SkipBuild) {
    if (-not (Get-Command npm -ErrorAction SilentlyContinue)) {
        throw "npm not found on PATH. Install Node.js or open a shell where npm is available."
    }

    $t0 = [System.Diagnostics.Stopwatch]::StartNew()

    Push-Location $PortalDir
    try {
        $env:PORTAL_HOSTED_BUILD = "true"
        npm run build
    }
    finally {
        Pop-Location
    }

    $t0.Stop()
    Write-Host "  done ($(Get-Elapsed $t0))"
}
else {
    Write-Host "  Skipped (-SkipBuild)."
}

# ---------------------------------------------------------------------------
# [5/7] Deploy portal to S3
# ---------------------------------------------------------------------------

Write-Step 5 "Deploying portal to S3"

if (-not $SkipDeploy) {
    if (-not (Test-Path $DistDir)) {
        throw "Portal dist/ not found: $DistDir`nRun without -SkipBuild, or run scripts\build_portal_aws.ps1 first."
    }

    # --delete is safe: scoped to /$PortalPrefix/ only.
    # source_data/ and artifacts/ are at separate prefixes and are not affected.
    $portalTarget = "s3://$PortalBucket/$PortalPrefix/"

    Write-Host "  Source : $DistDir"
    Write-Host "  Target : $portalTarget"
    Write-Host "  Note   : --delete scoped to $PortalPrefix/ -- source_data/ and artifacts/ are not affected"

    $t0 = [System.Diagnostics.Stopwatch]::StartNew()
    aws s3 sync $DistDir $portalTarget --delete
    $t0.Stop()
    Write-Host "  done ($(Get-Elapsed $t0))"
}
else {
    Write-Host "  Skipped (-SkipDeploy)."
}

# ---------------------------------------------------------------------------
# [6/7] Invalidate CloudFront cache
# ---------------------------------------------------------------------------

Write-Step 6 "Invalidating CloudFront cache"

if (-not $SkipInvalidate) {
    $t0 = [System.Diagnostics.Stopwatch]::StartNew()

    $result = aws cloudfront create-invalidation `
      --distribution-id $CloudFrontId `
      --paths "/*" | ConvertFrom-Json

    $t0.Stop()
    Write-Host "  Invalidation ID : $($result.Invalidation.Id)"
    Write-Host "  Status          : $($result.Invalidation.Status)"
    Write-Host "  done ($(Get-Elapsed $t0))"
}
else {
    Write-Host "  Skipped (-SkipInvalidate)."
}

# ---------------------------------------------------------------------------
# [7/7] Open portal in browser
# ---------------------------------------------------------------------------

Write-Step 7 "Opening portal in browser"

$demoUrl = "$PortalDemoUrl/contexture/prod/sent_to_udm"

if (-not $NoBrowser) {
    Write-Host "  $demoUrl"
    Start-Process $demoUrl
}
else {
    Write-Host "  $demoUrl  (-NoBrowser)"
}

# ---------------------------------------------------------------------------
# Summary
# ---------------------------------------------------------------------------

Write-Host ""
Write-Host ("=" * 60) -ForegroundColor Green
Write-Host "  Demo complete." -ForegroundColor Green
Write-Host ""
Write-Host "  Artifacts : s3://$ArtifactBucket/artifacts/"
Write-Host "  Portal    : s3://$PortalBucket/$PortalPrefix/"
Write-Host "  URL       : $demoUrl"
Write-Host ("=" * 60) -ForegroundColor Green
