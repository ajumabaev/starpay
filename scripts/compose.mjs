/**
 * Thin docker compose wrapper with prod/dev/proxy/ci overlays.
 *
 *   node scripts/compose.mjs prod up -d --build     # host :80 (tunnel / standalone)
 *   node scripts/compose.mjs proxy up -d --build    # behind caddy-proxy (VPS)
 *   node scripts/compose.mjs ci config
 *   node scripts/compose.mjs bare down
 */
import { spawnSync } from "node:child_process";
import { dirname, join } from "node:path";
import { fileURLToPath } from "node:url";

const root = join(dirname(fileURLToPath(import.meta.url)), "..");
const mode = process.argv[2];
const passthrough = process.argv.slice(3);

if (!mode || !["prod", "dev", "proxy", "ci", "bare"].includes(mode)) {
  console.error("Usage: node scripts/compose.mjs <prod|dev|proxy|ci|bare> [docker compose args...]");
  process.exit(1);
}

const files = ["-f", "docker-compose.yml"];
if (mode === "prod") {
  files.push("-f", "docker-compose.prod.yml");
} else if (mode === "proxy") {
  files.push("-f", "docker-compose.prod.yml", "-f", "docker-compose.proxy.yml");
} else if (mode === "dev") {
  files.push("-f", "docker-compose.dev.yml");
} else if (mode === "ci") {
  files.push("-f", "docker-compose.ci.yml");
}

// `bot` uses profiles: ["bot"] — without the profile, compose ignores it on down/ps/logs
// (container stays up and holds starpay_default → "Network … still in use").
const composeVerb = passthrough.find((arg) => !arg.startsWith("-"));
const needsBotProfile = ["down", "stop", "rm", "kill", "ps", "logs"].includes(composeVerb || "");
const alreadyHasBotProfile = passthrough.some(
  (arg, i) => arg === "bot" && passthrough[i - 1] === "--profile",
);
const profileArgs =
  needsBotProfile && !alreadyHasBotProfile ? ["--profile", "bot"] : [];

const args = ["compose", ...files, ...profileArgs, ...passthrough];
const result = spawnSync("docker", args, {
  cwd: root,
  stdio: "inherit",
  shell: process.platform === "win32",
});

if (result.error) {
  console.error(`Failed to run docker: ${result.error.message}`);
  process.exit(1);
}

process.exit(result.status ?? 1);
