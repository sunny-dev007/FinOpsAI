import { normalizeChart } from "./chartUtils.js";
import { stripStaticFollowupBoilerplate } from "./followupQuestions.js";

const FENCE_RE = /```\s*(chart|kpi)\s*([\s\S]*?)```/gi;

/** Extract first balanced JSON object or array from a fence body. */
function parseLooseJson(raw) {
  const trimmed = raw.trim();
  if (!trimmed) return null;

  try {
    return JSON.parse(trimmed);
  } catch {
    /* fall through */
  }

  const startObj = trimmed.indexOf("{");
  const startArr = trimmed.indexOf("[");
  let start = -1;
  let open = "";
  let close = "";

  if (startObj >= 0 && (startArr < 0 || startObj < startArr)) {
    start = startObj;
    open = "{";
    close = "}";
  } else if (startArr >= 0) {
    start = startArr;
    open = "[";
    close = "]";
  } else {
    return null;
  }

  let depth = 0;
  let inString = false;
  let escape = false;

  for (let i = start; i < trimmed.length; i++) {
    const ch = trimmed[i];
    if (inString) {
      if (escape) escape = false;
      else if (ch === "\\") escape = true;
      else if (ch === '"') inString = false;
      continue;
    }
    if (ch === '"') {
      inString = true;
      continue;
    }
    if (ch === open) depth++;
    if (ch === close) {
      depth--;
      if (depth === 0) {
        try {
          return JSON.parse(trimmed.slice(start, i + 1));
        } catch {
          return null;
        }
      }
    }
  }
  return null;
}

function segmentFromFence(kind, body) {
  const parsed = parseLooseJson(body);
  if (!parsed) {
    return { type: "text", content: "```" + kind + "\n" + body.trim() + "```" };
  }

  if (kind === "chart") {
    const chartType = parsed.type || parsed.chartType || "bar";
    return normalizeChart({
      type: "chart",
      chartType,
      title: parsed.title || "",
      caption: parsed.caption || parsed.subtitle || "",
      data: Array.isArray(parsed.data) ? parsed.data : [],
      config: parsed.config || {},
    });
  }

  const kpis = Array.isArray(parsed) ? parsed : parsed.data || parsed.kpis || [];
  return { type: "kpi", data: Array.isArray(kpis) ? kpis : [] };
}

/** Split text that still contains fence blocks (recovery pass). */
function splitEmbeddedFences(text) {
  const segments = [];
  let lastIndex = 0;
  let match;
  FENCE_RE.lastIndex = 0;
  while ((match = FENCE_RE.exec(text)) !== null) {
    if (match.index > lastIndex) {
      const t = text.slice(lastIndex, match.index).trim();
      if (t) segments.push({ type: "text", content: t });
    }
    segments.push(segmentFromFence(match[1].toLowerCase(), match[2]));
    lastIndex = match.index + match[0].length;
  }
  const tail = text.slice(lastIndex).trim();
  if (tail) segments.push({ type: "text", content: tail });
  return segments.length ? segments : [{ type: "text", content: text }];
}

function fenceCount(text) {
  const m = text.match(/```/g);
  return m ? m.length : 0;
}

export function parseSegments(rawText) {
  if (!rawText) return [];

  let textToParse = rawText;
  let trailingIncomplete = "";

  // Odd ``` count => last fence is an unclosed opening block (streaming).
  // Even count with trailing ``` => complete; do not strip the closing fence.
  if (fenceCount(rawText) % 2 === 1) {
    const lastFence = rawText.lastIndexOf("```");
    trailingIncomplete = rawText.slice(lastFence);
    textToParse = rawText.slice(0, lastFence);
  }

  const segments = [];
  FENCE_RE.lastIndex = 0;
  let lastIndex = 0;
  let match;

  while ((match = FENCE_RE.exec(textToParse)) !== null) {
    if (match.index > lastIndex) {
      const t = textToParse.slice(lastIndex, match.index).trim();
      if (t) segments.push({ type: "text", content: t });
    }
    segments.push(segmentFromFence(match[1].toLowerCase(), match[2]));
    lastIndex = match.index + match[0].length;
  }

  let remainder = textToParse.slice(lastIndex).trim();
  if (trailingIncomplete) {
    remainder = (remainder ? remainder + "\n" : "") + trailingIncomplete;
  }
  if (remainder.trim()) segments.push({ type: "text", content: remainder.trim() });

  // Recovery: re-split any text segment that still contains chart/kpi fences
  const flat = [];
  for (const seg of segments) {
    if (seg.type === "text" && /```\s*(chart|kpi)/i.test(seg.content)) {
      flat.push(...splitEmbeddedFences(seg.content));
    } else {
      flat.push(seg);
    }
  }

  return flat.filter(
    (s) => s.type !== "text" || (s.content && s.content.trim())
  );
}

export function hydrateAssistantMessage(msg) {
  if (msg.role !== "assistant" || !msg.rawText) return msg;
  const cleaned = stripStaticFollowupBoilerplate(msg.rawText);
  const segments = parseSegments(cleaned);
  return {
    ...msg,
    rawText: cleaned,
    segments,
    toolCalls: msg.toolCalls?.length ? msg.toolCalls : extractToolCallsFromSegments(segments),
    actions: msg.actions,
    followups: msg.followups,
  };
}

export function extractToolCallsFromSegments(segments) {
  const text = segments
    .filter((s) => s.type === "text")
    .map((s) => s.content)
    .join(" ");
  const patterns = [
    { re: /Cost Management API/i, label: "Cost Management API" },
    { re: /Resource Graph/i, label: "Resource Graph" },
    { re: /Azure Monitor/i, label: "Azure Monitor" },
    { re: /Azure Advisor/i, label: "Azure Advisor" },
  ];
  const found = [];
  for (const { re, label } of patterns) {
    if (re.test(text) && !found.includes(label)) found.push(label);
  }
  return found;
}
