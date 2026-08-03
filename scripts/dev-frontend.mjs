#!/usr/bin/env node
/**
 * Local UI design mode: Next.js only, mock API, no Docker/Telegram/backend.
 * Hot-reloads on file changes → http://localhost:3000
 *
 * Uses a separate Next distDir (`.next-design`) so it never poisons `npm run up:dev`.
 * Do not run this while docker frontend is bound to :3000.
 */
import { spawn } from "node:child_process";
import path from "node:path";
import { fileURLToPath } from "node:url";

const root = path.resolve(path.dirname(fileURLToPath(import.meta.url)), "..");
const frontend = path.join(root, "frontend");

const env = {
  ...process.env,
  NEXT_PUBLIC_DESIGN_MODE: "1",
  // Avoid accidental rewrite traffic to a dead backend container hostname.
  API_INTERNAL_URL: process.env.API_INTERNAL_URL || "http://127.0.0.1:9/api",
};

const child = spawn("npm", ["run", "design"], {
  cwd: frontend,
  env,
  stdio: "inherit",
  shell: true,
});

child.on("exit", (code, signal) => {
  if (signal) process.kill(process.pid, signal);
  process.exit(code ?? 1);
});
