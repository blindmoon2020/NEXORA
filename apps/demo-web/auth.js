(() => {
  "use strict";
  const config = window.NEXORA_RUNTIME_CONFIG || {};
  let accessToken = null;
  let accessTokenExpiresAt = 0;
  const storageKey = "nexora.oidc.pkce.v1";

  const base64url = (bytes) => {
    let binary = "";
    bytes.forEach((value) => { binary += String.fromCharCode(value); });
    return btoa(binary).replace(/\+/g, "-").replace(/\//g, "_").replace(/=+$/g, "");
  };
  const randomToken = () => {
    const bytes = new Uint8Array(32);
    crypto.getRandomValues(bytes);
    return base64url(bytes);
  };
  const secureHttps = (value, label) => {
    const url = new URL(value);
    if (url.protocol !== "https:" || url.username || url.password || url.hash) {
      throw new Error(label + " must be a clean HTTPS URL");
    }
    return url;
  };
  const discovery = async () => {
    const issuer = secureHttps(config.oidcIssuer, "OIDC issuer").toString().replace(/\/$/, "");
    const response = await fetch(issuer + "/.well-known/openid-configuration", {
      method: "GET", credentials: "omit", cache: "no-store", redirect: "error",
      headers: { "Accept": "application/json" }
    });
    if (!response.ok) throw new Error("OIDC discovery is unavailable");
    const document = await response.json();
    if (document.issuer !== config.oidcIssuer) throw new Error("OIDC issuer mismatch");
    secureHttps(document.authorization_endpoint, "authorization endpoint");
    secureHttps(document.token_endpoint, "token endpoint");
    return document;
  };
  const beginLogin = async () => {
    if (!config.oidcIssuer || !config.oidcClientId || !config.redirectUri) {
      throw new Error("OIDC client configuration is missing");
    }
    const metadata = await discovery();
    const verifier = randomToken() + randomToken();
    const state = randomToken();
    const digest = await crypto.subtle.digest("SHA-256", new TextEncoder().encode(verifier));
    const challenge = base64url(new Uint8Array(digest));
    sessionStorage.setItem(storageKey, JSON.stringify({
      verifier, state, createdAt: Date.now(), redirectUri: config.redirectUri
    }));
    const url = new URL(metadata.authorization_endpoint);
    url.searchParams.set("response_type", "code");
    url.searchParams.set("client_id", config.oidcClientId);
    url.searchParams.set("redirect_uri", config.redirectUri);
    url.searchParams.set("scope", config.oidcScope || "openid profile");
    url.searchParams.set("state", state);
    url.searchParams.set("code_challenge", challenge);
    url.searchParams.set("code_challenge_method", "S256");
    window.location.assign(url.toString());
  };
  const finishCallback = async () => {
    const query = new URLSearchParams(window.location.search);
    const code = query.get("code");
    const returnedState = query.get("state");
    if (!code && !query.has("error")) return false;
    const raw = sessionStorage.getItem(storageKey);
    sessionStorage.removeItem(storageKey);
    window.history.replaceState(null, document.title, window.location.pathname + window.location.hash);
    if (query.has("error")) throw new Error("OIDC sign-in was not completed");
    if (!raw || !code || !returnedState) throw new Error("OIDC callback is incomplete");
    const pending = JSON.parse(raw);
    if (pending.state !== returnedState || Date.now() - pending.createdAt > 600000) {
      throw new Error("OIDC state is invalid or expired");
    }
    if (pending.redirectUri !== config.redirectUri) throw new Error("OIDC redirect URI changed");
    const metadata = await discovery();
    const body = new URLSearchParams({
      grant_type: "authorization_code",
      code,
      redirect_uri: config.redirectUri,
      client_id: config.oidcClientId,
      code_verifier: pending.verifier
    });
    const response = await fetch(metadata.token_endpoint, {
      method: "POST", credentials: "omit", cache: "no-store", redirect: "error",
      headers: { "Content-Type": "application/x-www-form-urlencoded", "Accept": "application/json" },
      body
    });
    if (!response.ok) throw new Error("OIDC token exchange failed");
    const token = await response.json();
    if (token.token_type?.toLowerCase() !== "bearer" ||
        typeof token.access_token !== "string" || !token.access_token ||
        !Number.isInteger(token.expires_in) || token.expires_in < 60) {
      throw new Error("OIDC token response is invalid");
    }
    accessToken = token.access_token;
    accessTokenExpiresAt = Date.now() + token.expires_in * 1000 - 30000;
    window.dispatchEvent(new CustomEvent("nexora:auth-ready"));
    return true;
  };
  window.NEXORA_AUTH = Object.freeze({
    beginLogin,
    getAccessToken: () => (accessToken && Date.now() < accessTokenExpiresAt ? accessToken : null),
    clear: () => { accessToken = null; accessTokenExpiresAt = 0; }
  });
  window.addEventListener("DOMContentLoaded", () => {
    finishCallback().catch((error) => {
      window.dispatchEvent(new CustomEvent("nexora:api-error", { detail: error.message }));
    });
  });
})();
