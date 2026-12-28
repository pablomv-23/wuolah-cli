import fs from "fs";
import { initSync, clean_pdf } from "./gulagcleaner_wasm.js";

const [, , inputPath, outputPath] = process.argv;
if (!inputPath || !outputPath) {
  console.error("Usage: node clean.mjs <input.pdf> <output.pdf>");
  process.exit(2);
}

const wasmBytes = fs.readFileSync(
  new URL("./gulagcleaner_wasm_bg.wasm", import.meta.url)
);
initSync(wasmBytes);

const inputBytes = new Uint8Array(fs.readFileSync(inputPath));
let cleaned;
try {
  cleaned = clean_pdf(inputBytes, false);
} catch {
  cleaned = clean_pdf(inputBytes, true);
}

fs.writeFileSync(outputPath, cleaned);
