import type { APIRoute } from "astro";
import { ISSUES } from "../data/site-data";

export const GET: APIRoute = () => {
  const site = "https://swastiks2001.github.io/sourceproof-ai";
  const items = ISSUES.map(
    (i) => `<item>
      <title>No. ${i.number}: ${i.headline}</title>
      <link>${site}/archive/${i.slug}/</link>
      <guid>${site}/archive/${i.slug}/</guid>
      <pubDate>${new Date(i.date + "T01:37:00Z").toUTCString()}</pubDate>
      <description>${i.verifiedCount} verified, ${i.droppedCount} dropped.</description>
    </item>`,
  ).join("\n");

  const xml = `<?xml version="1.0" encoding="UTF-8"?>
<rss version="2.0"><channel>
  <title>SourceProof AI</title>
  <link>${site}/</link>
  <description>AI news, proven at the source.</description>
  ${items}
</channel></rss>`;

  return new Response(xml, { headers: { "Content-Type": "application/xml; charset=utf-8" } });
};
