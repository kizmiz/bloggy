import { defineConfig } from "@playwright/test";
import os from "node:os";
import path from "node:path";

const port = 7391;
const home = path.join(os.tmpdir(), "bloggy-e2e-home");

export default defineConfig({
  testDir: "./e2e",
  timeout: 60_000,
  fullyParallel: false,
  workers: 1,
  use: {
    baseURL: `http://127.0.0.1:${port}`,
    channel: "chrome",
    headless: true,
    trace: "retain-on-failure",
  },
  webServer: {
    command: `rm -rf "${home}" && BLOGGY_HOME="${home}" BLOGGY_IGNORE_DOTENV=1 BLOGGY_DISABLE_TELEGRAM=1 BLOGGY_DISABLE_SCHEDULER=1 PYTHON_KEYRING_BACKEND=keyring.backends.fail.Keyring ../.venv/bin/python ../tests/fake_daemon.py ${port}`,
    url: `http://127.0.0.1:${port}/health`,
    reuseExistingServer: false,
    timeout: 30_000,
  },
});
