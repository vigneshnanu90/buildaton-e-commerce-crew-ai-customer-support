import { defineConfig, devices } from "@playwright/test";
import { API_PORT, API_URL, DATA_DIR, PYTHON, UI_PORT, UI_URL } from "./helpers/env";

/**
 * Starts its own FastAPI (port 8100) and Next.js (port 3100) against an isolated data folder
 * (e2e/.data), so the suite never touches backend/data or servers you already have running.
 *
 *   api    : FastAPI routes (CRUD, validation, errors), no browser, no LLM
 *   agents : POST /api/chat with the real CrewAI agents on OpenAI (needs OPENAI_API_KEY in backend/.env)
 *   ui     : the Next.js UI in a browser, wired to the real backend
 */
export default defineConfig({
  testDir: "./tests",
  metadata: { browser: process.env.PW_CHANNEL ? `Google Chrome (channel ${process.env.PW_CHANNEL})` : "Chromium (Playwright)" },
  fullyParallel: false,
  workers: 1, // every test shares one set of xlsx files
  timeout: 90_000,
  expect: { timeout: 15_000 },
  reporter: [
    ["list"],
    ["json", { outputFile: "results/results.json" }],
    ["html", { outputFolder: "playwright-report", open: "never" }],
  ],
  use: {
    baseURL: UI_URL,
    trace: "retain-on-failure",
    screenshot: "only-on-failure",
  },
  projects: [
    { name: "api", testDir: "./tests/api", use: { baseURL: API_URL } },
    // LLM replies vary from run to run: one retry absorbs a rare off-script answer, and the report shows it as flaky
    { name: "agents", testDir: "./tests/agents", retries: 1, timeout: 150_000, use: { baseURL: API_URL } },
    {
      name: "ui",
      testDir: "./tests/ui",
      retries: 1,
      timeout: 150_000,
      use: {
        ...devices["Desktop Chrome"],
        viewport: { width: 1440, height: 1000 },
        // PW_CHANNEL=chrome uses an installed Google Chrome instead of `npx playwright install chromium`
        ...(process.env.PW_CHANNEL ? { channel: process.env.PW_CHANNEL } : {}),
      },
    },
  ],
  webServer: [
    {
      // reset the e2e data, then start the API on it. Gmail is switched off so no real email is sent.
      command: `"${PYTHON}" scripts/seed_data.py --reset && "${PYTHON}" -m uvicorn app.main:app --port ${API_PORT}`,
      cwd: "../backend",
      url: `${API_URL}/health`,
      timeout: 180_000,
      reuseExistingServer: false,
      env: {
        DATA_DIR,
        CORS_ORIGINS: `${UI_URL},http://127.0.0.1:${UI_PORT}`,
        GMAIL_USER: "",
        GMAIL_APP_PASSWORD: "",
        SUPPORT_INBOX: "", // with no inbox no email is sent (MCP or SMTP): tickets are "queued"
        CHAT_ENGINE: "agents",
        // the suite sends chats and uploads much faster than a person; the limits have their own pytest tests
        RATE_LIMIT_CHAT_PER_MIN: "0",
        RATE_LIMIT_UPLOADS_PER_MIN: "0",
        // the agent tests ask "Where is order NV…?" to test the agents; the instant (no-LLM) answer has pytest tests
        QUICK_ORDER_STATUS: "false",
        PYTHONIOENCODING: "utf-8",
      },
    },
    {
      // production build of the UI, pointed at the e2e API
      command: `npx next build && npx next start -p ${UI_PORT}`,
      cwd: "../frontend",
      url: UI_URL,
      timeout: 400_000,
      reuseExistingServer: false,
      env: {
        NEXT_DIST_DIR: ".next-e2e",
        NEXT_PUBLIC_USE_MOCK: "false",
        NEXT_PUBLIC_API_BASE_URL: API_URL,
      },
    },
  ],
});
