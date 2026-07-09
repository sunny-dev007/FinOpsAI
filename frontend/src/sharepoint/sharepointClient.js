/**
 * MSAL browser client for SharePoint delegated permissions (Microsoft Graph).
 */

let msalApp = null;
let msalConfig = null;

async function loadMsal() {
  const mod = await import("@azure/msal-browser");
  return mod;
}

/**
 * Resolve redirect URI — must match Azure AD SPA registration exactly.
 * Falls back to the current browser origin when the server value is missing.
 */
export function resolveMsalRedirectUri(config) {
  const fromServer = (config?.redirect_uri || "").trim();
  if (fromServer) return fromServer;
  if (typeof window !== "undefined" && window.location?.origin) {
    return window.location.origin;
  }
  return "";
}

function buildMsalAuthConfig(config) {
  const redirectUri = resolveMsalRedirectUri(config);
  if (!redirectUri) {
    throw new Error(
      "SharePoint redirect URI is missing. Set SHAREPOINT_MSAL_REDIRECT_URI in .env "
      + "(e.g. http://localhost:3000) and restart the server.",
    );
  }
  if (!config?.client_id) {
    throw new Error("SharePoint client ID is missing from server config.");
  }
  if (!config?.tenant_id) {
    throw new Error("SharePoint tenant ID is missing from server config.");
  }
  return {
    clientId: config.client_id,
    authority: `https://login.microsoftonline.com/${config.tenant_id}`,
    redirectUri,
    postLogoutRedirectUri: redirectUri,
    navigateToLoginRequestUrl: false,
  };
}

export async function initSharePointMsal(config) {
  if (!config?.enabled) return null;

  const auth = buildMsalAuthConfig(config);
  const { PublicClientApplication } = await loadMsal();

  msalConfig = {
    ...config,
    redirect_uri: auth.redirectUri,
  };

  msalApp = new PublicClientApplication({
    auth,
    cache: {
      cacheLocation: "sessionStorage",
      storeAuthStateInCookie: false,
    },
  });
  await msalApp.initialize();
  return msalApp;
}

export async function ensureSharePointMsalReady() {
  const cfg = await fetchSharePointConfig();
  if (!cfg?.enabled) {
    throw new Error(cfg?.message || "SharePoint upload is not configured on this server");
  }
  const redirectUri = resolveMsalRedirectUri(cfg);
  if (!msalApp || msalConfig?.redirect_uri !== redirectUri || msalConfig?.client_id !== cfg.client_id) {
    await initSharePointMsal(cfg);
  }
  return cfg;
}

export function getSharePointMsal() {
  return msalApp;
}

function popupRequest() {
  const redirectUri = resolveMsalRedirectUri(msalConfig);
  if (!redirectUri) {
    throw new Error("MSAL redirect URI is empty — cannot start Microsoft sign-in.");
  }
  return {
    scopes: msalConfig?.scopes || [],
    prompt: "select_account",
    redirectUri,
  };
}

export async function loginSharePoint() {
  await ensureSharePointMsalReady();
  return msalApp.loginPopup(popupRequest());
}

export async function acquireSharePointToken() {
  await ensureSharePointMsalReady();
  const accounts = msalApp.getAllAccounts();
  if (!accounts.length) {
    return loginSharePoint();
  }
  try {
    return await msalApp.acquireTokenSilent({
      ...popupRequest(),
      account: accounts[0],
    });
  } catch {
    return msalApp.acquireTokenPopup(popupRequest());
  }
}

export async function connectSharePointSession() {
  const auth = await acquireSharePointToken();
  const res = await fetch("/api/sharepoint/connect", {
    method: "POST",
    credentials: "same-origin",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({
      access_token: auth.accessToken,
      expires_on: auth.expiresOn ? new Date(auth.expiresOn).toISOString() : null,
    }),
  });
  const data = await res.json().catch(() => ({}));
  if (!res.ok) {
    throw new Error(data.detail || `Microsoft 365 sign-in failed (${res.status})`);
  }
  return data;
}

export async function fetchSharePointConfig() {
  const res = await fetch("/api/sharepoint/config", { credentials: "same-origin" });
  return res.json();
}

export async function fetchSharePointStatus() {
  const res = await fetch("/api/sharepoint/status", { credentials: "same-origin" });
  if (res.status === 401) return { enabled: false, connected: false };
  return res.json();
}

export async function disconnectSharePoint() {
  const res = await fetch("/api/sharepoint/disconnect", {
    method: "POST",
    credentials: "same-origin",
  });
  const data = await res.json().catch(() => ({}));
  if (!res.ok) {
    throw new Error(data.detail || "Disconnect failed");
  }
  if (msalApp) {
    const redirectUri = resolveMsalRedirectUri(msalConfig);
    const accounts = msalApp.getAllAccounts();
    for (const acct of accounts) {
      await msalApp.logoutPopup({
        account: acct,
        mainWindowRedirectUri: redirectUri,
      }).catch(() => {});
    }
  }
  return data;
}

export async function uploadReportToSharePoint(filename) {
  await ensureSharePointMsalReady();
  const res = await fetch("/api/sharepoint/upload", {
    method: "POST",
    credentials: "same-origin",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ filename }),
  });
  const data = await res.json().catch(() => ({}));
  if (!res.ok) {
    throw new Error(data.detail || `SharePoint upload failed (${res.status})`);
  }
  return data;
}
