import fs from "node:fs";
import path from "node:path";

export interface IssueStory {
  id: string;
  title: string;
  category: string;
  signalScore: number;
  signalLabel: string;
  blurb: string;
  lensEngineer?: string;
  receipts: { label: string; url: string }[];
  updateSince?: string;
}

export interface RejectedClaim {
  source: string;
  claim: string;
  reason: string;
  tag: string;
}

export interface IssueRecord {
  slug: string;
  number: string;
  date: string;
  displayDate: string;
  headline: string;
  verifiedCount: number;
  selfReportedCount: number;
  rumorCount: number;
  droppedCount: number;
  readMinutes: number;
  stories: IssueStory[];
  rejectedClaims: RejectedClaim[];
}

function formatDisplayDate(iso: string): string {
  const d = new Date(`${iso}T00:00:00Z`);
  if (Number.isNaN(d.getTime())) return iso;
  return d.toLocaleDateString("en-GB", { day: "2-digit", month: "short", year: "numeric", timeZone: "UTC" }).toUpperCase();
}

// Loads ONLY real JSON issues written by the pipeline into `site/src/content/issues/`.
// Returns an empty list honestly when no issues have been published yet.
export function loadRealIssues(): IssueRecord[] {
  const dir = path.resolve(process.cwd(), "src", "content", "issues");
  if (!fs.existsSync(dir)) return [];
  const files = fs.readdirSync(dir).filter((f) => f.endsWith(".json")).sort().reverse();
  const records: IssueRecord[] = [];
  for (const file of files) {
    try {
      const raw = JSON.parse(fs.readFileSync(path.join(dir, file), "utf-8"));
      records.push({
        slug: String(raw.slug || file.replace(/\.json$/, "")),
        number: String(raw.number || "001"),
        date: String(raw.date || file.replace(/\.json$/, "")),
        displayDate: formatDisplayDate(String(raw.date || file.replace(/\.json$/, ""))),
        headline: String(raw.headline || "Untitled issue"),
        verifiedCount: Number(raw.verifiedCount || 0),
        selfReportedCount: Number(raw.selfReportedCount || 0),
        rumorCount: Number(raw.rumorCount || 0),
        droppedCount: Number(raw.droppedCount || 0),
        readMinutes: Number(raw.readMinutes || 5),
        stories: Array.isArray(raw.stories) ? raw.stories : [],
        rejectedClaims: Array.isArray(raw.rejectedClaims) ? raw.rejectedClaims : [],
      });
    } catch {
      // Skip malformed JSON rather than crashing the static build.
    }
  }
  return records;
}

export const ISSUES: IssueRecord[] = loadRealIssues();
export const REJECTED_CLAIMS: RejectedClaim[] = ISSUES.flatMap((i) => i.rejectedClaims).slice(0, 3);

export const ROLE_EDITIONS = [
  { key: "engineer", name: "Engineer", example: "APIs, latency, open weights, deployment, and integration risk." },
  { key: "product", name: "Product / Business", example: "User value, licensing, unit economics, and market impact." },
  { key: "leader", name: "Leader", example: "Governance, vendor lock-in, compliance, and cost trajectory." },
  { key: "researcher", name: "Researcher", example: "Methodology, ablations, reproducibility, and open datasets." },
];

export const FAQS = [
  { q: "How often is it sent?", a: "Every morning at 07:07 IST (5-minute reading cap), plus an optional Sunday Weekly edition with Hindsight adoption scores and the Promise Ledger." },
  { q: "Is it really free?", a: "Yes — 100% free, zero paywalls, zero credit card required. It runs on open-source code, GitHub Actions, GitHub Pages, and free-tier APIs." },
  { q: "Where do sources come from?", a: "Primary AI lab feeds (OpenAI, DeepMind, Meta, Hugging Face, Microsoft Research), arXiv (cs.AI/CL/LG), Hacker News (>100 pts), GitHub Trending, and independent tech news for corroboration." },
  { q: "How is the Signal Score calculated?", a: "From five objective parts: primary source found (25), verifiable artifact (25), independent corroboration (20), third-party benchmark (15), and available now (15), minus hype and single-source rumor penalties." },
  { q: "How do I unsubscribe?", a: "Click Unsubscribe at the bottom of any issue — one click removes you immediately, no login required. Every email also carries RFC 8058 one-click headers." },
];

// Only expose stats backed by real published issue JSON (never invent fake counts).
export const PROOF_STATS = ISSUES.length > 0
  ? {
      sourcesChecked: ISSUES.reduce((acc, i) => acc + i.stories.reduce((s, st) => s + st.receipts.length, 0), 0),
      claimsDropped: ISSUES.reduce((acc, i) => acc + i.droppedCount, 0),
      issuesPublished: ISSUES.length,
    }
  : null;
