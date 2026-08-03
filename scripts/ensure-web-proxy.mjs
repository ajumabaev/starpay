/**
 * Ensure the shared parent-proxy Docker network exists.
 * Cross-platform (Windows / Linux / macOS).
 */
import { spawnSync } from "node:child_process";

const inspect = spawnSync("docker", ["network", "inspect", "web-proxy"], {
  encoding: "utf8",
  shell: process.platform === "win32",
});

if ((inspect.status ?? 1) === 0) {
  process.exit(0);
}

const create = spawnSync("docker", ["network", "create", "web-proxy"], {
  stdio: "inherit",
  shell: process.platform === "win32",
});

process.exit(create.status ?? 1);
