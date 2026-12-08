// Records every walkthrough into evidence/: a video, a trace and screenshots per test, plus an HTML report.
// CI uploads the whole folder; the PR's "How it was verified" links the video.
import { readFileSync } from "node:fs";
import { defineConfig } from "@playwright/test";

const { base_url } = JSON.parse(readFileSync("verify.json", "utf8"));

export default defineConfig({
  testDir: "tests",
  outputDir: "evidence/results",
  reporter: [["list"], ["html", { outputFolder: "evidence/report", open: "never" }]],
  use: {
    baseURL: base_url,
    video: "on",
    trace: "on",
    screenshot: "on",
  },
});
