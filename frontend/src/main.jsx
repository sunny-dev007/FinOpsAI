import { createRoot } from "react-dom/client";
import FinOpsChatPanel from "./components/finops-chat/FinOpsChatPanel.jsx";

const rootEl = document.getElementById("finops-chat-root");
if (rootEl) {
  createRoot(rootEl).render(<FinOpsChatPanel scanData={null} />);
}
