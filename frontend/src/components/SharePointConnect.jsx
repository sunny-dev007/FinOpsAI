import { useCallback, useEffect, useState } from "react";
import {
  connectSharePointSession,
  disconnectSharePoint,
  fetchSharePointConfig,
  fetchSharePointStatus,
  initSharePointMsal,
} from "../sharepoint/sharepointClient.js";

/**
 * Dashboard — Microsoft 365 / SharePoint sign-in for PDF/PPTX uploads.
 * Separate from Azure scanner login (device code / CLI).
 */
export default function SharePointConnect() {
  const [config, setConfig] = useState(null);
  const [status, setStatus] = useState(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState(null);
  const [loading, setLoading] = useState(true);

  const refreshStatus = useCallback(async () => {
    try {
      const st = await fetchSharePointStatus();
      setStatus(st);
    } catch {
      setStatus(null);
    }
  }, []);

  useEffect(() => {
    let cancelled = false;
    (async () => {
      setLoading(true);
      try {
        const cfg = await fetchSharePointConfig();
        if (cancelled) return;
        setConfig(cfg);
        if (cfg.enabled) {
          await initSharePointMsal(cfg);
          await refreshStatus();
        }
      } catch (e) {
        if (!cancelled) setError(e.message || "SharePoint init failed");
      } finally {
        if (!cancelled) setLoading(false);
      }
    })();
    return () => { cancelled = true; };
  }, [refreshStatus]);

  const handleConnect = async () => {
    setBusy(true);
    setError(null);
    try {
      if (!config?.enabled) return;
      await connectSharePointSession();
      await refreshStatus();
    } catch (e) {
      setError(e.message || "Sign-in failed");
    } finally {
      setBusy(false);
    }
  };

  const handleDisconnect = async () => {
    setBusy(true);
    setError(null);
    try {
      await disconnectSharePoint();
      await refreshStatus();
    } catch (e) {
      setError(e.message || "Disconnect failed");
    } finally {
      setBusy(false);
    }
  };

  if (loading) {
    return (
      <div className="sp-connect sp-connect-loading">
        <span className="sp-connect-muted">SharePoint…</span>
      </div>
    );
  }

  if (!config?.enabled) {
    return (
      <div className="sp-connect sp-connect-off" title={config?.message || "SharePoint upload not configured"}>
        <div className="sp-connect-inner sp-connect-inner-muted">
          <span className="sp-connect-icon" aria-hidden="true">
            <MicrosoftIcon />
          </span>
          <span className="sp-connect-label sp-connect-muted">
            SharePoint upload off
          </span>
        </div>
        {config?.message && (
          <p className="sp-connect-hint">{config.message}</p>
        )}
      </div>
    );
  }

  const connected = Boolean(status?.connected);

  return (
    <div
      className="sp-connect"
      title={
        status?.folder_path
          ? `Upload folder: ${status.folder_path} · ${config.site_url || ""}`
          : config.site_url
      }
    >
      <div className="sp-connect-inner">
        <span className="sp-connect-icon" aria-hidden="true">
          <MicrosoftIcon />
        </span>
        {connected ? (
          <>
            <span className="sp-connect-label">
              <span className="sp-connect-dot sp-connect-dot-on" />
              {status?.user || status?.email || "Microsoft 365"}
            </span>
            <button
              type="button"
              className="sp-connect-btn sp-connect-btn-ghost"
              onClick={handleDisconnect}
              disabled={busy}
            >
              {busy ? "…" : "Disconnect"}
            </button>
          </>
        ) : (
          <>
            <span className="sp-connect-label sp-connect-muted">SharePoint reports</span>
            <button
              type="button"
              className="sp-connect-btn sp-connect-btn-ms"
              onClick={handleConnect}
              disabled={busy}
            >
              <MicrosoftIcon small />
              {busy ? "Signing in…" : "Sign in with Microsoft"}
            </button>
          </>
        )}
      </div>
      {!connected && config.folder_path && (
        <p className="sp-connect-hint">
          Uploads to <strong>{config.folder_path}</strong>
        </p>
      )}
      {status?.warning && connected && (
        <p className="sp-connect-warning">{status.warning}</p>
      )}
      {error && <p className="sp-connect-error">{error}</p>}
    </div>
  );
}

function MicrosoftIcon({ small = false }) {
  const size = small ? 14 : 16;
  return (
    <svg width={size} height={size} viewBox="0 0 21 21" fill="none" aria-hidden="true">
      <rect x="1" y="1" width="9" height="9" fill="#f25022" />
      <rect x="11" y="1" width="9" height="9" fill="#7fba00" />
      <rect x="1" y="11" width="9" height="9" fill="#00a4ef" />
      <rect x="11" y="11" width="9" height="9" fill="#ffb900" />
    </svg>
  );
}
