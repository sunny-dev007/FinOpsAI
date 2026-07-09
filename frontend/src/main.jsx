import { createRoot } from "react-dom/client";
import FinOpsChatPanel from "./components/finops-chat/FinOpsChatPanel.jsx";
import SharePointConnect from "./components/SharePointConnect.jsx";

const rootEl = document.getElementById("finops-chat-root");
if (rootEl) {
  createRoot(rootEl).render(<FinOpsChatPanel scanData={null} />);
}

const spRoot = document.getElementById("sharepoint-connect-root");
if (spRoot) {
  createRoot(spRoot).render(<SharePointConnect />);
}
