#!/usr/bin/env node
/**
 * Local UI design mode: Next.js only, mock API, no Docker/Telegram/backend.
 * Hot-reloads on file changes → http://localhost:3001
 *
 * Uses a separate Next distDir (`.next-design`) and port 3001 so it never
 * collides with `npm run up:dev` (Docker frontend on :3000, real API).
 */
import { spawn } from "node:child_process";
import net from "node:net";
import path from "node:path";
import { fileURLToPath } from "node:url";

const root = path.resolve(path.dirname(fileURLToPath(import.meta.url)), "..");
const frontend = path.join(root, "frontend");
const PORT = Number(process.env.DESIGN_UI_PORT || 3001);

function portFree(port) {
  return new Promise((resolve) => {
    const server = net.createServer();
    server.once("error", () => resolve(false));
    server.once("listening", () => {
      server.close(() => resolve(true));
    });
    server.listen(port, "0.0.0.0");
  });
}

const free = await portFree(PORT);
if (!free) {
  console.error(
    `[dev:ui] Port ${PORT} is already in use.\n` +
      `  If Docker frontend is running, keep it on :3000 and free :${PORT},\n` +
      `  or set DESIGN_UI_PORT=<free-port>.\n` +
      `  Tip: open http://localhost:${PORT} for mocks — NOT :3000 (that is up:dev).`,
  );
  process.exit(1);
}

console.log(
  `[dev:ui] Design mode (mocks) → http://localhost:${PORT}\n` +
    `         Docker up:dev stays on http://localhost:3000 with real API.`,
);

const env = {
  ...process.env,
  NEXT_PUBLIC_DESIGN_MODE: "1",
  // Avoid accidental rewrite traffic to a dead backend container hostname.
  API_INTERNAL_URL: process.env.API_INTERNAL_URL || "http://127.0.0.1:9/api",
  PORT: String(PORT),
};

const child = spawn("npm", ["run", "design", "--", "-p", String(PORT)], {
  cwd: frontend,
  env,
  stdio: "inherit",
  shell: true,
});

child.on("exit", (code, signal) => {
  if (signal) process.kill(process.pid, signal);
  process.exit(code ?? 1);
});
