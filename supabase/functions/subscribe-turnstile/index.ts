// Server-side Cloudflare Turnstile verification (FAILS CLOSED if secret missing)
// + sends confirmation / magic-link emails via Resend/Brevo HTTP API (raw token ONLY in email).
import { serve } from "https://deno.land/std@0.224.0/http/server.ts";
import { createClient } from "https://esm.sh/@supabase/supabase-js@2";

function corsHeaders(req: Request): Record<string, string> {
  const allowedOrigin = Deno.env.get("SITE_ORIGIN") || "https://swastiks2001.github.io";
  const reqOrigin = req.headers.get("origin") || "";
  const origin = reqOrigin === allowedOrigin ? reqOrigin : allowedOrigin;
  return {
    "Access-Control-Allow-Origin": origin,
    "Access-Control-Allow-Headers": "content-type, apikey, authorization",
    "Access-Control-Allow-Methods": "POST, OPTIONS",
    "Vary": "Origin",
  };
}

async function hashIp(req: Request): Promise<string> {
  const ipRaw = req.headers.get("cf-connecting-ip") || req.headers.get("x-forwarded-for")?.split(",")[0]?.trim() || "unknown";
  const digest = await crypto.subtle.digest("SHA-256", new TextEncoder().encode(ipRaw));
  return Array.from(new Uint8Array(digest)).map((b) => b.toString(16).padStart(2, "0")).join("");
}

async function signManageToken(subscriberId: string, purpose: "manage" | "unsub" | "feedback", tokenVersion: number, secret: string): Promise<string> {
  const key = await crypto.subtle.importKey(
    "raw",
    new TextEncoder().encode(secret),
    { name: "HMAC", hash: "SHA-256" },
    false,
    ["sign"],
  );
  const payload = `${subscriberId}:${purpose}:${tokenVersion}`;
  const sigBuf = await crypto.subtle.sign("HMAC", key, new TextEncoder().encode(payload));
  const sigHex = Array.from(new Uint8Array(sigBuf)).map((b) => b.toString(16).padStart(2, "0")).join("");
  return `${subscriberId}.${purpose}.${tokenVersion}.${sigHex}`;
}

async function sendTransactionalEmail(to: string, subject: string, html: string, text: string): Promise<{ ok: boolean; error?: string }> {
  const resendKey = Deno.env.get("RESEND_API_KEY") || "";
  const fromEmail = Deno.env.get("FROM_EMAIL") || "";
  if (!resendKey || !fromEmail) {
    return { ok: false, error: "Transactional email provider (RESEND_API_KEY / FROM_EMAIL) is not configured." };
  }
  const resp = await fetch("https://api.resend.com/emails", {
    method: "POST",
    headers: {
      Authorization: `Bearer ${resendKey}`,
      "Content-Type": "application/json",
    },
    body: JSON.stringify({ from: fromEmail, to: [to], subject, html, text }),
  });
  if (!resp.ok) {
    const body = await resp.text();
    return { ok: false, error: `Email dispatch failed (${resp.status}): ${body.slice(0, 160)}` };
  }
  return { ok: true };
}

