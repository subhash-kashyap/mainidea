// Finish a Sign in with ChatGPT attempt and show exactly what was exchanged.
// Node serverless function (no dependencies). Route: /api/signin/callback
const crypto = require("node:crypto");

const DISCOVERY = "https://auth.openai.com/.well-known/openid-configuration";
const TX_COOKIE = "siwc_tx";

let cachedDiscovery = null;
async function discovery() {
  if (cachedDiscovery) return cachedDiscovery;
  const r = await fetch(DISCOVERY);
  if (!r.ok) throw new Error(`discovery failed: ${r.status}`);
  cachedDiscovery = await r.json();
  return cachedDiscovery;
}

const b64url = (buf) => Buffer.from(buf).toString("base64").replace(/\+/g, "-").replace(/\//g, "_").replace(/=+$/, "");
const mac = (value, secret) => crypto.createHmac("sha256", secret).update(value).digest("base64").replace(/\+/g, "-").replace(/\//g, "_").replace(/=+$/, "");

function readTx(cookieHeader, secret) {
  if (!cookieHeader) return null;
  const raw = cookieHeader.split(/;\s*/).map((c) => c.split("=")).find(([k]) => k === TX_COOKIE);
  if (!raw) return null;
  const value = raw.slice(1).join("=");
  const [payload, sig] = value.split(".");
  if (!payload || !sig) return null;
  const json = Buffer.from(payload.replace(/-/g, "+").replace(/_/g, "/"), "base64").toString("utf8");
  const expected = mac(json, secret);
  if (sig.length !== expected.length || !crypto.timingSafeEqual(Buffer.from(sig), Buffer.from(expected))) return null;
  try {
    const tx = JSON.parse(json);
    if (!tx.at || Date.now() - tx.at > 10 * 60 * 1000) return null;
    return tx;
  } catch {
    return null;
  }
}

function decodeJwt(token) {
  const parts = String(token || "").split(".");
  if (parts.length < 2) return null;
  try {
    return JSON.parse(Buffer.from(parts[1].replace(/-/g, "+").replace(/_/g, "/"), "base64").toString("utf8"));
  } catch {
    return null;
  }
}

const esc = (s) => String(s).replace(/[&<>"]/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;" }[c]));
const show = (v) => (typeof v === "string" && v.length > 14 ? v.slice(0, 8) + "..." : v);

function rows(obj) {
  return Object.entries(obj || {})
    .map(([k, v]) => `<tr><td><code>${esc(k)}</code></td><td>${esc(show(v))}</td></tr>`)
    .join("");
}

function page(res, status, title, body) {
  res.status(status).setHeader("Content-Type", "text/html; charset=utf-8");
  res.end(`<!doctype html><html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1"><title>${esc(title)}</title>
<style>body{margin:0;background:#f6f1e7;color:#22201c;font:16px/1.55 system-ui,-apple-system,sans-serif}
.wrap{max-width:760px;margin:0 auto;padding:36px 18px}h1{font:500 28px/1.2 Georgia,serif;margin:0 0 8px}
h2{font:500 20px/1.25 Georgia,serif;margin:28px 0 6px}h3{font:600 11px system-ui;letter-spacing:.1em;text-transform:uppercase;color:#8c8478;margin:18px 0 4px}
table{width:100%;border-collapse:collapse;font-size:14px}th,td{text-align:left;padding:6px 8px;border-bottom:1px solid #e3dacb;vertical-align:top}
th{font:600 11px system-ui;letter-spacing:.08em;text-transform:uppercase;color:#8c8478}
pre{background:#fffdf8;border:1px solid #e3dacb;border-radius:10px;padding:12px 14px;overflow:auto;font:12.5px/1.5 ui-monospace,Menlo,monospace}
code{font:13px ui-monospace,Menlo,monospace;background:#f6f1e7;border:1px solid #e3dacb;border-radius:5px;padding:1px 5px}
a{color:#b4532a}p,li{color:#5b554b}.note{font-size:13px;color:#8c8478}</style></head>
<body><div class="wrap">${body}</div></body></html>`);
}

module.exports = async (req, res) => {
  const clientId = process.env.OPENAI_CLIENT_ID;
  const clientSecret = process.env.OPENAI_CLIENT_SECRET || "";
  const secret = process.env.SIGNIN_SECRET || clientSecret;
  const back = `<p><a href="/signin">Back to the sign-in page</a></p>`;

  if (!clientId || !secret) {
    return page(res, 500, "Not configured", `<h1>This deployment has no OAuth client</h1><p>Set OPENAI_CLIENT_ID and SIGNIN_SECRET first.</p>${back}`);
  }

  const url = new URL(req.url, "http://localhost");
  const code = url.searchParams.get("code") || "";
  const state = url.searchParams.get("state") || "";
  const err = url.searchParams.get("error");

  if (err) {
    return page(res, 400, "Sign-in cancelled", `<h1>OpenAI returned an error</h1>
      <pre>${esc(err)}${url.searchParams.get("error_description") ? "\n" + esc(url.searchParams.get("error_description")) : ""}</pre>${back}`);
  }

  const tx = readTx(req.headers.cookie, secret);
  if (!tx || !state || state !== tx.state) {
    return page(res, 400, "State mismatch", `<h1>The state did not match</h1>
      <p>Either the attempt expired (ten minutes), the cookie was lost, or the callback was replayed. Start again from the sign-in page.</p>${back}`);
  }
  if (!code) {
    return page(res, 400, "No code", `<h1>No authorization code came back</h1>${back}`);
  }

  let disc;
  try {
    disc = await discovery();
  } catch (e) {
    return page(res, 502, "OpenAI unreachable", `<h1>Could not read OpenAI's discovery document</h1><pre>${esc(e.message || e)}</pre>${back}`);
  }

  const body = new URLSearchParams({
    grant_type: "authorization_code",
    code,
    redirect_uri: tx.redirectUri,
    client_id: clientId,
    code_verifier: tx.verifier,
  });
  if (clientSecret) body.set("client_secret", clientSecret);

  let tokenJson = null;
  let tokenStatus = 0;
  let tokenRaw = "";
  try {
    const r = await fetch(disc.token_endpoint, {
      method: "POST",
      headers: { "Content-Type": "application/x-www-form-urlencoded", Accept: "application/json" },
      body: body.toString(),
    });
    tokenStatus = r.status;
    tokenRaw = await r.text();
    try { tokenJson = JSON.parse(tokenRaw); } catch { tokenJson = null; }
  } catch (e) {
    return page(res, 502, "Token exchange failed", `<h1>The token request did not go through</h1><pre>${esc(e.message || e)}</pre>${back}`);
  }

  const idToken = (tokenJson && tokenJson.id_token) || "";
  const claims = decodeJwt(idToken) || {};
  const claimsOk = claims.iss === disc.issuer && (Array.isArray(claims.aud) ? claims.aud.includes(clientId) : claims.aud === clientId);
  const nonceOk = !tx.nonce || claims.nonce === tx.nonce;

  const bodyHtml = `
    <h1>What was exchanged</h1>
    <p>Every step of the sign-in that just ran, in order. Tokens are shortened here; nothing is stored.</p>

    <h2>1. The app sent the browser to OpenAI</h2>
    <table><tr><th>Parameter</th><th>Value</th></tr>${rows({
      authorization_endpoint: disc.authorization_endpoint,
      client_id: clientId,
      redirect_uri: tx.redirectUri,
      response_type: "code",
      scope: "openid profile email",
      state: tx.state,
      nonce: tx.nonce,
      code_challenge_method: "S256",
    })}</table>

    <h2>2. OpenAI sent the browser back</h2>
    <table><tr><th>Parameter</th><th>Value</th></tr>${rows({ code, state, state_matches: "yes" })}</table>
    <p class="note">The code is single use and short lived. It is not a session and it is not a token.</p>

    <h2>3. The backend swapped the code for tokens</h2>
    <table><tr><th>Request field</th><th>Value</th></tr>${rows({
      token_endpoint: disc.token_endpoint,
      grant_type: "authorization_code",
      code_verifier: tx.verifier,
      client_secret: clientSecret ? "sent (confidential client)" : "none (public client)",
      response_status: tokenStatus,
    })}</table>

    <h2>4. What came back</h2>
    ${tokenJson
      ? `<table><tr><th>Token response field</th><th>Value</th></tr>${rows(tokenJson)}</table>`
      : `<pre>${esc(tokenRaw.slice(0, 2000))}</pre>`}

    <h2>5. What the app reads out of the ID token</h2>
    ${idToken
      ? `<table><tr><th>Claim</th><th>Value</th></tr>${rows(claims)}</table>
         <p class="note">Issuer matches the discovery document: ${claimsOk ? "yes" : "NO"}. Nonce matches: ${nonceOk ? "yes" : "NO"}.
         Signature check is not run in this demo; production code verifies the token against OpenAI's published keys at ${esc(disc.jwks_uri || "the JWKS URI")}.</p>`
      : `<p>No ID token came back, so there is nothing to decode.</p>`}

    <h2>What this app would keep</h2>
    <ul>
      <li>The account id <code>sub</code>${claims.sub ? ` (${esc(show(claims.sub))})` : ""} as the user's row key.</li>
      <li>The name and email for display, if the profile scopes were granted.</li>
      <li>Nothing else. The access and refresh tokens would stay server side, and only if plan usage is ever switched on.</li>
    </ul>
    <p class="note">Chat conversations, files and memories are never part of this exchange.</p>
    ${back}`;

  return page(res, 200, "Sign in with ChatGPT: the exchange", bodyHtml);
};
