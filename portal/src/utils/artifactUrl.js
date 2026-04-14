/**
 * artifactUrl.js — Artifact URL resolution for local and hosted environments.
 *
 * VITE_ARTIFACT_BASE_URL controls where artifact JSON files are fetched from:
 *
 *   Local dev (unset):  relative paths — Vite publicDir serves ../artifacts/
 *   Same-origin hosted: leave unset — works when portal and artifacts share a
 *                       CloudFront origin (artifacts published to same S3 bucket root)
 *   Separate CDN:       set to the CDN origin, e.g. "https://d1234.cloudfront.net"
 *
 * All artifact fetch sites call artifactUrl() instead of building paths directly,
 * so this single variable is the only configuration needed for hosted deployment.
 */

/**
 * artifactUrl(path) — prepend the configured artifact base URL to a root-relative path.
 *
 * @param {string} path - root-relative artifact path, must start with "/"
 *   e.g. "/default/local/current/dlq_operations/summary.json"
 *
 * @returns {string}
 *   - Without VITE_ARTIFACT_BASE_URL: returns path unchanged (relative)
 *   - With VITE_ARTIFACT_BASE_URL="https://cdn.example.com": returns absolute URL
 */
export function artifactUrl(path) {
  const base = (import.meta.env.VITE_ARTIFACT_BASE_URL ?? "").replace(/\/$/, "");
  return base ? `${base}${path}` : path;
}
