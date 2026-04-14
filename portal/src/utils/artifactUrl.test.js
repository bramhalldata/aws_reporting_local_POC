import { describe, it, expect, beforeEach, afterEach } from "vitest";
import { artifactUrl } from "./artifactUrl.js";

// Vitest exposes import.meta.env as a mutable object in the test environment.
// We save and restore VITE_ARTIFACT_BASE_URL around each test.

describe("artifactUrl — local mode (no base URL configured)", () => {
  beforeEach(() => {
    import.meta.env.VITE_ARTIFACT_BASE_URL = "";
  });

  it("returns the path unchanged when base URL is not set", () => {
    expect(artifactUrl("/default/local/current/dlq_operations/summary.json"))
      .toBe("/default/local/current/dlq_operations/summary.json");
  });

  it("returns platform-manifest path unchanged", () => {
    expect(artifactUrl("/platform-manifest.json")).toBe("/platform-manifest.json");
  });

  it("returns run history path unchanged", () => {
    expect(artifactUrl("/contexture/prod/current/run_history.json"))
      .toBe("/contexture/prod/current/run_history.json");
  });

  it("returns run artifact path unchanged", () => {
    expect(artifactUrl("/contexture/prod/runs/20260414T150000Z/sent_to_udm/summary.json"))
      .toBe("/contexture/prod/runs/20260414T150000Z/sent_to_udm/summary.json");
  });
});

describe("artifactUrl — hosted mode (base URL configured)", () => {
  const CDN = "https://d1234.cloudfront.net";

  beforeEach(() => {
    import.meta.env.VITE_ARTIFACT_BASE_URL = CDN;
  });

  afterEach(() => {
    import.meta.env.VITE_ARTIFACT_BASE_URL = "";
  });

  it("prepends base URL to an artifact path", () => {
    expect(artifactUrl("/default/local/current/dlq_operations/summary.json"))
      .toBe(`${CDN}/default/local/current/dlq_operations/summary.json`);
  });

  it("prepends base URL to platform-manifest", () => {
    expect(artifactUrl("/platform-manifest.json"))
      .toBe(`${CDN}/platform-manifest.json`);
  });

  it("prepends base URL to run history path", () => {
    expect(artifactUrl("/contexture/prod/current/run_history.json"))
      .toBe(`${CDN}/contexture/prod/current/run_history.json`);
  });

  it("prepends base URL to a historical run artifact path", () => {
    expect(artifactUrl("/contexture/prod/runs/20260414T150000Z/sent_to_udm/summary.json"))
      .toBe(`${CDN}/contexture/prod/runs/20260414T150000Z/sent_to_udm/summary.json`);
  });

  it("strips trailing slash from base URL to avoid double slashes", () => {
    import.meta.env.VITE_ARTIFACT_BASE_URL = "https://cdn.example.com/";
    expect(artifactUrl("/platform-manifest.json"))
      .toBe("https://cdn.example.com/platform-manifest.json");
  });

  it("works with a base URL that has no trailing slash", () => {
    import.meta.env.VITE_ARTIFACT_BASE_URL = "https://cdn.example.com";
    expect(artifactUrl("/platform-manifest.json"))
      .toBe("https://cdn.example.com/platform-manifest.json");
  });
});

describe("artifactUrl — route model preservation", () => {
  beforeEach(() => {
    import.meta.env.VITE_ARTIFACT_BASE_URL = "";
  });

  it("preserves /:client/:env/current/:dashboard/:file path structure", () => {
    const clients = ["default", "contexture", "acme"];
    const envs    = ["local", "prod", "staging"];
    for (const client of clients) {
      for (const env of envs) {
        const path = `/${client}/${env}/current/sent_to_udm/summary.json`;
        expect(artifactUrl(path)).toBe(path);
      }
    }
  });

  it("preserves /:client/:env/runs/:runId/:dashboard/:file path structure", () => {
    const path = "/contexture/prod/runs/20260414T150000Z/sent_to_udm/summary.json";
    expect(artifactUrl(path)).toBe(path);
  });

  it("with base URL, absolute URL preserves full path structure", () => {
    import.meta.env.VITE_ARTIFACT_BASE_URL = "https://cdn.example.com";
    const path = "/contexture/prod/runs/20260414T150000Z/sent_to_udm/summary.json";
    expect(artifactUrl(path)).toBe(`https://cdn.example.com${path}`);
  });
});
