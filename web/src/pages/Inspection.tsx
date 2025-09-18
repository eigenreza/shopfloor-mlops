import { useRef, useState } from "react";
import { API, Details, DisabledReason, Gate, Guide, Intro, ReplayTag, Segmented, fmtNum, useData, useParam } from "../lib";

const PRODUCTS = ["pcb1", "capsules", "cashew"] as const;
const SETTINGS = ["fewer_misses", "balanced", "fewer_false_rejects"] as const;
type Product = (typeof PRODUCTS)[number];
type Setting = (typeof SETTINGS)[number];
const PRODUCT_LABEL: Record<Product, string> = { pcb1: "Circuit board", capsules: "Capsules", cashew: "Cashew" };

type Item = { id: string; image: string; heatmap: string; score: number; where: string; truth: string };
type Observed = { count: number; of: number; estimate: number; interval: [number, number] };
type SettingData = { label: string; alpha: number; threshold: number | null; available: boolean; reason: string | null;
  review_band: [number, number] | null; promise: string;
  observed?: { false_reject_rate: Observed; miss_rate: Observed; sent_to_review: { count: number; of: number } } };
type ProductData = { product: Product; name: string; gallery: Item[]; settings: Record<Setting, SettingData>;
  metrics: { image_auroc: number; pixel_aupro: number; reference: { image_auroc: number; pixel_aupro: number; description: string };
    counts: Record<string, number>; cpu_seconds_per_image: number };
  heat_range: [number, number]; bank: { dim: number } };
type Verdict = "good" | "check" | "defect";
const VERDICT: Record<Verdict, string> = { good: "Good ✓", check: "Check by hand ?", defect: "Defect ✕" };

// Above the setting's threshold: rejected (what its promise counts). Just under it, down to
// the next looser setting's threshold: a person checks it. Below: passed.
function verdict(score: number, s: SettingData): Verdict {
  const [lo, hi] = s.review_band ?? [s.threshold!, s.threshold!];
  if (score > hi) return "defect";
  if (score > lo) return "check";
  return "good";
}

const DATA = `${import.meta.env.BASE_URL}data/`;

