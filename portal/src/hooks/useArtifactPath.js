import { useParams } from "react-router-dom";
import { artifactUrl } from "../utils/artifactUrl.js";

/**
 * useArtifactPath — returns a path resolver for dashboard artifact fetches.
 *
 * Derives client and env from the /:client/:env route params, returning
 * /{client}/{env}/current/{dashboardId}/{filename}.
 *
 * The returned URL is passed through artifactUrl() so that VITE_ARTIFACT_BASE_URL
 * (when set at build time) prefixes the path — enabling hosted S3/CloudFront mode
 * without changing any dashboard component code.
 *
 * Example:
 *   const path = useArtifactPath("dlq_operations");
 *   const res = await fetch(path("manifest.json"));
 *   // local dev:  /default/local/current/dlq_operations/manifest.json
 *   // hosted:     https://cdn.example.com/default/local/current/dlq_operations/manifest.json
 */
export function useArtifactPath(dashboardId) {
  const { client, env } = useParams();
  return (filename) => artifactUrl(`/${client}/${env}/current/${dashboardId}/${filename}`);
}
