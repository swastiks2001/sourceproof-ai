// Optional Supabase Edge Function for "Ask the archive" (feature-flagged OFF by default).
// Holds GOOGLE_API_KEY server-side via Supabase secrets; enforce per-IP rate limiting in production.
import { serve } from "https://deno.land/std@0.224.0/http/server.ts";

serve(async (req: Request) => {
  const enabled = Deno.env.get("ENABLE_ASK_ARCHIVE") === "true";
  if (!enabled) {
    return new Response(
      JSON.stringify({ error: "Ask the archive is disabled (ENABLE_ASK_ARCHIVE != true)." }),
      { status: 503, headers: { "Content-Type": "application/json" } },
    );
  }
  const { question } = await req.json().catch(() => ({ question: "" }));
  if (!question || typeof question !== "string") {
    return new Response(JSON.stringify({ error: "Missing question." }), {
      status: 400,
      headers: { "Content-Type": "application/json" },
    });
  }
  return new Response(
    JSON.stringify({
      question,
      answer: "Edge Function template ready. Connect pgvector RPC + Gemini call before enabling.",
    }),
    { headers: { "Content-Type": "application/json" } },
  );
});
