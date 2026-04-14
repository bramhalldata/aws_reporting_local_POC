# Portal AWS Hosting Guide

**Milestone:** 4.1 — Portal AWS Hosting  
**Last updated:** 2026-04-14

---

## Overview

The portal is a React SPA built with Vite. It can be hosted as a static app
on S3 with CloudFront in front of it. Artifacts (JSON files) published by the
backend publisher are co-hosted at the same S3/CloudFront root.

Architecture:

```
S3 bucket
├── index.html          ← portal entry point (+ JS/CSS bundles in assets/)
├── assets/             ← Vite build output (JS/CSS)
├── platform-manifest.json
├── default/
│   └── local/
│       ├── current/
│       │   ├── dlq_operations/
│       │   ├── pipeline_health/
│       │   ├── sent_to_udm/
│       │   └── run_history.json
│       └── runs/
│           └── <run_id>/
│               └── <dashboard_id>/
└── contexture/
    └── prod/
        └── ...
```

CloudFront serves the bucket, handling SPA routing fallback.

---

## Building for Hosted Deployment

```bash
cd portal

# Build without bundling local artifacts (they live in S3)
PORTAL_HOSTED_BUILD=true npm run build
```

Output is in `portal/dist/`. Upload `dist/` contents to the S3 bucket root.

**Do not run a plain `npm run build`** for hosted deployment — it bundles
whatever is in `../artifacts/` into `dist/`, which is intended for local use only.

---

## Artifact URL Configuration

By default, the portal fetches artifacts using root-relative paths:

```
/contexture/prod/current/sent_to_udm/summary.json
```

This works when the portal and artifacts are served from the same CloudFront
distribution root (both at the bucket root). **No environment variable needed
for same-origin hosting.**

If artifacts are served from a **separate** CDN or bucket:

1. Create `portal/.env.production.local` (not committed):
   ```
   VITE_ARTIFACT_BASE_URL=https://d1234.cloudfront.net
   ```

2. Rebuild:
   ```bash
   PORTAL_HOSTED_BUILD=true npm run build
   ```

The portal will now fetch:
```
https://d1234.cloudfront.net/contexture/prod/current/sent_to_udm/summary.json
```

---

## Deep-Link Routing (SPA Fallback)

The portal uses React Router with `BrowserRouter`. All routes are client-side:

```
/:client/:env/:dashboard
/:client/:env/history
/:client/:env/history/:runId/:dashboardId
```

When a user navigates directly to or refreshes a deep link like:
```
https://your-host.cloudfront.net/contexture/prod/sent_to_udm
```

The server receives a request for `/contexture/prod/sent_to_udm` — a path with
no static file. Without SPA fallback, this returns a 403/404 error.

### Required: CloudFront Error Response Rule

In your CloudFront distribution, add a **custom error response**:

| Setting | Value |
|---------|-------|
| HTTP Error Code | 403 (S3 returns 403 for missing objects, not 404) |
| Customize Error Response | Yes |
| Response Page Path | `/index.html` |
| HTTP Response Code | 200 |

Add the same rule for **404** as well (both 403 and 404 cover S3 object-not-found).

With this rule, all deep links are served `index.html` and React Router handles
the path client-side. The portal works correctly on refresh.

### S3 Static Website Hosting (alternative)

If using S3 static website hosting instead of CloudFront directly:

- **Index document:** `index.html`
- **Error document:** `index.html`

---

## Publishing Artifacts to S3

Use the backend publisher with `--output s3`:

```bash
export ARTIFACT_BUCKET=your-bucket-name
export ARTIFACT_S3_PREFIX=          # leave empty for bucket root
export ATHENA_DATABASE=your-db
export ATHENA_OUTPUT_LOCATION=s3://your-query-output-bucket/results/

publisher run \
  --client contexture \
  --env prod \
  --dashboard sent_to_udm \
  --mode aws \
  --output s3
```

The publisher writes artifacts at the same relative key paths the portal expects:
```
{client}/{env}/current/{dashboard}/{filename}
{client}/{env}/runs/{run_id}/{dashboard}/{filename}
{client}/{env}/current/run_history.json
platform-manifest.json
```

---

## Local Development

Local dev is **unchanged**. No environment variables required.

```bash
cd portal
npm run dev       # starts at http://localhost:5173
```

Artifacts are served from `../artifacts/` via Vite's dev server (publicDir).
Ensure publisher has been run locally to populate artifacts.

---

## Demo URL

Once deployed, the demo URL for the sent_to_udm dashboard is:

```
https://<cloudfront-domain>/contexture/prod/sent_to_udm
```

This requires:
1. `--client contexture --env prod --dashboard sent_to_udm --output s3` publisher run
2. CloudFront SPA fallback rule configured
3. Portal built and uploaded (`PORTAL_HOSTED_BUILD=true npm run build`)

---

## Remaining Dependencies for Live Demo

| Dependency | Status | Notes |
|-----------|--------|-------|
| AWS infrastructure provisioned | Pending | Athena DB, S3 buckets, IAM roles |
| sent_to_udm Athena table | Pending | ccd_sent_to_udm table in Athena catalog |
| CloudFront distribution | Pending | needs SPA error response rule |
| CORS policy on artifact bucket | If separate origin | Required if using separate VITE_ARTIFACT_BASE_URL |
