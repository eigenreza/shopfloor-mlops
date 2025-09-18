// Full-page screenshots of every tab at 1440 and 375 px for review: node scripts/screenshots.mjs <out-dir>
import { chromium } from "playwright";
const base = process.env.SFM_SITE_URL ?? "http://localhost:4173/shopfloor-mlops/";
const pages = { overview: "?tab=overview", health: "?tab=health&period=test2020&approach=rules", inspection: "?tab=inspection",
  energy: "?tab=energy", assistant: "?tab=assistant", platform: "?tab=platform", how: "?tab=how" };
const out = process.argv[2];
const b = await chromium.launch();
for (const [size, vp] of [["1440", { width: 1440, height: 900 }], ["375", { width: 375, height: 812 }]]) {
  const ctx = await b.newContext({ viewport: vp });
  const p = await ctx.newPage();
  for (const [name, q] of Object.entries(pages)) {
    await p.goto(base + q, { waitUntil: "networkidle" });
    await p.waitForTimeout(400);
    await p.screenshot({ path: `${out}/${name}-${size}.png`, fullPage: true });
  }
  await ctx.close();
}
await b.close();
console.log("done");
