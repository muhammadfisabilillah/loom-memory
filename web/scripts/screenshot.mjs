// Capture docs/ui.png from the running app with the installed Chrome.
// Usage: node scripts/screenshot.mjs [url] [out]
import puppeteer from "puppeteer-core";

const url = process.argv[2] || "http://127.0.0.1:8000";
const out = process.argv[3] || "../docs/ui.png";
const candidates = [
  "C:/Program Files/Google/Chrome/Application/chrome.exe",
  "C:/Program Files (x86)/Microsoft/Edge/Application/msedge.exe",
  "/usr/bin/google-chrome",
  "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome",
];
const { existsSync } = await import("node:fs");
const executablePath = candidates.find((path) => existsSync(path));
if (!executablePath) throw new Error("No Chrome or Edge found");

const browser = await puppeteer.launch({
  executablePath,
  headless: "new",
  args: ["--no-first-run", "--disable-gpu"],
});
const page = await browser.newPage();
await page.setViewport({ width: 1400, height: 900, deviceScaleFactor: 1 });
await page.goto(url, { waitUntil: "networkidle0" });
await page.waitForSelector(".legend-item");
await new Promise((resolve) => setTimeout(resolve, 2500));
await page.screenshot({ path: out });
await browser.close();
console.log(`wrote ${out}`);
