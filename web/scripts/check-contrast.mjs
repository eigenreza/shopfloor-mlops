// Contrast test over the colour tokens (WCAG 2.2 AA): text at least 4.5:1, chart marks and
// controls at least 3:1, against the page background and white cards.
const BG = "#FAFAF9";
const CARD = "#FFFFFF";

const text = {
  text: "#1C1C1A", "secondary text": "#57534E", accent: "#1D4E89",
  "status normal": "#1B7F4B", "status alarm": "#B42318", "late text": "#8A5200",
};
const marks = {
  "status warning": "#B26A00", Rules: "#D55E00", "Anomaly model": "#0072B2", "Early warning": "#009E73",
  "control border": "#78716C", "input border": "#78716C", "failure hatch": "#57534E",
};

function lum(hex) {
  const c = [1, 3, 5].map((i) => parseInt(hex.slice(i, i + 2), 16) / 255)
    .map((v) => (v <= 0.03928 ? v / 12.92 : ((v + 0.055) / 1.055) ** 2.4));
  return 0.2126 * c[0] + 0.7152 * c[1] + 0.0722 * c[2];
}
function ratio(a, b) {
  const [x, y] = [lum(a), lum(b)].sort((p, q) => q - p);
  return (x + 0.05) / (y + 0.05);
}

let failed = 0;
for (const [bgName, bg] of [["page", BG], ["card", CARD]]) {
  for (const [name, c] of Object.entries(text)) {
    const r = ratio(c, bg);
    const ok = r >= 4.5;
    if (!ok) failed++;
    console.log(`${ok ? "ok  " : "FAIL"} text  ${name.padEnd(16)} on ${bgName}: ${r.toFixed(2)}:1`);
  }
  for (const [name, c] of Object.entries(marks)) {
    const r = ratio(c, bg);
    const ok = r >= 3;
    if (!ok) failed++;
    console.log(`${ok ? "ok  " : "FAIL"} mark  ${name.padEnd(16)} on ${bgName}: ${r.toFixed(2)}:1`);
  }
}
// selected segment: white text on the text colour
const sel = ratio("#FFFFFF", "#1C1C1A");
console.log(`${sel >= 4.5 ? "ok  " : "FAIL"} selected segment text: ${sel.toFixed(2)}:1`);
if (sel < 4.5) failed++;
process.exit(failed ? 1 : 0);
