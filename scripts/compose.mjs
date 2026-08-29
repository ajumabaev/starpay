/**
 * Thin docker compose wrapper with prod/dev/proxy/ci overlays.
 *
 *   node scripts/compose.mjs prod up -d --build     # host :80 (tunnel / standalone)
 *   node scripts/compose.mjs proxy up -d --build    # behind caddy-proxy (VPS)
 *   node scripts/compose.mjs ci config
 *   node scripts/compose.mjs bare down
 *
 * Bot uses profiles: ["bot"] so default `up` does not start it (admin Start bot
 * does). Profiled services are also skipped by `up --build`, so we explicitly
 * build the bot image whenever `--build` is requested — otherwise admin fails
 * with "No such image: starpay-bot:local".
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

function runDocker(args) {
  const result = spawnSync("docker", args, {
    cwd: root,
    stdio: "inherit",
    shell: process.platform === "win32",
  });
  if (result.error) {
    console.error(`Failed to run docker: ${result.error.message}`);
    process.exit(1);
  }
  if ((result.status ?? 1) !== 0) {
    process.exit(result.status ?? 1);
  }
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

// Ensure starpay-bot:local exists for admin Start bot (image is not built by default up).
const wantsBuild = passthrough.includes("--build") || passthrough.includes("--build=true");
if (composeVerb === "up" && wantsBuild && mode !== "ci") {
  console.log("[compose] Building bot image (profile bot; not started)…");
  runDocker(["compose", ...files, "--profile", "bot", "build", "bot"]);
}

runDocker(["compose", ...files, ...profileArgs, ...passthrough]);
process.exit(0);