export function Inspection() {
  const [product, setProduct] = useParam<Product>("product", "pcb1", PRODUCTS);
  const [strict, setStrict] = useParam<Setting>("strictness", "balanced", SETTINGS);
  const d = useData<ProductData>(`inspection/${product}.json`);
  const [open, setOpen] = useState<Item | null>(null);
  return (
    <>
      <Intro what="A camera model checks each product and marks where a defect may be, like an inspector on the production line. The photos are real products with real defects, from a public inspection dataset."
        how="Pick a product and how strict the check should be, then click a photo, or upload your own." />
      <Guide items={[
        <><strong>Each photo</strong> carries the model's verdict: <em>Good ✓</em> (passes), <em>Defect ✕</em> (rejected) or <em>Check by hand ?</em> (a borderline case that goes to a person instead of being decided automatically).</>,
        <><strong>Click a photo</strong> to see it larger with a heatmap on top: dark areas look normal, bright areas are where the model sees a likely defect. The text tells you where the defect probably is.</>,
        <><strong>Strictness</strong> sets the balance between catching defects and keeping good parts. <em>Fewer misses</em> catches more defects but rejects more good parts; <em>Fewer false rejects</em> keeps more good parts but lets more defects through; <em>Balanced</em> sits in between. The line under the buttons states the promise for good parts.</>,
        <><strong>Try your own image</strong> scores a photo of the selected product type right in your browser. The image is not stored.</>,
      ]} />
      <Gate d={d}>{(p) => {
        const options = SETTINGS.map((k) => ({ value: k, label: p.settings[k].label,
          disabled: p.settings[k].available ? undefined : p.settings[k].reason ?? "not available" }));
        const st = p.settings[strict].available ? strict : "balanced";
        const s = p.settings[st];
        return (
          <>
            <div className="controls">
              <Segmented label="Product" value={product} onChange={(v) => { setOpen(null); setProduct(v); }}
                options={PRODUCTS.map((x) => ({ value: x, label: PRODUCT_LABEL[x] }))} />
              <Segmented label="Strictness" value={st} onChange={setStrict} options={options} />
            </div>
            <p className="small">{s.label}: {s.promise}.</p>
            <DisabledReason options={options} label={PRODUCT_LABEL[product]} />
            <ul className="gallery" aria-label={`${PRODUCT_LABEL[product]} test images`}>
              {p.gallery.map((it) => {
                const v = verdict(it.score, s);
                return (
                  <li key={it.id}>
                    <button type="button" onClick={() => setOpen(it)} className={`tile ${v}`}
                      aria-label={`${VERDICT[v]}, score ${it.score}. Open larger`}>
                      <img src={DATA + it.image} alt="" width={256} height={256} loading="lazy" />
                      <span className="verdict">{VERDICT[v]}</span>
                    </button>
                  </li>
                );
              })}
            </ul>
            {open && <Viewer item={open} s={s} p={p} onClose={() => setOpen(null)} />}
            <Upload p={p} s={s} />
            <Details summary="Details: scores, thresholds and the model">
              <p>Image-level AUROC (how well scores separate good from defective images, 1 is perfect): {fmtNum(p.metrics.image_auroc, 3)}. Pixel-level AUPRO (how much of each defect region is marked, up to 30% false marks on good areas): {fmtNum(p.metrics.pixel_aupro, 3)}. A larger reference version ({p.metrics.reference.description}) reaches {fmtNum(p.metrics.reference.image_auroc, 3)} and {fmtNum(p.metrics.reference.pixel_aupro, 3)}.</p>
              <p>Thresholds come from {p.metrics.counts.calibration_good} good images the model never learned from, chosen so that a promised share of good parts at most is rejected (conformal threshold). On the {p.metrics.counts.test_good} good and {p.metrics.counts.test_defective} defective test images:</p>
              <table className="compare small">
                <thead><tr><th scope="col">Setting</th><th scope="col">Good parts rejected</th><th scope="col">Defects passed</th><th scope="col">Sent to review</th></tr></thead>
                <tbody>{SETTINGS.map((k) => {
                  const x = p.settings[k];
                  return (
                    <tr key={k}><th scope="row">{x.label}</th>
                      {x.observed ? (<>
                        <td>{x.observed.false_reject_rate.count} of {x.observed.false_reject_rate.of} ({fmtNum(x.observed.false_reject_rate.interval[0] * 100, 0)}% to {fmtNum(x.observed.false_reject_rate.interval[1] * 100, 0)}%)</td>
                        <td>{x.observed.miss_rate.count} of {x.observed.miss_rate.of} ({fmtNum(x.observed.miss_rate.interval[0] * 100, 0)}% to {fmtNum(x.observed.miss_rate.interval[1] * 100, 0)}%)</td>
                        <td>{x.observed.sent_to_review.count} of {x.observed.sent_to_review.of}</td></>
                      ) : <td colSpan={3}>Unavailable: {x.reason}</td>}
                    </tr>);
                })}</tbody>
              </table>
              <p className="small">Ranges are 95% intervals from resampling images. The promise holds for good parts like the calibration parts; if production changes, the observed rate can differ, as it does for the circuit boards here.</p>
              <h3>Review queue</h3>
              <p>Parts scored above the setting's threshold are rejected as defects. Parts scored just under it, down to the threshold of the next looser setting, are marked "Check by hand" and go to a person instead of being passed automatically. In this gallery: {p.gallery.filter((g) => verdict(g.score, s) === "check").length} of {p.gallery.length}.</p>
              <p>Model card: <a href="https://github.com/eigenreza/shopfloor-mlops/blob/main/docs/model-cards/inspection.md">inspection model</a>. Images: VisA (Amazon Science), CC BY 4.0.</p>
            </Details>
          </>
        );
      }}</Gate>
    </>
  );
}

