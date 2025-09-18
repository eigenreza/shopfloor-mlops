// Size budgets: JavaScript under 500 KB compressed (excluding the ONNX runtime and model),
// and each tab's first data load under 300 KB compressed.
import { readFileSync, readdirSync, existsSync } from "node:fs";
import { join } from "node:path";
import { gzipSync } from "node:zlib";

const dist = new URL("../dist/", import.meta.url).pathname.replace(/^\/([A-Z]:)/, "$1");
const gz = (p) => gzipSync(readFileSync(p)).length;
let failed = 0;

const assets = join(dist, "assets");
const js = readdirSync(assets).filter((f) => f.endsWith(".js") && !f.startsWith("ort"));
const jsTotal = js.reduce((s, f) => s + gz(join(assets, f)), 0);
console.log(`JavaScript (compressed, without the ONNX runtime): ${(jsTotal / 1024).toFixed(1)} KB (budget 500 KB)`);
if (jsTotal > 500 * 1024) failed++;

const data = join(dist, "data");
const firstLoad = {
  Overview: ["manifest.json", "overview/status.json", "overview/health_7d.json"],
  "Machine health": ["manifest.json", "health/test2020_rules.json", "health/test2020_table.json"],
  Inspection: ["manifest.json", "inspection/pcb1.json"],
  Assistant: ["manifest.json", "assistant/details.json"],
  Platform: ["manifest.json", "platform/pipelines.json", "platform/slos.json", "overview/status.json"],
};
if (existsSync(data)) {
  const man = JSON.parse(readFileSync(join(data, "manifest.json"), "utf8"));
  for (const [tab, files] of Object.entries(firstLoad)) {
    let total = files.reduce((s, f) => s + gz(join(data, f)), 0);
    if (tab === "Inspection") {
      const p = JSON.parse(readFileSync(join(data, "inspection/pcb1.json"), "utf8"));
      total += p.gallery.reduce((s, g) => s + readFileSync(join(data, g.image)).length, 0);
    }
    const ok = total <= 300 * 1024;
    if (!ok) failed++;
    console.log(`${ok ? "ok  " : "FAIL"} ${tab}: first data load ${(total / 1024).toFixed(1)} KB (budget 300 KB)`);
  }
  console.log(`published data files: ${Object.keys(man.files).length}`);
} else {
  console.log("no published data in dist; data budgets skipped");
}
process.exit(failed ? 1 : 0);
