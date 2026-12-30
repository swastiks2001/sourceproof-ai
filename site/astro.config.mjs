import { defineConfig } from "astro/config";
import sitemap from "@astrojs/sitemap";

export default defineConfig({
  site: "https://swastiks2001.github.io",
  base: "/sourceproof-ai",
  output: "static",
  integrations: [sitemap()],
  build: {
    format: "directory",
  },
});
