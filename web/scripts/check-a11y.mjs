// axe-core on every tab and view, at laptop and phone widths. Fails on any serious or critical
// violation. Starts `vite preview` unless SFM_SITE_URL points at a running site.
import { spawn } from "node:child_process";
import { chromium } from "playwright";
import { AxeBuilder } from "@axe-core/playwright";

const BASE = process.env.SFM_SITE_URL ?? "http://localhost:4174/shopfloor-mlops/";
const PAGES = [
  "?tab=overview", "?tab=health&period=7d&approach=rules", "?tab=health&period=test2020&approach=anomaly",
  "?tab=health&period=test2022&approach=early", "?tab=inspection&product=pcb1",
  "?tab=inspection&product=cashew&strictness=fewer_false_rejects", "?tab=energy", "?tab=energy&flex=high", "?tab=assistant",
  "?tab=platform&view=pipelines", "?tab=platform&view=quality", "?tab=platform&view=models",
  "?tab=platform&view=deployments", "?tab=platform&view=audit&audit=sample", "?tab=how", "?tab=data",
];
const SIZES = { laptop: { width: 1440, height: 900 }, phone: { width: 375, height: 812 } };

let server;
if (!process.env.SFM_SITE_URL) {
  server = spawn("npx", ["vite", "preview", "--port", "4174", "--strictPort"], { shell: true, stdio: "ignore" });
  await new Promise((r) => setTimeout(r, 2500));
}
const browser = await chromium.launch();
let failed = 0;
try {
  for (const [size, viewport] of Object.entries(SIZES)) {
    const context = await browser.newContext({ viewport });
    const page = await context.newPage();
    for (const p of PAGES) {
      await page.goto(BASE + p, { waitUntil: "networkidle" });
      await page.waitForTimeout(300);
      // open every "Details" so hidden content is checked too
      await page.evaluate(() => document.querySelectorAll("details").forEach((d) => { d.open = true; }));
      await page.waitForTimeout(300);
      const r = await new AxeBuilder({ page }).withTags(["wcag2a", "wcag2aa", "wcag21a", "wcag21aa", "wcag22aa"]).analyze();
      const bad = r.violations.filter((v) => v.impact === "serious" || v.impact === "critical");
      failed += bad.length;
      console.log(`${bad.length ? "FAIL" : "ok  "} ${size.padEnd(6)} ${p}${bad.length ? ": " + bad.map((v) => `${v.id} (${v.nodes.length})`).join(", ") : ""}`);
    }
    await context.close();
  }
} finally {
  await browser.close();
  if (server) server.kill();
}
process.exit(failed ? 1 : 0);
