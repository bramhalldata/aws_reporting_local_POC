import { defineConfig } from "vite";
import react from "@vitejs/plugin-react";

// publicDir points to artifacts/ so that both the current-run tree and the
// historical-run tree are served from the same root during local development:
//
//   /current/<dashboardId>/<filename>      ← current run artifacts (useArtifactPath)
//   /runs/<runId>/<dashboardId>/<filename> ← historical run artifacts (RunDetail links)
//   /current/run_history.json              ← run history index
//   /platform-manifest.json               ← scope registry
//
// For hosted AWS deployment (S3 + CloudFront), set PORTAL_HOSTED_BUILD=true:
//   PORTAL_HOSTED_BUILD=true npm run build
//
// This disables artifact bundling — artifacts live in S3, not in the portal build.
// The portal reads artifacts via VITE_ARTIFACT_BASE_URL (see .env.example).
//
// Deep-link routing requires a CloudFront error response rule:
//   403/404 → /index.html (HTTP 200) — see docs/hosting/portal-aws-hosting.md

const isHostedBuild = process.env.PORTAL_HOSTED_BUILD === "true";

export default defineConfig({
  plugins: [react()],
  publicDir: isHostedBuild ? false : "../artifacts",
  test: {
    environment: "node",
    globals: true,
  },
});
