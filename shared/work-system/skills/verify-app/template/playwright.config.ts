// Records every walkthrough into evidence/: a video, a trace and screenshots per test, plus an HTML report.
// CI uploads the whole folder; the PR's "How it was verified" links the video.
import { defineConfig } from "@playwright/test";

export default defineConfig({
  testDir: "tests",
  outputDir: "evidence/results",
  reporter: [["list"], ["html", { outputFolder: "evidence/report", open: "never" }]],
  use: {
    baseURL: process.env.BASE_URL ?? "http://127.0.0.1:8765",
    video: "on",
    trace: "on",
    screenshot: "on",
  },
});
