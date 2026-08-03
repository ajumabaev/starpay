/**
 * Ensure root .env exists (copy from .env.example when missing).
 */
import { copyFileSync, existsSync } from "node:fs";
import { envExample, envFile, fail } from "./lib/env.mjs";

if (!existsSync(envFile)) {
  if (!existsSync(envExample)) {
    fail("Missing .env.example");
  }
  copyFileSync(envExample, envFile);
  console.log("[env] Created .env from .env.example");
} else {
  console.log("[env] .env already present");
}
