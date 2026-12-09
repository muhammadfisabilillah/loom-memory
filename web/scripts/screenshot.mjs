// Capture docs/ui.png with a file selected, so the context panel is populated.
// Usage: node scripts/screenshot.mjs [url] [out]
import puppeteer from "puppeteer-core";
import { existsSync } from "node:fs";

const url = process.argv[2] || "http://127.0.0.1:8000";
const out = process.argv[3] || "../docs/ui.png";
const candidates = [
  "C:/Program Files/Google/Chrome/Application/chrome.exe",
  "C:/Program Files (x86)/Microsoft/Edge/Application/msedge.exe",
  "/usr/bin/google-chrome",
  "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome",
];
const executablePath = candidates.find((path) => existsSync(path));
if (!executablePath) throw new Error("No Chrome or Edge found");

const browser = await puppeteer.launch({
  executablePath,
  headless: "new",
  args: ["--no-first-run", "--disable-gpu"],
});
const page = await browser.newPage();
await page.setViewport({ width: 1400, height: 900, deviceScaleFactor: 1 });
await page.goto(url, { waitUntil: "domcontentloaded", timeout: 15000 });
await page.waitForSelector(".legend-item", { timeout: 15000 });

// Search for a file and open it, so the "Selected" panel has real context.
await page.evaluate(() => {
  const input = document.querySelector(".search input");
  if (input) {
    const setter = Object.getOwnPropertyDescriptor(
      window.HTMLInputElement.prototype,
      "value"
    ).set;
    setter.call(input, "loom/db.py");
    input.dispatchEvent(new Event("input", { bubbles: true }));
  }
});
await new Promise((resolve) => setTimeout(resolve, 1200));
await page.evaluate(() => {
  const items = [...document.querySelectorAll(".results li")];
  const file = items.find((li) => li.textContent.includes("loom/db.py")) || items[0];
  if (file) file.click();
});
await new Promise((resolve) => setTimeout(resolve, 2500));

await page.screenshot({ path: out });
await browser.close();
console.log(`wrote ${out}`);
