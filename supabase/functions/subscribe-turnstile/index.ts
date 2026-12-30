// Server-side Cloudflare Turnstile verification + anti-enumeration subscribe RPC proxy.
import { serve } from "https://deno.land/std@0.224.0/http/server.ts";
import { createClient } from "https://esm.sh/@supabase/supabase-js@2";

const CORS = {
  "Access-Control-Allow-Origin": "*",
  "Access-Control-Allow-Headers": "content-type, apikey, authorization",
  "Access-Control-Allow-Methods": "POST, OPTIONS",
};

serve(async (req: Request) => {
  if (req.method === "OPTIONS") return new Response("ok", { headers: CORS });
  if (req.method !== "POST") return new Response("Method Not Allowed", { status: 405, headers: CORS });

  const { email, turnstile_token } = await req.json().catch(() => ({ email: "", turnstile_token: "" }));
  const secret = Deno.env.get("TURNSTILE_SECRET_KEY") ?? "";
  if (secret) {
    const form = new URLSearchParams({ secret, response: String(turnstile_token || "") });
    const verifyResp = await fetch("https://challenges.cloudflare.com/turnstile/v0/siteverify", {
      method: "POST",
      body: form,
    });
    const verified = await verifyResp.json();
    if (!verified.success) {
      return new Response(JSON.stringify({ ok: false, error: "Human verification failed. Please retry." }), {
        status: 400,
        headers: { ...CORS, "Content-Type": "application/json" },
      });
    }
  }

  const ipRaw = req.headers.get("cf-connecting-ip") || req.headers.get("x-forwarded-for") || "unknown";
  const digest = await crypto.subtle.digest("SHA-256", new TextEncoder().encode(ipRaw));
  const ipHash = Array.from(new Uint8Array(digest)).map((b) => b.toString(16).padStart(2, "0")).join("");

  const supabase = createClient(
    Deno.env.get("SUPABASE_URL") ?? "",
    Deno.env.get("SUPABASE_SERVICE_ROLE_KEY") ?? "",
  );
  const { data, error } = await supabase.rpc("subscribe_v2", {
    p_email: String(email || ""),
    p_ip_hash: ipHash,
  });
  return new Response(
    JSON.stringify(error ? { ok: false, error: "Unable to process request right now." } : data),
    { status: error ? 500 : 200, headers: { ...CORS, "Content-Type": "application/json" } },
  );
});
