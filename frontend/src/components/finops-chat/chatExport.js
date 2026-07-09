/** Export FinOps chat responses to PDF/PPTX via backend. */

export async function exportChatResponse({
  format,
  userPrompt,
  segments,
  rawText,
  provider,
}) {
  const res = await fetch("/api/finops-chat/export", {
    method: "POST",
    credentials: "same-origin",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({
      mode: "message",
      format,
      user_prompt: userPrompt,
      segments,
      raw_text: rawText,
      provider,
    }),
  });

  const data = await res.json().catch(() => ({}));
  if (!res.ok) {
    throw new Error(data.detail || `Export failed (${res.status})`);
  }
  return data;
}

/** Export the entire visible chat tab (all Q&A exchanges). */
export async function exportChatConversation({ format, turns, provider }) {
  const res = await fetch("/api/finops-chat/export", {
    method: "POST",
    credentials: "same-origin",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({
      mode: "conversation",
      format,
      turns,
      provider,
    }),
  });

  const data = await res.json().catch(() => ({}));
  if (!res.ok) {
    throw new Error(data.detail || `Export failed (${res.status})`);
  }
  return data;
}

export function triggerDownload(downloadUrl, filename) {
  const link = document.createElement("a");
  link.href = downloadUrl;
  link.download = filename || "";
  link.rel = "noopener";
  document.body.appendChild(link);
  link.click();
  link.remove();
}

export async function uploadToSharePoint(filename) {
  const {
    uploadReportToSharePoint,
    connectSharePointSession,
    fetchSharePointStatus,
    ensureSharePointMsalReady,
  } = await import("../../sharepoint/sharepointClient.js");

  await ensureSharePointMsalReady();
  const st = await fetchSharePointStatus();
  if (!st.connected) {
    await connectSharePointSession();
  }
  return uploadReportToSharePoint(filename);
}
