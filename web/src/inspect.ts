// Scores an uploaded image in the browser with the exported detector (ONNX Runtime Web).
// The runtime and the model load only when a visitor uploads an image.
import magma from "./magma.json";

const BASE = `${import.meta.env.BASE_URL}models/`;
const SIZE = 256;
const MEAN = [0.485, 0.456, 0.406];
const STD = [0.229, 0.224, 0.225];

type Session = { run: (feeds: Record<string, unknown>) => Promise<Record<string, { data: Float32Array }>> };
let session: Promise<{ ort: typeof import("onnxruntime-web"); s: Session }> | null = null;
const banks = new Map<string, Promise<Float32Array>>();

async function getSession() {
  session ??= (async () => {
    const ort = await import("onnxruntime-web/wasm");
    ort.env.wasm.numThreads = 1;
    const s = (await ort.InferenceSession.create(`${BASE}detector.onnx`, { executionProviders: ["wasm"] })) as unknown as Session;
    return { ort: ort as unknown as typeof import("onnxruntime-web"), s };
  })();
  return session;
}

function bank(product: string) {
  if (!banks.has(product)) {
    banks.set(product, fetch(`${BASE}bank_${product}.bin`).then((r) => {
      if (!r.ok) throw new Error("bank");
      return r.arrayBuffer();
    }).then((b) => new Float32Array(b)));
  }
  return banks.get(product)!;
}

export async function imageToCanvas(file: File): Promise<HTMLCanvasElement> {
  const bmp = await createImageBitmap(file);
  const c = document.createElement("canvas");
  c.width = SIZE;
  c.height = SIZE;
  const g = c.getContext("2d")!;
  g.imageSmoothingQuality = "high";
  g.drawImage(bmp, 0, 0, SIZE, SIZE);
  return c;
}

export async function scoreInBrowser(file: File, product: string, dim: number) {
  const t0 = performance.now();
  const canvas = await imageToCanvas(file);
  const px = canvas.getContext("2d")!.getImageData(0, 0, SIZE, SIZE).data;
  const x = new Float32Array(3 * SIZE * SIZE);
  for (let i = 0; i < SIZE * SIZE; i++) {
    for (let c = 0; c < 3; c++) x[c * SIZE * SIZE + i] = (px[i * 4 + c] / 255 - MEAN[c]) / STD[c];
  }
  const [{ ort, s }, b] = await Promise.all([getSession(), bank(product)]);
  const out = await s.run({
    image: new ort.Tensor("float32", x, [1, 3, SIZE, SIZE]),
    bank: new ort.Tensor("float32", b, [b.length / dim, dim]),
  });
  return { score: out.score.data[0], heat: out.heatmap.data as Float32Array, canvas, ms: performance.now() - t0 };
}

export function where(heat: Float32Array): string {
  let best = 0;
  for (let i = 1; i < heat.length; i++) if (heat[i] > heat[best]) best = i;
  const y = Math.floor(best / SIZE), x = best % SIZE;
  const v = y < SIZE / 3 ? "top" : y > (2 * SIZE) / 3 ? "bottom" : "middle";
  const h = x < SIZE / 3 ? "left" : x > (2 * SIZE) / 3 ? "right" : "centre";
  if (v === "middle" && h === "centre") return "near the centre";
  if (v === "middle") return `near the ${h} edge`;
  if (h === "centre") return `near the ${v} edge`;
  return `near the ${v} ${h}`;
}

export function overlay(canvas: HTMLCanvasElement, heat: Float32Array, range: [number, number], alpha = 0.4): string {
  const g = canvas.getContext("2d")!;
  const img = g.getImageData(0, 0, SIZE, SIZE);
  const lut = magma as number[][];
  for (let i = 0; i < SIZE * SIZE; i++) {
    const grey = 0.8 * (0.299 * img.data[i * 4] + 0.587 * img.data[i * 4 + 1] + 0.114 * img.data[i * 4 + 2]);
    const n = Math.max(0, Math.min(1, (heat[i] - range[0]) / Math.max(range[1] - range[0], 1e-6)));
    const col = lut[Math.round(n * 255)];
    for (let c = 0; c < 3; c++) img.data[i * 4 + c] = grey * (1 - alpha) + col[c] * alpha;
  }
  const out = document.createElement("canvas");
  out.width = SIZE;
  out.height = SIZE;
  out.getContext("2d")!.putImageData(img, 0, 0);
  return out.toDataURL("image/png");
}
