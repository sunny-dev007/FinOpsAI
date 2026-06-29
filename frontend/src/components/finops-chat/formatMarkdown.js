/** Lightweight markdown → HTML for chat prose (no external deps). */

function esc(s) {
  return String(s)
    .replace(/&/g, "&amp;")
    .replace(/</g, "&lt;")
    .replace(/>/g, "&gt;")
    .replace(/"/g, "&quot;");
}

function inlineFormat(s) {
  let out = esc(s);
  out = out.replace(/`([^`]+)`/g, '<code class="crg-inline-code">$1</code>');
  out = out.replace(/\*\*([^*]+)\*\*/g, "<strong>$1</strong>");
  out = out.replace(/\*([^*]+)\*/g, "<em>$1</em>");
  return out;
}

function isTableRow(line) {
  const t = line.trim();
  return t.startsWith("|") && t.includes("|", 1);
}

function isTableSeparator(line) {
  const t = line.trim().replace(/^\|/, "").replace(/\|$/, "");
  if (!t.includes("-")) return false;
  return t.split("|").every((cell) => /^[\s\-:]+$/.test(cell.trim()));
}

function parseTableRow(line) {
  return line
    .trim()
    .replace(/^\|/, "")
    .replace(/\|$/, "")
    .split("|")
    .map((c) => c.trim());
}

function renderTable(headerCells, bodyRows) {
  let html = '<div class="crg-table-wrap"><table class="crg-table"><thead><tr>';
  for (const cell of headerCells) {
    html += `<th>${inlineFormat(cell)}</th>`;
  }
  html += "</tr></thead><tbody>";
  for (const row of bodyRows) {
    html += "<tr>";
    for (const cell of row) {
      html += `<td>${inlineFormat(cell)}</td>`;
    }
    html += "</tr>";
  }
  html += "</tbody></table></div>";
  return html;
}

export function formatMarkdown(text) {
  if (!text?.trim()) return "";

  const lines = text.replace(/\r\n/g, "\n").split("\n");
  let html = "";
  let inUl = false;
  let inOl = false;
  let i = 0;

  const closeLists = () => {
    if (inUl) {
      html += "</ul>";
      inUl = false;
    }
    if (inOl) {
      html += "</ol>";
      inOl = false;
    }
  };

  while (i < lines.length) {
    const raw = lines[i];
    const trimmed = raw.trim();

    if (!trimmed) {
      closeLists();
      i++;
      continue;
    }

    // Markdown table block
    if (
      isTableRow(trimmed) &&
      i + 1 < lines.length &&
      isTableSeparator(lines[i + 1])
    ) {
      closeLists();
      const header = parseTableRow(trimmed);
      i += 2;
      const bodyRows = [];
      while (i < lines.length && isTableRow(lines[i].trim())) {
        bodyRows.push(parseTableRow(lines[i]));
        i++;
      }
      html += renderTable(header, bodyRows);
      continue;
    }

    if (/^#{1,3}\s+/.test(trimmed)) {
      closeLists();
      const level = trimmed.match(/^#+/)[0].length;
      const content = trimmed.replace(/^#+\s+/, "");
      const tag = level === 1 ? "h3" : level === 2 ? "h4" : "h5";
      html += `<${tag} class="crg-md-heading crg-md-h${level}">${inlineFormat(content)}</${tag}>`;
      i++;
      continue;
    }

    if (/^(-{3,}|\*{3,}|_{3,})$/.test(trimmed)) {
      closeLists();
      html += '<hr class="crg-md-divider" />';
      i++;
      continue;
    }

    if (/^[-*•]\s+/.test(trimmed)) {
      if (inOl) {
        html += "</ol>";
        inOl = false;
      }
      if (!inUl) {
        html += '<ul class="crg-md-list">';
        inUl = true;
      }
      html += `<li>${inlineFormat(trimmed.replace(/^[-*•]\s+/, ""))}</li>`;
      i++;
      continue;
    }

    if (/^\d+\.\s+/.test(trimmed)) {
      if (inUl) {
        html += "</ul>";
        inUl = false;
      }
      if (!inOl) {
        html += '<ol class="crg-md-list crg-md-olist">';
        inOl = true;
      }
      html += `<li>${inlineFormat(trimmed.replace(/^\d+\.\s+/, ""))}</li>`;
      i++;
      continue;
    }

    closeLists();
    html += `<p class="crg-md-p">${inlineFormat(trimmed)}</p>`;
    i++;
  }

  closeLists();
  return html || `<p class="crg-md-p">${inlineFormat(text)}</p>`;
}

export function messagePlainText(msg) {
  if (msg.role === "user") return msg.content || "";
  if (msg.rawText) return msg.rawText;
  return (msg.segments || [])
    .filter((s) => s.type === "text")
    .map((s) => s.content)
    .join("\n\n");
}
