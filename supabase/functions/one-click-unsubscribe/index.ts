// RFC 8058 One-Click Unsubscribe POST Edge Function (List-Unsubscribe-Post: List-Unsubscribe=One-Click).
// Static GitHub Pages cannot accept POST requests; this Edge Function processes them instantaneously.
import { serve } from "https://deno.land/std@0.224.0/http/server.ts";
import { createClient } from "https://esm.sh/@supabase/supabase-js@2";

serve(async (req: Request) => {
  if (req.method !== "POST") {
    return new Response("Method Not Allowed", { status: 405 });
  }
  const url = new URL(req.url);
  const token = url.searchParams.get("t") || url.searchParams.get("token") || "";
  if (!token) {
    return new Response(JSON.stringify({ ok: false, error: "missing_token" }), {
      status: 400,
      headers: { "Content-Type": "application/json" },
    });
  }

  const supabase = createClient(
    Deno.env.get("SUPABASE_URL") ?? "",
    Deno.env.get("SUPABASE_SERVICE_ROLE_KEY") ?? "",
  );
  const { data, error } = await supabase.rpc("unsubscribe_v2", {
    p_token: token,
    p_reason: "rfc8058_one_click",
  });
  if (error || !data?.ok) {
    return new Response(JSON.stringify({ ok: false, error: "invalid_token" }), {
      status: 404,
      headers: { "Content-Type": "application/json" },
    });
  }
  return new Response(JSON.stringify({ ok: true, message: "Unsubscribed immediately." }), {
    status: 200,
    headers: { "Content-Type": "application/json" },
  });
});
