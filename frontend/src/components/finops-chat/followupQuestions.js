/**
 * Client-side follow-up question suggestions (mirrors web/followup_questions.py).
 * Used when SSE omits followups (legacy stream) or for hydration of saved sessions.
 */

const BOILERPLATE_RE = /^\s*\*?\s*Would you like optimization recommendations.*?\*?\s*$/gim;
const BOLD_RE = /\*\*([^*]{2,64})\*\*/g;
const MONEY_RE = /^[₹$]|^\d/;

export function stripStaticFollowupBoilerplate(text) {
  if (!text) return text;
  return text.replace(BOILERPLATE_RE, "").replace(/\n{3,}/g, "\n\n").trim();
}

function dedupe(items) {
  const seen = new Set();
  const out = [];
  for (const item of items) {
    const key = item.trim().toLowerCase();
    if (!key || seen.has(key)) continue;
    seen.add(key);
    out.push(item.trim());
  }
  return out;
}

function similarToQuery(question, userQuery) {
  const q = question.toLowerCase();
  const u = (userQuery || "").toLowerCase();
  if (q === u) return true;
  if (u.length > 12 && q.includes(u)) return true;
  if (q.length > 12 && u.includes(q)) return true;
  return false;
}

function resourceNames(text, scanData) {
  const names = [];
  for (const row of scanData?.costs_by_resource || []) {
    if (row.resource_name) names.push(row.resource_name);
  }
  for (const row of scanData?.idle_web_apps || scanData?.signals?.idle_web_apps || []) {
    const n = row.name || row.resource_name;
    if (n) names.push(n);
  }
  let m;
  BOLD_RE.lastIndex = 0;
  while ((m = BOLD_RE.exec(text || "")) !== null) {
    const cand = m[1].trim();
    if (MONEY_RE.test(cand) || cand.includes("%") || cand.split(/\s+/).length > 6) continue;
    names.push(cand);
  }
  return dedupe(names).slice(0, 5);
}

function topRg(scanData) {
  const rows = scanData?.costs_by_resource_group || [];
  if (rows[0]?.resource_group) return rows[0].resource_group;
  const rgs = scanData?.resource_groups || [];
  if (rgs[0]?.name) return rgs[0].name;
  return null;
}

function detectPattern(userQuery) {
  const q = (userQuery || "").toLowerCase();
  if (/\b(idle|underutil|utilization|utilisation|cpu|memory)\b/.test(q)) return "utilization";
  if (/\b(how many|count|inventory|total resources)\b/.test(q)) return "inventory_sql";
  if (/\b(cost|spend|billing|driver|expensive|finops)\b/.test(q)) return "cost_analysis";
  return "general";
}

function isRecommendationQuery(userQuery) {
  const q = (userQuery || "").toLowerCase();
  if (/\b(top|breakdown|show|list|what are|driver|spend|cost)\b/.test(q)
    && !/\b(optimi[sz]|recommend|save|reduce|fix|how can|how do)\b/.test(q)) {
    return false;
  }
  return /\b(optimi[sz]|recommend|save|reduce|fix|how can|how do|action|rightsiz)\b/.test(q);
}

export function suggestFollowupQuestions(
  userQuery,
  assistantText,
  scanData = null,
  { queryPattern = null, wantsRecommendations = null, maxQuestions = 3 } = {},
) {
  const text = stripStaticFollowupBoilerplate(assistantText);
  const pattern = queryPattern || detectPattern(userQuery);
  const wantsRec = wantsRecommendations ?? isRecommendationQuery(userQuery);
  const resources = resourceNames(text, scanData);
  const top = resources[0] || null;
  const second = resources[1] || null;
  const rg = topRg(scanData);
  const idle = scanData?.idle_web_apps || scanData?.signals?.idle_web_apps || [];
  const candidates = [];

  if (wantsRec) {
    if (top) candidates.push(`What is the estimated monthly savings if we optimize ${top}?`);
    candidates.push("Which advisor recommendation should we prioritize first?");
    if (rg) candidates.push(`Show a cost vs utilization view for resources in ${rg}.`);
  } else if (pattern === "cost_analysis") {
    if (top) {
      candidates.push(`How can I optimize spend on ${top}?`);
      candidates.push(`Show utilization and idle signals for ${top}.`);
    }
    if (second && top) candidates.push(`Compare ${top} vs ${second} — cost and usage drivers.`);
    if (rg) candidates.push(`Break down spend by service type in ${rg}.`);
    candidates.push("Which resource group has the highest cost concentration?");
  } else if (pattern === "utilization") {
    if (idle.length) {
      candidates.push(
        `Which ${idle.length} idle web app${idle.length === 1 ? "" : "s"} are safe to stop or delete?`,
      );
    }
    if (top) candidates.push(`What is the monthly cost impact of ${top}?`);
    candidates.push("Show underutilized compute and database resources.");
  } else if (pattern === "inventory_sql") {
    candidates.push("Which resource types contribute the most to total spend?");
    if (rg) candidates.push(`List the highest-cost resources in ${rg}.`);
    candidates.push("What are the top cost drivers in this subscription?");
  } else {
    if (top) candidates.push(`Tell me more about cost and usage for ${top}.`);
    candidates.push("What are the top cost drivers in this subscription?");
    candidates.push("Show me idle or underutilized resources.");
  }

  if ((userQuery || "").toLowerCase().includes("resource group") && rg && !wantsRec) {
    candidates.unshift(`Would you like optimization recommendations for ${rg}?`);
  }
  if (top && !wantsRec && pattern === "cost_analysis") {
    candidates.push(`Would you like optimization recommendations for ${top}?`);
  }

  const filtered = [];
  for (const q of dedupe(candidates)) {
    if (similarToQuery(q, userQuery)) continue;
    filtered.push(q);
    if (filtered.length >= maxQuestions) break;
  }
  return filtered;
}
