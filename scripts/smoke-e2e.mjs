/**
 * Smoke checks: health endpoint + in-container domain e2e.
 */
import { spawnSync } from "node:child_process";
import { dirname, join } from "node:path";
import { fileURLToPath } from "node:url";

const root = join(dirname(fileURLToPath(import.meta.url)), "..");
const base = process.env.SMOKE_BASE_URL || "http://127.0.0.1";

async function checkHealth() {
  const url = `${base}/api/health/`;
  const res = await fetch(url);
  if (!res.ok) throw new Error(`health failed: ${res.status}`);
  const data = await res.json();
  if (data.status !== "ok") throw new Error(`health payload invalid: ${JSON.stringify(data)}`);
  console.log("[smoke] health ok");
}

function runDomainSmoke() {
  const result = spawnSync(
    "docker",
    ["compose", "-f", "docker-compose.yml", "exec", "-T", "backend", "python", "manage.py", "smoke_e2e"],
    { cwd: root, stdio: "inherit", shell: process.platform === "win32" },
  );
  if ((result.status ?? 1) !== 0) {
    throw new Error("domain smoke_e2e failed");
  }
  console.log("[smoke] domain flow ok");
}

async function main() {
  await checkHealth();
  runDomainSmoke();
  console.log("[smoke] all checks passed");
}

main().catch((err) => {
  console.error(`[smoke] ${err.message || err}`);
  process.exit(1);
});