function Viewer({ item, s, p, onClose }: { item: Item; s: SettingData; p: ProductData; onClose: () => void }) {
  const [heat, setHeat] = useState(true);
  const v = verdict(item.score, s);
  const sentence = v === "good" ? "No defect found." : `Defect likely ${item.where}.`;
  return (
    <div className="viewer card" role="dialog" aria-label="Image viewer">
      <img src={DATA + (heat ? item.heatmap : item.image)} width={384} height={384}
        alt={`${VERDICT[v]}: ${sentence}`} />
      <div>
        <p><strong>{VERDICT[v]}</strong> <ReplayTag /></p>
        <p>{sentence} Score {fmtNum(item.score, 2)}, threshold {fmtNum(s.threshold, 2)}.</p>
        <label className="check"><input type="checkbox" checked={heat} onChange={(e) => setHeat(e.target.checked)} /> Show heatmap</label>
        <p className="small muted">Heatmap: darker means less likely defect, brighter means more likely defect.</p>
        <Details summary="Details"><p>Ground truth from the dataset: {item.truth}. Product: {p.name}.</p></Details>
        <button type="button" className="link" onClick={onClose}>Close</button>
      </div>
    </div>
  );
}

function Upload({ p, s }: { p: ProductData; s: SettingData }) {
  const input = useRef<HTMLInputElement>(null);
  const [state, setState] = useState<{ kind: "idle" } | { kind: "busy"; msg: string } | { kind: "error"; msg: string } |
    { kind: "done"; img: string; score: number; where: string; how: string }>({ kind: "idle" });
  async function go(file: File) {
    if (file.size > 2 * 1024 * 1024) return setState({ kind: "error", msg: "Please choose an image under 2 MB." });
    setState({ kind: "busy", msg: "Loading the model in your browser" });
    try {
      const m = await import("../inspect");
      const r = await m.scoreInBrowser(file, p.product, p.bank.dim);
      setState({ kind: "done", img: m.overlay(r.canvas, r.heat, p.heat_range), score: r.score, where: m.where(r.heat),
        how: `Scored in your browser in ${fmtNum(r.ms / 1000, 1)} s.` });
    } catch {
      setState({ kind: "busy", msg: "Waking the service, this can take up to a minute." });
      try {
        const fd = new FormData();
        fd.append("product", p.product);
        fd.append("setting", "balanced");
        fd.append("image", file);
        const r = await fetch(`${API}/inspect`, { method: "POST", body: fd, signal: AbortSignal.timeout(90000) });
        if (!r.ok) throw new Error(String(r.status));
        const j = await r.json();
        setState({ kind: "done", img: j.heatmap_png, score: j.score, where: j.where, how: "Scored by the service." });
      } catch {
        setState({ kind: "error", msg: "The image could not be scored right now. The gallery above still works." });
      }
    }
  }
  return (
    <div className="upload">
      <button type="button" className="link" onClick={() => input.current?.click()}>Try your own image</button>
      <input ref={input} type="file" accept="image/*" hidden onChange={(e) => e.target.files?.[0] && go(e.target.files[0])} />
      <span className="small muted"> JPEG or PNG up to 2 MB, scored as a {p.name.toLowerCase()}.</span>
      {state.kind === "busy" && <p role="status" className="muted">{state.msg}</p>}
      {state.kind === "error" && <p role="alert">{state.msg}</p>}
      {state.kind === "done" && (() => {
        const v = verdict(state.score, s);
        return (
          <div className="viewer card">
            <img src={state.img} width={256} height={256} alt={`${VERDICT[v]}, ${v === "good" ? "no defect found" : `defect likely ${state.where}`}`} />
            <div><p><strong>{VERDICT[v]}</strong></p>
              <p>{v === "good" ? "No defect found." : `Defect likely ${state.where}.`} Score {fmtNum(state.score, 2)}, threshold {fmtNum(s.threshold, 2)}.</p>
              <p className="small muted">{state.how} The image is not stored.</p></div>
          </div>);
      })()}
    </div>
  );
}
