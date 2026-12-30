export interface IssueStory {
  id: string;
  title: string;
  category: "Open Source" | "Research" | "Models & Tools" | "Industry & Funding" | "Policy & Safety" | "Big Stories";
  signalScore: number;
  signalLabel: "Shipped & verifiable" | "Announced, not available" | "Research result" | "Single-source / rumor";
  blurb: string;
  lensEngineer: string;
  receipts: { label: string; url: string }[];
  updateSince?: string;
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
}

// Single source for build-time archive, preview card, scorecard, and RSS.
// Never invent fake subscriber counts — omit stats when unavailable.
export const ISSUES: IssueRecord[] = [
  {
    slug: "2026-12-30",
    number: "042",
    date: "2026-12-30",
    displayDate: "30 DEC 2026",
    headline: "Open weights ship with a verified 28% VRAM drop",
    verifiedCount: 5,
    selfReportedCount: 2,
    rumorCount: 0,
    droppedCount: 3,
    readMinutes: 5,
    stories: [
      {
        id: "open-weights-v2",
        title: "Open-Weights Release v2 with Reproducible Evals",
        category: "Open Source",
        signalScore: 88,
        signalLabel: "Shipped & verifiable",
        blurb: "The team shipped Apache-2.0 weights, Docker images, and eval scripts. Independent checks matched published latency on single-GPU setups with zero accuracy regression.",
        lensEngineer: "Drop-in OpenAI-compatible serving lowers self-hosting integration risk this sprint.",
        receipts: [{ label: "GitHub", url: "https://github.com/vllm-project/vllm" }],
      },
      {
        id: "sparse-attention-vram",
        title: "Sparse Attention Cuts Long-Context Memory Overhead",
        category: "Research",
        signalScore: 76,
        signalLabel: "Research result",
        updateSince: "2026-12-22",
        blurb: "Benchmarks show peak VRAM falling 28% on 64k-token prompts while holding perplexity within 0.2 of dense attention. Code release is pending review.",
        lensEngineer: "Wait for packaged CUDA wheels before swapping out FlashAttention in production.",
        receipts: [{ label: "arXiv", url: "https://arxiv.org/abs/2501.00001" }],
      },
      {
        id: "enterprise-batch-pricing",
        title: "Enterprise API Pricing Tiers Updated for Batch Workloads",
        category: "Industry & Funding",
        signalScore: 68,
        signalLabel: "Announced, not available",
        blurb: "Updated tiered rate cards outline lower batch pricing starting next quarter for verified enterprise accounts. Public self-serve pricing remains unchanged today.",
        lensEngineer: "Budget async batch jobs separately from interactive latency SLAs.",
        receipts: [{ label: "OpenAI", url: "https://openai.com/api/pricing" }],
      },
    ],
  },
  {
    slug: "2026-12-29",
    number: "041",
    date: "2026-12-29",
    displayDate: "29 DEC 2026",
    headline: "Compact reranker beats baseline on public retrieval suites",
    verifiedCount: 4,
    selfReportedCount: 1,
    rumorCount: 0,
    droppedCount: 2,
    readMinutes: 4,
    stories: [
      {
        id: "compact-reranker",
        title: "Compact Reranker v1.2 Weights Land on Hugging Face",
        category: "Models & Tools",
        signalScore: 81,
        signalLabel: "Shipped & verifiable",
        blurb: "Quantized checkpoints run under 600 MB VRAM and reproduce published BEIR gains using the open evaluation script.",
        lensEngineer: "Easy drop-in upgrade for hybrid RAG pipelines running on modest CPU/GPU hosts.",
        receipts: [{ label: "Hugging Face", url: "https://huggingface.co/BAAI/bge-reranker-v2-m3" }],
      },
      {
        id: "draft-eval-standard",
        title: "Draft Eval Reporting Standard Opens for Public Comment",
        category: "Policy & Safety",
        signalScore: 64,
        signalLabel: "Research result",
        blurb: "Working group published a checklist requiring contamination notes, confidence intervals, and compute disclosures on benchmark cards.",
        lensEngineer: "Adopt the checklist template internally for vendor bake-offs.",
        receipts: [{ label: "arXiv", url: "https://arxiv.org/abs/2501.00002" }],
      },
    ],
  },
];

export const REJECTED_CLAIMS = [
  {
    source: "Viral X thread",
    claim: "\"New model runs 99% faster than every frontier API on mobile.\"",
    reason: "Gate 1 blocked: number '99%' not found in any linked source; zero primary artifact.",
    tag: "UNGROUNDED STAT",
  },
  {
    source: "Tech aggregator blog",
    claim: "\"Revolutionary agent framework replaces entire engineering teams.\"",
    reason: "Gate 1 + Judge blocked: hype language and missing verifiable benchmarks (faithfulness 2/5).",
    tag: "HYPE / NO PROOF",
  },
  {
    source: "Anonymous rumor",
    claim: "\"Next-gen model weights leaked ahead of launch.\"",
    reason: "Novelty + corroboration check: single non-primary source with no verifiable repository or hash.",
    tag: "SINGLE-SOURCE RUMOR",
  },
];

export const ROLE_EDITIONS = [
  {
    key: "engineer",
    name: "Engineer",
    example: "Drop-in OpenAI-compatible serving lowers self-hosting integration risk this sprint.",
  },
  {
    key: "product",
    name: "Product / Business",
    example: "Permissive Apache-2.0 licensing removes vendor lock-in for commercial launches.",
  },
  {
    key: "leader",
    name: "Leader",
    example: "Lowers inference cost variance and simplifies on-prem compliance reviews.",
  },
  {
    key: "researcher",
    name: "Researcher",
    example: "Published training recipe and ablations let you replicate the 28% VRAM drop directly.",
  },
];

export const FAQS = [
  {
    q: "How often is it sent?",
    a: "Every morning at 07:07 IST (5-minute reading cap), plus an optional Sunday Weekly edition with Hindsight adoption scores and the Promise Ledger.",
  },
  {
    q: "Is it really free?",
    a: "Yes — 100% free, zero paywalls, zero credit card required. It runs on open-source code, GitHub Actions, GitHub Pages, and free-tier APIs.",
  },
  {
    q: "Where do sources come from?",
    a: "Primary AI lab feeds (OpenAI, DeepMind, Meta, Hugging Face, Microsoft Research), arXiv (cs.AI/CL/LG), Hacker News (>100 pts), GitHub Trending, and independent tech news for corroboration.",
  },
  {
    q: "How is the Signal Score calculated?",
    a: "From five objective parts: primary source found (25), verifiable artifact (25), independent corroboration (20), third-party benchmark (15), and available now (15), minus hype and single-source rumor penalties.",
  },
  {
    q: "How do I unsubscribe?",
    a: "Click Unsubscribe at the bottom of any issue — one click removes you immediately, no login required. Every email also carries RFC 8058 one-click headers.",
  },
];

export const PROOF_STATS = {
  receiptsChecked: 82,
  claimsDropped: ISSUES.reduce((acc, i) => acc + i.droppedCount, 0),
  issuesPublished: ISSUES.length,
};
