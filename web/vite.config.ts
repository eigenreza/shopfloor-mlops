import { defineConfig } from "vite";
import react from "@vitejs/plugin-react";

export default defineConfig({
  base: "/shopfloor-mlops/",
  plugins: [react()],
  build: { sourcemap: false, target: "es2020" },
  server: { fs: { allow: [".."] } }, // the architecture diagram is read from ../docs
});
