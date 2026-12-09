import { defineConfig } from "@playwright/test";
import base from "./playwright.config";

/**
 * Records the README demo video (not part of the test suite):
 *   npx playwright test -c playwright.demo.config.ts
 * Same isolated API + UI as the suite (Gmail off, so no email is sent), real CrewAI agents on OpenAI.
 * The video lands in e2e/demo-output/; scripts/make-demo-gif.sh turns it into docs/demo/.
 */
export default defineConfig({
  ...base,
  testDir: "./demo",
  outputDir: "./demo-output",
  reporter: [["list"]],
  retries: 0,
  timeout: 600_000,
  expect: { timeout: 120_000 },
  projects: [
    {
      name: "demo",
      use: {
        baseURL: base.use?.baseURL,
        viewport: { width: 1440, height: 900 },
        video: { mode: "on", size: { width: 1440, height: 900 } },
        // headless, but on the real GPU (D3D11 on Windows), so the 3D home page renders as visitors see it;
        // without these flags headless Chromium uses a software renderer and the page shows its static fallback
        headless: true,
        launchOptions: { args: ["--use-angle=d3d11", "--enable-gpu", "--ignore-gpu-blocklist"] },
      },
    },
  ],
});
