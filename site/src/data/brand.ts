import fs from "node:fs";
import path from "node:path";
import yaml from "js-yaml";

const brandPath = path.resolve(process.cwd(), "..", "config", "brand.yaml");
const raw = yaml.load(fs.readFileSync(brandPath, "utf-8")) as Record<string, any>;

export const brand = {
  name: raw.name ?? "SourceProof AI",
  wordmarkLeft: raw.wordmark_left ?? "SourceProof",
  wordmarkAccent: raw.wordmark_accent ?? "AI",
  tagline: raw.tagline ?? "AI news, proven at the source.",
  colors: raw.colors,
  typography: raw.typography,
};