serve(async (req: Request) => {
  const cors = corsHeaders(req);
  if (req.method === "OPTIONS") return new Response("ok", { headers: cors });
  if (req.method !== "POST") return new Response("Method Not Allowed", { status: 405, headers: cors });

  // FAIL CLOSED if Turnstile secret is not configured.
  const turnstileSecret = Deno.env.get("TURNSTILE_SECRET_KEY") || "";
  if (!turnstileSecret) {
    return new Response(
      JSON.stringify({ ok: false, error: "Signup verification is not configured on the server (TURNSTILE_SECRET_KEY missing)." }),
      { status: 503, headers: { ...cors, "Content-Type": "application/json" } },
    );
  }

  const payload = await req.json().catch(() => ({}));
  const email = String(payload.email || "").trim().toLowerCase();
  const action = String(payload.action || "subscribe");
  const turnstileToken = String(payload.turnstile_token || "");
  if (!turnstileToken) {
    return new Response(
      JSON.stringify({ ok: false, error: "Please complete the human verification challenge." }),
      { status: 400, headers: { ...cors, "Content-Type": "application/json" } },
    );
  }

  const verifyResp = await fetch("https://challenges.cloudflare.com/turnstile/v0/siteverify", {
    method: "POST",
    body: new URLSearchParams({ secret: turnstileSecret, response: turnstileToken }),
  });
  const verified = await verifyResp.json().catch(() => ({ success: false }));
  if (!verified.success) {
    return new Response(
      JSON.stringify({ ok: false, error: "Human verification failed. Please retry." }),
      { status: 400, headers: { ...cors, "Content-Type": "application/json" } },
    );
  }

  // Server ALWAYS derives IP hash — never accepts client-supplied ip_hash.
  const ipHash = await hashIp(req);
  const supabase = createClient(
    Deno.env.get("SUPABASE_URL") ?? "",
    Deno.env.get("SUPABASE_SERVICE_ROLE_KEY") ?? "",
  );
  const siteBase = (Deno.env.get("SITE_BASE_URL") || "https://swastiks2001.github.io/sourceproof-ai").replace(/\/$/, "");

  if (action === "magic_link") {
    const manageSecret = Deno.env.get("MANAGE_TOKEN_SECRET") || "";
    if (!manageSecret) {
      return new Response(
        JSON.stringify({ ok: false, error: "Token signing is not configured on the server (MANAGE_TOKEN_SECRET missing)." }),
        { status: 503, headers: { ...cors, "Content-Type": "application/json" } },
      );
    }
    const { data, error } = await supabase.rpc("issue_magic_link_service", { p_email: email, p_ip_hash: ipHash });
    if (error || !data?.ok) {
      return new Response(JSON.stringify({ ok: false, error: "Unable to process request right now." }), {
        status: 500,
        headers: { ...cors, "Content-Type": "application/json" },
      });
    }
    if (data.send_email && data.subscriber_id && data.token_version) {
      const signed = await signManageToken(String(data.subscriber_id), "manage", Number(data.token_version), manageSecret);
      const link = `${siteBase}/preferences/?t=${encodeURIComponent(signed)}`;
      const sent = await sendTransactionalEmail(
        email,
        "Your SourceProof AI management link",
        `<p>Use this personal link to manage your SourceProof AI preferences or unsubscribe:</p><p><a href="${link}">${link}</a></p>`,
        `Manage your SourceProof AI preferences:\n${link}\n`,
      );
      if (!sent.ok) {
        return new Response(JSON.stringify({ ok: false, error: sent.error }), {
          status: 502,
          headers: { ...cors, "Content-Type": "application/json" },
        });
      }
    }
    return new Response(JSON.stringify({ ok: true, message: data.message }), {
      status: 200,
      headers: { ...cors, "Content-Type": "application/json" },
    });
  }

  const { data, error } = await supabase.rpc("subscribe_service", { p_email: email, p_ip_hash: ipHash });
  if (error || !data?.ok) {
    return new Response(JSON.stringify({ ok: false, error: data?.error || "Unable to process signup right now." }), {
      status: error ? 500 : 400,
      headers: { ...cors, "Content-Type": "application/json" },
    });
  }

  if (data.send_email && data.confirm_token) {
    const confirmUrl = `${siteBase}/welcome/?c=${encodeURIComponent(data.confirm_token)}`;
    const html = `
      <div style="font-family:-apple-system,Segoe UI,Roboto,sans-serif;max-width:560px;margin:0 auto;border:1px solid #E2E2DE;border-radius:8px;overflow:hidden;">
        <div style="background:#26215C;color:#fff;padding:22px 24px;"><strong>SourceProof<span style="color:#AFA9EC;">AI</span></strong> &middot; Confirm your subscription</div>
        <div style="padding:24px;color:#1A1A1A;">
          <p>Click below to confirm your free SourceProof AI subscription. This link works once and expires in 48 hours.</p>
          <p><a href="${confirmUrl}" style="display:inline-block;padding:12px 20px;background:#26215C;color:#fff;text-decoration:none;border-radius:6px;font-weight:700;">Confirm subscription &rarr;</a></p>
        </div>
      </div>`;
    const sent = await sendTransactionalEmail(
      email,
      "Confirm your SourceProof AI subscription",
      html,
      `Confirm your SourceProof AI subscription (expires in 48 hours):\n${confirmUrl}\n`,
    );
    if (!sent.ok) {
      return new Response(JSON.stringify({ ok: false, error: sent.error }), {
        status: 502,
        headers: { ...cors, "Content-Type": "application/json" },
      });
    }
  }

  return new Response(JSON.stringify({ ok: true, message: data.message }), {
    status: 200,
    headers: { ...cors, "Content-Type": "application/json" },
  });
});
