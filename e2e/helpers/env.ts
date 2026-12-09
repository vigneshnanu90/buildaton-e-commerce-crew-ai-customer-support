import path from "node:path";

export const ROOT = path.resolve(__dirname, "..", "..");
export const BACKEND = path.join(ROOT, "backend");
export const DATA_DIR = process.env.E2E_DATA_DIR ?? path.join(ROOT, "e2e", ".data");

export const API_PORT = Number(process.env.E2E_API_PORT ?? 8100);
export const UI_PORT = Number(process.env.E2E_UI_PORT ?? 3100);
export const API_URL = `http://localhost:${API_PORT}`;
export const UI_URL = `http://localhost:${UI_PORT}`;

/** The backend's virtualenv Python (override with PYTHON=...). */
export const PYTHON =
  process.env.PYTHON ??
  path.join(BACKEND, ".venv", process.platform === "win32" ? "Scripts/python.exe" : "bin/python");

export const CUSTOMER_EMAIL = "vignesh@example.com";
