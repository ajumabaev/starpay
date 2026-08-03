/**
 * Interactive createsuperuser against the running Docker backend.
 * Superusers are CLI-only — admin panel cannot create them.
 */
import { spawnSync } from "node:child_process";
import { fail, root } from "./lib/env.mjs";

function compose(args, { stdio = "inherit" } = {}) {
  return spawnSync("docker", ["compose", "-f", "docker-compose.yml", ...args], {
    cwd: root,
    stdio,
    shell: process.platform === "win32",
    encoding: "utf8",
  });
}

function backendRunning() {
  const result = compose(["ps", "--status", "running", "--services"], { stdio: "pipe" });
  if (result.status !== 0) return false;
  const services = (result.stdout || "")
    .split(/\r?\n/)
    .map((s) => s.trim())
    .filter(Boolean);
  return services.includes("backend");
}

if (!backendRunning()) {
  fail(
    "Backend container is not running.\n" +
      "Start the stack first: npm run up:dev   (or npm run up)\n" +
      "Then retry: npm run createsuperuser",
  );
}

// Always allocate a TTY for prompts — Django skips creation when stdin is not a TTY.
const result = compose(["exec", "-it", "backend", "python", "manage.py", "createsuperuser"]);

if (result.error) {
  fail(`Failed to run docker: ${result.error.message}`);
}

if (result.status !== 0) {
  fail(
    "createsuperuser failed or was interrupted.\n" +
      "Tips:\n" +
      "  • Run from a real terminal (PowerShell / Windows Terminal), not a piped script\n" +
      "  • Wait for the prompts — Django startup can take a few seconds",
  );
}

process.exit(0);
