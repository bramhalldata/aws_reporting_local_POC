# Milestone 4.1 — Portal AWS Hosting

**Branch:** feat/aws-portal-hosting  
**Base:** feat/s3-artifact-publishing

---

## Objective

Make the portal deployable as a static AWS app (S3 + CloudFront) that reads
artifacts from AWS-served paths, with no local filesystem assumptions in hosted
mode.

---

## Current State Analysis

### Artifact fetch pattern (before this milestone)

All artifact URLs are constructed with a literal `/` prefix:

| Location | Pattern |
|----------|---------|
| `useArtifactPath.js` | `/${client}/${env}/current/${dashboardId}/${filename}` |
| `usePlatformManifest.js` | `/platform-manifest.json` |
| `RunHistory.jsx` | `/${client}/${env}/current/run_history.json` |
| `RunDetail.jsx` | `/${client}/${env}/current/run_history.json`, `/${artifact.path}` |
| `RunCompare.jsx` | `/${client}/${env}/current/run_history.json`, `/${artifact.path}` |

These are root-relative paths that work with Vite's dev server but cannot be
redirected to a different origin without a code change.

### Vite publicDir

`publicDir: "../artifacts"` copies local artifact files into the build.
This is correct for local dev but produces a bloated/incorrect build for hosted
deployment where artifacts live in S3.

### Routing

React Router v6 with BrowserRouter — all routes are client-side. Deep-link
refresh requires SPA fallback configuration at the hosting layer (CloudFront or
S3 website). No code change required — hosting config only.

---

## Design

### Single configuration point: `VITE_ARTIFACT_BASE_URL`

A Vite build-time env variable prefix for all artifact fetch URLs.

| Mode | Value | Result |
|------|-------|--------|
| Local dev | (unset) | Relative paths — Vite publicDir serves them |
| Same-origin hosted | `""` or (unset) | Relative paths — works if portal and artifacts share a CloudFront origin |
| Separate CDN | `https://d1234.cloudfront.net` | Absolute URLs to artifact CDN |

### `artifactUrl(path)` utility

Central function that prepends `VITE_ARTIFACT_BASE_URL` to a root-relative path.

```js
// path = "/default/local/current/dlq_operations/summary.json"
artifactUrl(path)
// → "/default/local/current/dlq_operations/summary.json"       (local dev)
// → "https://cdn.example.com/default/local/current/..."        (hosted)
```

All five fetch sites call `artifactUrl()`. No other logic changes.

### Hosted build flag: `PORTAL_HOSTED_BUILD`

A non-VITE env variable read only by `vite.config.js` to disable artifact
bundling during hosted builds.

```
PORTAL_HOSTED_BUILD=true npm run build
```

When set: `publicDir: false` — artifacts not bundled (they live in S3).  
When unset: `publicDir: "../artifacts"` — local dev behavior preserved.

### Deep-link routing

BrowserRouter requires the hosting layer to serve `index.html` for all 404s.

**CloudFront:** Add a custom error response rule:
- HTTP error code: 403 (S3) or 404
- Response page: `/index.html`
- Response code: 200

**S3 website:** Set error document to `index.html`.

No code change required.

---

## Files Modified / Created

| File | Change |
|------|--------|
| `portal/src/utils/artifactUrl.js` | New — URL builder with `VITE_ARTIFACT_BASE_URL` |
| `portal/src/utils/artifactUrl.test.js` | New — path resolution tests |
| `portal/src/hooks/useArtifactPath.js` | Use `artifactUrl()` |
| `portal/src/hooks/usePlatformManifest.js` | Use `artifactUrl()` |
| `portal/src/pages/RunHistory.jsx` | Use `artifactUrl()` |
| `portal/src/pages/RunDetail.jsx` | Use `artifactUrl()` for fetch + href |
| `portal/src/pages/RunCompare.jsx` | Use `artifactUrl()` for fetch + artifact paths |
| `portal/vite.config.js` | `PORTAL_HOSTED_BUILD` conditional publicDir |
| `portal/.env.example` | Document env vars |
| `docs/hosting/portal-aws-hosting.md` | Deployment guide and deep-link note |

---

## Acceptance Gates

| Gate | Verification |
|------|-------------|
| 1 — Hosted build | `PORTAL_HOSTED_BUILD=true npm run build` produces clean `dist/` |
| 2 — Artifact loading | `VITE_ARTIFACT_BASE_URL` prefixes all fetch calls |
| 3 — Route preservation | `/:client/:env/:dashboard` still resolves |
| 4 — Deep-link safety | CloudFront 404→index.html rule documented |
| 5 — Local preservation | Local dev unchanged (no env vars needed) |
| 6 — No contract drift | No artifact schema changes |
| 7 — No scope drift | No publisher changes |
| 8 — Tests pass | All portal tests green |
