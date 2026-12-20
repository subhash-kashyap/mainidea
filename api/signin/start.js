// Start a Sign in with ChatGPT attempt: build the authorize URL and remember the transaction.
// Node serverless function (no dependencies). Route: /api/signin/start
const crypto = require("node:crypto");

const DISCOVERY = "https://auth.openai.com/.well-known/openid-configuration";
const SCOPE = "openid profile email";
const TX_COOKIE = "siwc_tx";
const TX_TTL_SECONDS = 600;

let cachedDiscovery = null;
async function discovery() {
  if (cachedDiscovery) return cachedDiscovery;
  const r = await fetch(DISCOVERY);
  if (!r.ok) throw new Error(`discovery failed: ${r.status}`);
  cachedDiscovery = await r.json();
  return cachedDiscovery;
}

const b64url = (buf) => Buffer.from(buf).toString("base64").replace(/\+/g, "-").replace(/\//g, "_").replace(/=+$/, "");

function sign(value, secret) {
  const mac = crypto.createHmac("sha256", secret).update(value).digest("base64").replace(/\+/g, "-").replace(/\//g, "_").replace(/=+$/, "");
  return `${b64url(value)}.${mac}`;
}

function page(res, status, title, body) {
  res.status(status).setHeader("Content-Type", "text/html; charset=utf-8");
  res.end(`<!doctype html><html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1"><title>${title}</title>
<style>body{margin:0;background:#f6f1e7;color:#22201c;font:16px/1.55 system-ui,-apple-system,sans-serif}
.wrap{max-width:720px;margin:0 auto;padding:40px 18px}h1{font:500 28px/1.2 Georgia,serif;margin:0 0 10px}
pre{background:#fffdf8;border:1px solid #e3dacb;border-radius:10px;padding:12px 14px;overflow:auto;font:12.5px/1.5 ui-monospace,Menlo,monospace}
a{color:#b4532a}p{color:#5b554b}</style></head><body><div class="wrap">${body}</div></body></html>`);
}

module.exports = async (req, res) => {
  const clientId = process.env.OPENAI_CLIENT_ID;
  const clientSecret = process.env.OPENAI_CLIENT_SECRET || "";
  const secret = process.env.SIGNIN_SECRET || clientSecret;

  if (!clientId || !secret) {
    return page(res, 500, "Not configured", `
      <h1>This deployment has no OAuth client yet</h1>
      <p>Sign in with ChatGPT needs an OpenAI OAuth client before it can run. Two ways to get one:</p>
      <p><b>Hosted, on this domain:</b> register an app under OAuth apps in the OpenAI Platform dashboard with the
      callback <code>https://this-domain/api/signin/callback</code>, then publish it. Sign in with ChatGPT is offered to
      selected partners through a limited trial, so the app may need approval first.</p>
      <p><b>Local or open-source:</b> the open-source registration flow uses <code>client_id=dynamic_agent_client</code>
      with an agent name and host id, and a loopback callback on <code>127.0.0.1</code>. That route suits a desktop tool
      rather than a hosted site.</p>
      <h1 style="font-size:18px;margin-top:26px">Set these environment variables</h1>
      <pre>OPENAI_CLIENT_ID=oaiapp_...
OPENAI_CLIENT_SECRET=...      # only for a confidential client
SIGNIN_SECRET=...             # signs the short-lived state cookie</pre>
      <p><a href="/signin">Back to the sign-in page</a></p>`);
  }

  let disc;
  try {
    disc = await discovery();
  } catch (err) {
    return page(res, 502, "OpenAI unreachable", `<h1>Could not read OpenAI's discovery document</h1><pre>${String(err.message || err)}</pre><p><a href="/signin">Back</a></p>`);
  }

  const proto = (req.headers["x-forwarded-proto"] || "https").split(",")[0];
  const host = req.headers["x-forwarded-host"] || req.headers.host;
  const redirectUri = `${proto}://${host}/api/signin/callback`;

  const state = b64url(crypto.randomBytes(24));
  const nonce = b64url(crypto.randomBytes(16));
  const verifier = b64url(crypto.randomBytes(32));
  const challenge = b64url(crypto.createHash("sha256").update(verifier).digest());

  const tx = JSON.stringify({ state, nonce, verifier, redirectUri, at: Date.now() });
  res.setHeader("Set-Cookie", `${TX_COOKIE}=${sign(tx, secret)}; Path=/; HttpOnly; Secure; SameSite=Lax; Max-Age=${TX_TTL_SECONDS}`);

  const url = new URL(disc.authorization_endpoint);
  url.searchParams.set("client_id", clientId);
  url.searchParams.set("redirect_uri", redirectUri);
  url.searchParams.set("response_type", "code");
  url.searchParams.set("scope", SCOPE);
  url.searchParams.set("state", state);
  url.searchParams.set("nonce", nonce);
  url.searchParams.set("code_challenge", challenge);
  url.searchParams.set("code_challenge_method", "S256");

  res.status(302).setHeader("Location", url.toString()).end();
};
