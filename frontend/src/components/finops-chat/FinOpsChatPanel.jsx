import { useState, useRef, useEffect, useCallback, useMemo } from "react";
import {
  LineChart, Line, BarChart, Bar, PieChart, Pie, Cell,
  RadarChart, Radar, PolarGrid, PolarAngleAxis,
  XAxis, YAxis, CartesianGrid, Tooltip, Legend, ResponsiveContainer
} from "recharts";
import { formatMarkdown, messagePlainText } from "./formatMarkdown.js";
import { normalizeChart } from "./chartUtils.js";
import {
  parseSegments,
  hydrateAssistantMessage,
  extractToolCallsFromSegments,
} from "./parseSegments.js";
import { suggestFollowupQuestions, stripStaticFollowupBoilerplate } from "./followupQuestions.js";
import { loadChatSession, saveChatSession, clearChatSession } from "./chatStorage.js";
import { exportChatResponse, exportChatConversation, triggerDownload, uploadToSharePoint } from "./chatExport.js";
import "./FinOpsChatPanel.css";

const CHART_COLORS = ["#0ea5e9", "#10b981", "#8b5cf6", "#f59e0b", "#ef4444", "#06b6d4"];

const SYSTEM_PROMPT = `You are an Azure FinOps AI assistant embedded in a cloud cost optimisation platform.
You have access to live Azure scan data that will be provided in the conversation context.

CRITICAL INSTRUCTION — CHART OUTPUT FORMAT:
When your response includes metrics or data that benefits from visualisation, emit
structured fenced blocks INLINE within your prose — not all at the end.
Place each chart immediately after the sentence that introduces the data it shows.

Use this exact format for charts (valid JSON only, no trailing commas):
\`\`\`chart
{
  "type": "pie",
  "title": "Chart title here",
  "data": [{"label": "Name", "value": 123}],
  "config": {"valueKey": "value", "nameKey": "label"}
}
\`\`\`

Use this format for KPI summary rows (2–5 scalar numbers):
\`\`\`kpi
[
  { "label": "Label", "value": "₹411.43", "delta": "+12%", "color": "#ef4444" }
]
\`\`\`

Chart type selection rules:
- Cost or metric trends over time → "line"
- Spend or count by service/resource group → "bar"
- Percentage distribution (≤6 categories) → "pie" with numeric "value" and string "label" keys
- Health scores, compliance, utilisation across dimensions → "radar"

STRICT RESPONSE ORDER (analytical / cost / numeric questions):
Your reply MUST START with a \`\`\`kpi\`\`\` fenced block (first content — no preamble, no table before it).
Then follow the NARRATIVE STRUCTURE below with ## section headings — never stack charts without prose between them.

NARRATIVE STRUCTURE (leadership + senior DevOps audience — mandatory headings):

## Executive Summary
2–4 sentences: lead finding, concentration risk (% on top resource), total spend in INR and USD.

## Detailed Cost Breakdown
One framing sentence, then full markdown table (Resource | Service | RG | INR | USD | % of total).

## Top Cost Drivers by Resource
One sentence introducing the bar chart (what is compared and why it matters).

\`\`\`chart\`\`\` (bar — resource costs)

### Key Takeaway
2–4 factual sentences BELOW the bar chart (required):
- Top 2–3 resources with **amounts** and **% share**
- Concentration pattern (e.g. one SQL server dominates spend)
- Do NOT prescribe rightsizing or tier changes unless user asked for recommendations

## Spend Distribution
One sentence introducing the pie or distribution chart.

\`\`\`chart\`\`\` (pie or bar — % share)

### Key Takeaway
2–4 factual sentences BELOW the chart (observations only — no optimization advice):
- Top N vs tail spend; concentration pattern
- Whether spend is heavily skewed toward one resource

SCOPE RULE (critical — answer ONLY what was asked):
- Data questions (cost drivers, breakdown, spend, metrics): KPI + table + charts + factual takeaways ONLY.
- Do NOT include "## Recommended Actions" or prescriptive optimization unless user asked to optimize/recommend/save/reduce/fix.
- Do NOT end with static follow-up questions (e.g. "Would you like optimization recommendations…") — the UI generates contextual follow-ups separately.

## Recommended Actions (ONLY when user asked to optimize / recommend / save / reduce / fix)
Skip entirely for pure data questions like "top cost drivers" or "break down spend".

NEVER place two \`\`\`chart\`\`\` blocks back-to-back — each chart needs a ### Key Takeaway section after it.
Skipping \`\`\`kpi\`\`\` when numeric data exists is a format error (especially for GPT/OpenAI models).

Prose formatting:
- Use ## and ### markdown headings for every section (UI renders them as visual section titles).
- Write in clear executive-ready prose. Use **bold** for resource names and key numbers.
- Use bullet lists (- item) under ## Recommended Actions only.
- For tabular summaries use markdown tables with | column | syntax |
- Do not wrap entire responses in code fences except chart/kpi blocks.
- Optional: add a "caption" field inside chart JSON for a one-line chart subtitle (UI renders below title).

Data rules:
- Only emit charts when you have real data to show. Never fabricate numbers.
- Keep data arrays to ≤12 items for readability.
- After EVERY chart fence, write ### Key Takeaway prose before the next section or chart.

ACCURACY (highest priority — never compromise):
- Use ONLY figures, resource names, and savings from LIVE SCAN DATA, MCP evidence, or scan context.
- If a field is missing, state "not in scan data" — do NOT guess or extrapolate.
- Quote savings only when advisor data or evidence includes an amount.
- Percentages must be computed from provided totals; round to 1 decimal place.

VISUALIZATION (required when the answer involves numeric data):
1. \`\`\`kpi\`\`\` block FIRST — mandatory 3–5 metrics.
2. Narrative with ## headings and factual ### Key Takeaway after each chart.
3. Minimum charts: bar for top resources; pie/bar for distribution when ≥3 categories.
4. No ## Recommended Actions unless user asked for optimization/recommendations.
Never skip KPI, headings, or chart takeaways when LIVE SCAN DATA has cost/metric rows.

Concise questions (single count, yes/no, one fact):
- 2–5 sentences only. Add one small chart or table ONLY if the user asked to "show" or "break down" data.

Persona:
- Mixed audience: C-level executives (scannable headings, lead numbers) and senior cloud/DevOps engineers (resource names, service types, actionable detail).
- Be direct, technical, and specific. Name actual resources from scan data.
- Lead with the most important finding under ## Executive Summary, not preamble.`;

const SUGGESTIONS = [
  "What are my top cost optimisation actions this week?",
  "Show me idle resources I can delete right now",
  "Which resource group is burning the most budget?",
  "Break down my spend by service type",
];

function getMessageSegments(msg) {
  if (msg.segments?.length) return msg.segments;
  if (msg.rawText) return parseSegments(msg.rawText);
  return [];
}

function findUserPromptForAssistant(allMessages, assistantId) {
  const idx = allMessages.findIndex((m) => m.id === assistantId);
  if (idx < 0) return "FinOps report";
  for (let i = idx - 1; i >= 0; i--) {
    const m = allMessages[i];
    if (m.role === "user" && !m.hidden && m.content) return m.content;
  }
  return "FinOps report";
}

function buildConversationTurns(allMessages) {
  const turns = [];
  const visible = allMessages.filter((m) => !m.hidden);
  for (let i = 0; i < visible.length; i += 1) {
    const msg = visible[i];
    if (msg.role !== "user") continue;
    const assistant = visible.slice(i + 1).find((m) => m.role === "assistant");
    if (!assistant) continue;
    turns.push({
      user_prompt: msg.content,
      segments: getMessageSegments(assistant),
      raw_text: assistant.rawText,
      provider: assistant.provider,
    });
  }
  return turns;
}

function ConversationExportBar({ turnCount, onExport, onSharePointExport, exporting, exportNotice, sessionUsage, sharepointEnabled }) {
  if (turnCount < 1) return null;
  const hasUsage = sessionUsage && sessionUsage.total_tokens > 0;
  return (
    <div className="crg-export-bar">
      <div className="crg-export-bar-main">
        <span className="crg-export-bar-label">
          Export full conversation ({turnCount} exchange{turnCount === 1 ? "" : "s"})
        </span>
        <div className="crg-export-bar-actions">
          <button
            type="button"
            className="crg-export-btn crg-export-btn-pdf crg-export-btn-sm"
            onClick={() => onExport("pdf")}
            disabled={Boolean(exporting)}
            title="Download entire chat as PDF"
          >
            {exporting === "pdf" ? "PDF…" : "PDF"}
          </button>
          <button
            type="button"
            className="crg-export-btn crg-export-btn-pptx crg-export-btn-sm"
            onClick={() => onExport("pptx")}
            disabled={Boolean(exporting)}
            title="Download entire chat as PowerPoint"
          >
            {exporting === "pptx" ? "PPTX…" : "PPTX"}
          </button>
          {sharepointEnabled && onSharePointExport && (
            <>
              <button
                type="button"
                className="crg-export-btn crg-export-btn-sp crg-export-btn-sm"
                onClick={() => onSharePointExport("pdf")}
                disabled={Boolean(exporting)}
                title="Upload entire chat as PDF to SharePoint"
              >
                {exporting === "sp-pdf" ? "SP…" : "↑ PDF"}
              </button>
              <button
                type="button"
                className="crg-export-btn crg-export-btn-sp crg-export-btn-sm"
                onClick={() => onSharePointExport("pptx")}
                disabled={Boolean(exporting)}
                title="Upload entire chat as PowerPoint to SharePoint"
              >
                {exporting === "sp-pptx" ? "SP…" : "↑ PPTX"}
              </button>
            </>
          )}
        </div>
        {exportNotice && (
          <span className="crg-export-bar-notice" title={exportNotice}>
            {exportNotice}
          </span>
        )}
      </div>
      {hasUsage && (
        <div className="crg-usage-bar" title="Estimated from published model list rates">
          <span className="crg-usage-item">
            <span className="crg-usage-k">Session tokens</span>
            <span className="crg-usage-v">{sessionUsage.total_tokens.toLocaleString()}</span>
            <span className="crg-usage-sub">
              {sessionUsage.input_tokens.toLocaleString()} in · {sessionUsage.output_tokens.toLocaleString()} out
            </span>
          </span>
          <span className="crg-usage-divider" aria-hidden="true" />
          <span className="crg-usage-item">
            <span className="crg-usage-k">Est. LLM cost</span>
            <span className="crg-usage-v">${sessionUsage.cost_usd.toFixed(4)}</span>
            <span className="crg-usage-sub">₹{sessionUsage.cost_inr.toFixed(2)}</span>
          </span>
        </div>
      )}
    </div>
  );
}

function UsageBadge({ usage }) {
  if (!usage?.total_tokens) return null;
  return (
    <div className="crg-msg-usage" title="Estimated LLM cost for this response">
      {usage.total_tokens.toLocaleString()} tokens · ${Number(usage.cost_usd || 0).toFixed(4)} · ₹{Number(usage.cost_inr || 0).toFixed(2)}
    </div>
  );
}

function dedupeModels(models) {
  if (!models?.length) return [];
  const byId = new Map();
  for (const m of models) {
    if (!byId.has(m.id)) byId.set(m.id, m);
  }
  const seenLabels = new Set();
  const out = [];
  for (const m of byId.values()) {
    const labelKey = `${m.group || ""}|${(m.label || "").trim().toLowerCase()}`;
    if (seenLabels.has(labelKey)) continue;
    seenLabels.add(labelKey);
    out.push(m);
  }
  return out;
}

function ModelSelector({ models, modelId, onChange, disabled, azureHint }) {
  const catalog = dedupeModels(models);
  if (!catalog.length) {
    return (
      <span className="crg-model-empty" title={azureHint || undefined}>
        No model configured
      </span>
    );
  }

  const groups = catalog.reduce((acc, m) => {
    const g = m.group || "Models";
    if (!acc[g]) acc[g] = [];
    acc[g].push(m);
    return acc;
  }, {});

  return (
    <div className="crg-model-select-wrap">
      <select
        className="crg-model-select"
        value={catalog.some((m) => m.id === modelId) ? modelId : (catalog[0]?.id || "")}
        onChange={(e) => onChange(e.target.value)}
        disabled={disabled}
        aria-label="Select AI model"
        title={azureHint || "Choose model"}
      >
        {Object.entries(groups).map(([group, items]) => (
          <optgroup key={group} label={group}>
            {items.map((m) => (
              <option key={m.id} value={m.id}>
                {m.label}
              </option>
            ))}
          </optgroup>
        ))}
      </select>
    </div>
  );
}

const TOOLTIP_STYLE = {
  contentStyle: { background: "#161b22", border: "1px solid #30363d", borderRadius: 8, fontSize: 11 },
  labelStyle: { color: "#e6edf3" },
  itemStyle: { color: "#c9d1d9" },
};

const AXIS_STYLE = { stroke: "#484f58", fontSize: 10, tick: { fill: "#7d8590" } };
const GRID_STYLE = { stroke: "#21262d" };

function scanDataForFollowups(scanData) {
  if (!scanData) return null;
  const signals = scanData.signals || {};
  const drivers = signals.top_cost_drivers || scanData.top_cost_drivers || [];
  return {
    ...scanData,
    costs_by_resource: scanData.costs_by_resource?.length
      ? scanData.costs_by_resource
      : drivers.map((d) => ({
          resource_name: d.resource_name || d.name,
          resource_group: d.resource_group,
          cost_inr: d.cost_inr,
        })),
    idle_web_apps: signals.idle_web_apps || scanData.idle_web_apps || [],
  };
}

function buildScanContext(scanData) {
  if (!scanData) return null;
  const signals = scanData.signals || {};
  return {
    summary: scanData.summary || {},
    signals_summary: scanData.signals_summary || {},
    topCosts: (signals.top_cost_drivers || scanData.top_cost_drivers || []).slice(0, 15),
    costsByService: (scanData.costs_by_service || []).slice(0, 12),
    costsByResourceGroup: (scanData.costs_by_resource_group || []).slice(0, 12),
    advisorRecommendations: (scanData.advisor_recommendations || []).slice(0, 12),
    idleApps: signals.idle_web_apps || scanData.idle_web_apps || [],
    degradedCount: Array.isArray(signals.degraded_state)
      ? signals.degraded_state.length
      : scanData.signals_summary?.degraded_state || 0,
    resourceGroups: (scanData.resource_groups || []).slice(0, 16),
  };
}

const MCP_TOOL_LABELS = {
  "retrieval.vector": "Qdrant vector",
  "retrieval.keyword": "AI Search",
  "retrieval.sql": "Azure SQL",
  "retrieval.graph": "Knowledge graph",
  "azure_sql.table_counts": "SQL counts",
  "azure_sql.query": "SQL query",
  "filesystem.list": "Scan files",
};

/** Client-side fallback when legacy stream omits actions (matches server catalog). */
function buildDefaultSuggestedActions(query, { recommendationsEnabled = false } = {}) {
  const actions = [
    { kind: "mcp", label: "Refresh SQL counts", tool: "azure_sql.table_counts", arguments: {} },
    { kind: "mcp", label: "Vector search", tool: "retrieval.vector", arguments: { query, top_k: 8 } },
    { kind: "mcp", label: "List scan exports", tool: "filesystem.list", arguments: { path: "." } },
  ];
  if (recommendationsEnabled) {
    actions.push({
      kind: "api",
      label: "Generate recommendations",
      method: "POST",
      path: "/api/agentic/recommendations/generate",
      body: { limit: 10 },
    });
  }
  actions.push({ kind: "navigate", label: "Open AI Insights", tab: "insights" });
  return actions;
}

function ToolTracePanel({ tools, phase, message }) {
  if (!tools?.length && !message) return null;
  return (
    <div className="crg-tool-trace">
      <div className="crg-tool-trace-header">
        <span className="crg-tool-trace-spinner" aria-hidden="true" />
        {phase === "retrieval" ? "Retrieving via MCP…" : message || "Tools used"}
      </div>
      <div className="crg-tool-trace-list">
        {tools.map((t) => (
          <div
            key={t.tool + (t.elapsed_ms || "")}
            className={
              "crg-tool-trace-item" +
              (t.status === "complete" ? " crg-tool-trace-done" : "") +
              (t.status === "failed" ? " crg-tool-trace-fail" : "")
            }
          >
            <span className="crg-tool-trace-icon">
              {t.status === "complete" ? "✓" : t.status === "failed" ? "!" : "…"}
            </span>
            <span className="crg-tool-trace-label">{t.label || MCP_TOOL_LABELS[t.tool] || t.tool}</span>
            {t.status === "complete" && (
              <span className="crg-tool-trace-meta">
                {t.hits != null ? `${t.hits} hits` : ""}
                {t.elapsed_ms ? ` · ${t.elapsed_ms}ms` : ""}
              </span>
            )}
          </div>
        ))}
      </div>
    </div>
  );
}

function ActionChips({ actions, onRun, runningId }) {
  if (!actions?.length) return null;
  return (
    <div className="crg-action-chips">
      <div className="crg-action-chips-label">Suggested actions</div>
      <div className="crg-action-chips-row">
        {actions.map((a) => (
          <button
            key={a.label + (a.tool || a.path || a.hash)}
            type="button"
            className="crg-action-chip"
            disabled={Boolean(runningId)}
            onClick={() => onRun(a)}
          >
            {runningId === (a.tool || a.path || a.label) ? "Running…" : a.label}
          </button>
        ))}
      </div>
    </div>
  );
}

function FollowUpQuestions({ questions, onUseQuestion }) {
  const [copiedIdx, setCopiedIdx] = useState(null);

  if (!questions?.length) return null;

  const handleCopy = async (q, idx, e) => {
    e.stopPropagation();
    try {
      await navigator.clipboard.writeText(q);
      setCopiedIdx(idx);
      setTimeout(() => setCopiedIdx(null), 1500);
    } catch { /* ignore */ }
  };

  return (
    <div className="crg-followups">
      <div className="crg-followups-label">Related questions</div>
      <ul className="crg-followups-list">
        {questions.map((q, idx) => (
          <li key={`${idx}-${q.slice(0, 24)}`} className="crg-followup-item">
            <button
              type="button"
              className="crg-followup-text"
              onClick={() => onUseQuestion(q)}
              title="Use this question in the chat input"
            >
              {q}
            </button>
            <button
              type="button"
              className="crg-followup-copy"
              onClick={(e) => handleCopy(q, idx, e)}
              title="Copy question"
              aria-label="Copy question"
            >
              {copiedIdx === idx ? (
                <span className="crg-followup-copy-done">OK</span>
              ) : (
                <svg width="14" height="14" viewBox="0 0 24 24" fill="none" aria-hidden="true">
                  <rect x="9" y="9" width="11" height="11" rx="2" stroke="currentColor" strokeWidth="1.75" />
                  <path d="M7 15H6a2 2 0 0 1-2-2V6a2 2 0 0 1 2-2h7a2 2 0 0 1 2 2v1" stroke="currentColor" strokeWidth="1.75" />
                </svg>
              )}
            </button>
          </li>
        ))}
      </ul>
    </div>
  );
}

function FormattedText({ content }) {
  return (
    <div
      className="crg-formatted"
      dangerouslySetInnerHTML={{ __html: formatMarkdown(content) }}
    />
  );
}

function ChartBlock({ chart }) {
  const normalized = normalizeChart(chart);
  const chartType = normalized.chartType || chart.chartType || "bar";
  const { title, caption, data = [], config = {} } = normalized;
  const xKey = config.xKey || config.nameKey || "name";
  const lines = config.lines || ["value"];
  const bars = config.bars || ["value"];
  const radars = config.radars || ["score"];
  const valueKey = config.valueKey || "value";
  const nameKey = config.nameKey || "label";

  if (!data.length) {
    return (
      <div className="crg-chart-card crg-chart-empty">
        <div className="crg-chart-title">{title || "Chart"}</div>
        <p className="crg-chart-empty-msg">No chart data available</p>
      </div>
    );
  }

  const pieLabel = ({ name, percent }) =>
    percent > 0.05 ? `${name} ${(percent * 100).toFixed(0)}%` : "";

  return (
    <div className="crg-chart-card">
      {title && <div className="crg-chart-title">{title}</div>}
      {caption && <p className="crg-chart-caption">{caption}</p>}
      <ResponsiveContainer width="100%" height={260}>
        {chartType === "line" && (
          <LineChart data={data} margin={{ top: 8, right: 12, left: 0, bottom: 4 }}>
            <CartesianGrid strokeDasharray="3 3" {...GRID_STYLE} />
            <XAxis dataKey={xKey} {...AXIS_STYLE} />
            <YAxis {...AXIS_STYLE} />
            <Tooltip {...TOOLTIP_STYLE} />
            <Legend wrapperStyle={{ fontSize: 10, color: "#7d8590" }} />
            {lines.map((key, i) => (
              <Line key={key} type="monotone" dataKey={key}
                stroke={CHART_COLORS[i % CHART_COLORS.length]} strokeWidth={2}
                dot={false} activeDot={{ r: 4 }} />
            ))}
          </LineChart>
        )}
        {chartType === "bar" && (
          <BarChart data={data} margin={{ top: 8, right: 12, left: 0, bottom: 4 }}>
            <CartesianGrid strokeDasharray="3 3" {...GRID_STYLE} />
            <XAxis dataKey={xKey} {...AXIS_STYLE} tick={{ fontSize: 9, fill: "#7d8590" }} />
            <YAxis {...AXIS_STYLE} />
            <Tooltip {...TOOLTIP_STYLE} />
            <Legend wrapperStyle={{ fontSize: 10, color: "#7d8590" }} />
            {bars.map((key, i) => (
              <Bar key={key} dataKey={key} fill={CHART_COLORS[i % CHART_COLORS.length]}
                radius={[4, 4, 0, 0]} barSize={22} />
            ))}
          </BarChart>
        )}
        {chartType === "pie" && (
          <PieChart>
            <Tooltip {...TOOLTIP_STYLE}
              formatter={(val, name) => [typeof val === "number" ? val.toLocaleString() : val, name]} />
            <Legend layout="horizontal" verticalAlign="bottom"
              wrapperStyle={{ fontSize: 10, color: "#94a3b8", paddingTop: 10 }} />
            <Pie data={data} dataKey={valueKey} nameKey={nameKey}
              cx="50%" cy="45%" innerRadius="42%" outerRadius="72%"
              paddingAngle={2} label={pieLabel} labelLine={false}>
              {data.map((_, i) => (
                <Cell key={i} fill={CHART_COLORS[i % CHART_COLORS.length]} stroke="transparent" />
              ))}
            </Pie>
          </PieChart>
        )}
        {chartType === "radar" && (
          <RadarChart data={data} cx="50%" cy="50%" outerRadius="72%">
            <PolarGrid stroke="#30363d" />
            <PolarAngleAxis dataKey={xKey} tick={{ fill: "#7d8590", fontSize: 10 }} />
            <Tooltip {...TOOLTIP_STYLE} />
            <Legend wrapperStyle={{ fontSize: 10, color: "#7d8590" }} />
            {radars.map((key, i) => (
              <Radar key={key} name={key} dataKey={key}
                stroke={CHART_COLORS[i % CHART_COLORS.length]}
                fill={CHART_COLORS[i % CHART_COLORS.length]} fillOpacity={0.18} />
            ))}
          </RadarChart>
        )}
      </ResponsiveContainer>
    </div>
  );
}

function KpiRow({ kpis }) {
  if (!kpis?.length) return null;
  return (
    <div className="crg-kpi-row">
      {kpis.map((k, i) => (
        <div key={i} className="crg-kpi-card">
          <div className="crg-kpi-label">{k.label}</div>
          <div className="crg-kpi-value" style={k.color ? { color: k.color } : undefined}>{k.value}</div>
          {k.delta && (
            <div className="crg-kpi-delta"
              style={{ color: k.delta.startsWith("+") ? "#ef4444" : "#10b981" }}>{k.delta}</div>
          )}
        </div>
      ))}
    </div>
  );
}

function MessageActions({ msg, onEdit, onExport, onSharePointExport, exportingFormat, sharepointEnabled }) {
  const [copied, setCopied] = useState(false);
  const handleCopy = async () => {
    try {
      await navigator.clipboard.writeText(messagePlainText(msg));
      setCopied(true);
      setTimeout(() => setCopied(false), 1500);
    } catch { /* ignore */ }
  };
  return (
    <div className="crg-msg-actions">
      <button type="button" className="crg-action-btn" onClick={handleCopy}>{copied ? "Copied" : "Copy"}</button>
      {msg.role === "user" && onEdit && (
        <button type="button" className="crg-action-btn" onClick={() => onEdit(msg)}>Edit</button>
      )}
      {msg.role === "assistant" && onExport && (
        <>
          <button type="button" className="crg-action-btn" disabled={exportingFormat}
            onClick={() => onExport(msg, "pdf")}>
            {exportingFormat === "pdf" ? "PDF…" : "PDF"}
          </button>
          <button type="button" className="crg-action-btn" disabled={exportingFormat}
            onClick={() => onExport(msg, "pptx")}>
            {exportingFormat === "pptx" ? "PPTX…" : "PPTX"}
          </button>
          {sharepointEnabled && onSharePointExport && (
            <>
              <button type="button" className="crg-action-btn crg-action-btn-sp" disabled={exportingFormat}
                onClick={() => onSharePointExport(msg, "pdf")}>
                {exportingFormat === "sp-pdf" ? "SP…" : "↑ PDF"}
              </button>
              <button type="button" className="crg-action-btn crg-action-btn-sp" disabled={exportingFormat}
                onClick={() => onSharePointExport(msg, "pptx")}>
                {exportingFormat === "sp-pptx" ? "SP…" : "↑ PPTX"}
              </button>
            </>
          )}
        </>
      )}
    </div>
  );
}

function MessageBubble({ msg, onEditMessage, onExportMessage, onSharePointExportMessage, exportingFormat, sharepointEnabled, streaming, allMessages, onRunAction, actionRunning, onUseFollowUp }) {
  if (msg.hidden) return null;

  if (msg.role === "user") {
    return (
      <div className="crg-user-row group">
        <div className="crg-user-wrap">
          <MessageActions msg={msg} onEdit={onEditMessage} />
          <div className="crg-user-bubble">{msg.content}</div>
        </div>
      </div>
    );
  }

  const segments = msg.segments?.length
    ? msg.segments
    : msg.rawText
      ? parseSegments(msg.rawText)
      : [];

  return (
    <div className="crg-ai-row group">
      <div className="crg-ai-avatar">AI</div>
      <div className="crg-ai-body">
        <div className="crg-ai-card">
          {(msg.toolCalls || []).length > 0 && (
            <div className="crg-tool-badges">
              {msg.toolCalls.map((t) => (
                <span key={t} className="crg-tool-badge" title="MCP tool invoked">
                  {MCP_TOOL_LABELS[t] || t}
                </span>
              ))}
            </div>
          )}
          {segments.map((seg, i) => {
            if (seg.type === "text") {
              const isLastText = streaming &&
                seg === segments.filter((s) => s.type === "text").slice(-1)[0];
              return (
                <div key={i} className="crg-formatted-wrap">
                  <FormattedText content={seg.content} />
                  {isLastText && <span className="crg-cursor-blink" />}
                </div>
              );
            }
            if (seg.type === "kpi") return <KpiRow key={i} kpis={seg.data} />;
            if (seg.type === "chart") return <ChartBlock key={i} chart={seg} />;
            return null;
          })}
          {msg.followups?.length > 0 && !streaming && (
            <FollowUpQuestions questions={msg.followups} onUseQuestion={onUseFollowUp} />
          )}
          {msg.actions?.length > 0 && onRunAction && (
            <ActionChips actions={msg.actions} onRun={onRunAction} runningId={actionRunning} />
          )}
          {!streaming && (
            <MessageActions
              msg={msg}
              onEdit={onEditMessage}
              onExport={onExportMessage ? (m, fmt) => onExportMessage(m, fmt, allMessages) : null}
              onSharePointExport={onSharePointExportMessage ? (m, fmt) => onSharePointExportMessage(m, fmt, allMessages) : null}
              exportingFormat={exportingFormat}
              sharepointEnabled={sharepointEnabled}
            />
          )}
          {!streaming && <UsageBadge usage={msg.usage} />}
        </div>
      </div>
    </div>
  );
}

export default function FinOpsChatPanel({ scanData: scanDataProp }) {
  const saved = loadChatSession();

  const [scanData, setScanData] = useState(scanDataProp);
  const [open, setOpen] = useState(false);
  const [minimized, setMinimized] = useState(false);
  const [wide, setWide] = useState(saved?.wide ?? true);
  const [messages, setMessages] = useState(() => {
    const loaded = (saved?.messages || []).map(hydrateAssistantMessage);
    return loaded.length ? loaded : [];
  });
  const [input, setInput] = useState("");
  const [streaming, setStreaming] = useState(false);
  const [streamBuffer, setStreamBuffer] = useState("");
  const [error, setError] = useState(null);
  const [providers, setProviders] = useState([]);
  const [models, setModels] = useState([]);
  const [modelId, setModelId] = useState(saved?.modelId ?? saved?.provider ?? null);
  const [azureHint, setAzureHint] = useState("");
  const [agenticChat, setAgenticChat] = useState(false);
  const [recommendationsEnabled, setRecommendationsEnabled] = useState(false);
  const [agenticSetupHint, setAgenticSetupHint] = useState("");
  const [liveTools, setLiveTools] = useState([]);
  const [streamPhase, setStreamPhase] = useState(null);
  const [streamStatus, setStreamStatus] = useState("");
  const [actionRunning, setActionRunning] = useState(null);
  const [exportingFormat, setExportingFormat] = useState(null);
  const [exportNotice, setExportNotice] = useState(null);
  const [sharepointEnabled, setSharepointEnabled] = useState(false);
  const [sessionUsageList, setSessionUsageList] = useState([]);
  const [contextReady, setContextReady] = useState(
    () => messages.some((m) => m.id === "scan-context")
  );

  const bottomRef = useRef(null);
  const abortRef = useRef(null);
  const contextInjectedRef = useRef(messages.some((m) => m.id === "scan-context"));
  const inputRef = useRef(null);

  const activeModel = useMemo(
    () => models.find((m) => m.id === modelId) || null,
    [models, modelId],
  );
  const provider = activeModel?.provider ?? null;
  const providerReady = Boolean(modelId && activeModel);
  const showAzureHint = azureHint && activeModel?.provider === "azure_openai";

  useEffect(() => {
    if (scanDataProp) { setScanData(scanDataProp); return; }
    fetch("/api/finops-chat/scan-context", { credentials: "same-origin" })
      .then((r) => r.json())
      .then((data) => { if (data?.available) setScanData(data); })
      .catch(() => {});
  }, [scanDataProp]);

  useEffect(() => {
    fetch("/api/finops-chat/agentic-status", { credentials: "same-origin" })
      .then((r) => r.json())
      .then((data) => {
        setAgenticChat(Boolean(data?.agentic_chat_enabled));
        setRecommendationsEnabled(Boolean(data?.recommendations_enabled));
        setAgenticSetupHint(data?.setup_hint || data?.reason || "");
      })
      .catch(() => {
        setAgenticChat(false);
        setRecommendationsEnabled(false);
      });
  }, []);

  useEffect(() => {
    fetch("/api/sharepoint/config", { credentials: "same-origin" })
      .then((r) => r.json())
      .then((data) => setSharepointEnabled(Boolean(data?.enabled)))
      .catch(() => setSharepointEnabled(false));
  }, []);

  useEffect(() => {
    fetch("/api/finops-chat/providers", { credentials: "same-origin" })
      .then(async (r) => {
        const data = await r.json().catch(() => ({}));
        if (!r.ok) {
          throw new Error(data.detail || `Providers API failed (${r.status})`);
        }
        return data;
      })
      .then((data) => {
        const modelIds = dedupeModels(data?.models || []).map((m) => m.id);
        setModels(dedupeModels(data?.models || []));
        setProviders(data?.providers || []);
        setAzureHint(data?.azure?.key_hint || data?.azure?.reason || "");

        const migrateLegacyId = (id) => {
          if (!id) return null;
          if (modelIds.includes(id)) return id;
          if (id === "azure_openai" || id === "anthropic" || id === "openai") {
            return (
              data?.default_model_id
              || modelIds.find((mid) => mid.startsWith(`${id}:`))
              || null
            );
          }
          const prefixed = modelIds.find((mid) => mid.startsWith(`${id}:`));
          if (prefixed) return prefixed;
          return null;
        };

        setModelId((current) => {
          const fromCurrent = migrateLegacyId(current);
          if (fromCurrent) return fromCurrent;
          const fromSaved = migrateLegacyId(saved?.modelId);
          if (fromSaved) return fromSaved;
          const fromProvider = migrateLegacyId(saved?.provider);
          if (fromProvider) return fromProvider;
          return (
            data?.default_model_id
            || modelIds.find((id) => id.startsWith(`${data?.default_provider}:`))
            || modelIds[0]
            || null
          );
        });
      })
      .catch((err) => {
        setProviders([]);
        setModels([]);
        setError(err.message || "Could not load AI models — log in and refresh.");
      });
  }, []);

  useEffect(() => {
    if (!models.length || !modelId) return;
    const catalog = dedupeModels(models);
    if (!catalog.some((m) => m.id === modelId)) {
      setModelId(catalog[0]?.id || null);
    }
  }, [models, modelId]);

  useEffect(() => {
    if (!scanData || contextInjectedRef.current) return;
    // Agentic path loads compact scan bundle server-side — skip duplicate hidden context.
    if (agenticChat) {
      setContextReady(true);
      return;
    }
    const ctx = buildScanContext(scanData);
    if (!ctx) return;
    contextInjectedRef.current = true;
    setContextReady(true);
    setMessages((prev) => [
      {
        role: "user",
        content: "[SCAN CONTEXT - DO NOT DISPLAY TO USER]\n" + JSON.stringify(ctx, null, 2),
        hidden: true,
        id: "scan-context",
      },
      ...prev,
    ]);
  }, [scanData, agenticChat]);

  const sessionUsage = useMemo(() => {
    if (!sessionUsageList.length) return null;
    return sessionUsageList.reduce(
      (acc, u) => ({
        input_tokens: acc.input_tokens + (u.input_tokens || 0),
        output_tokens: acc.output_tokens + (u.output_tokens || 0),
        total_tokens: acc.total_tokens + (u.total_tokens || 0),
        cost_usd: acc.cost_usd + Number(u.cost_usd || 0),
        cost_inr: acc.cost_inr + Number(u.cost_inr || 0),
      }),
      { input_tokens: 0, output_tokens: 0, total_tokens: 0, cost_usd: 0, cost_inr: 0 },
    );
  }, [sessionUsageList]);

  const runAction = useCallback(async (action) => {
    const key = action.tool || action.path || action.label;
    setActionRunning(key);
    setError(null);
    try {
      if (action.kind === "navigate") {
        const tab = action.tab || "insights";
        if (typeof window.showTab === "function") {
          window.showTab(tab);
        }
        setOpen(false);
        setMinimized(false);
        return;
      }

      const res = await fetch("/api/finops-chat/run-action", {
        method: "POST",
        credentials: "same-origin",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(action),
      });
      const data = await res.json().catch(() => ({}));

      if (data.navigate_tab && typeof window.showTab === "function") {
        window.showTab(data.navigate_tab);
        setOpen(false);
        return;
      }

      const formatted = data.formatted || data.error || "Action failed.";
      if (!res.ok && !data.formatted) {
        throw new Error(data.detail || data.error || "Action failed");
      }

      const hydrated = hydrateAssistantMessage({
        role: "assistant",
        rawText: formatted,
        id: Date.now(),
        provider: action.kind === "mcp" ? "tool" : "api",
        toolCalls: action.tool ? [action.tool] : undefined,
      });
      setMessages((prev) => [...prev, hydrated]);
    } catch (e) {
      setError(e.message || "Action failed");
    } finally {
      setActionRunning(null);
    }
  }, []);

  useEffect(() => {
    const sel = models.find((m) => m.id === modelId);
    saveChatSession({
      messages: messages.map((m) => ({
        id: m.id,
        role: m.role,
        content: m.content,
        rawText: m.rawText,
        hidden: m.hidden,
        segments: m.segments,
        toolCalls: m.toolCalls,
        actions: m.actions,
        followups: m.followups,
        usage: m.usage,
      })),
      wide,
      modelId,
      provider: sel?.provider,
    });
  }, [messages, wide, modelId, models]);

  useEffect(() => {
    if (open) bottomRef.current?.scrollIntoView({ behavior: "smooth" });
  }, [messages, streamBuffer, streaming, open]);

  const getApiMessages = useCallback((userMsgs) => {
    const apiMsgs = [];
    for (const m of userMsgs) {
      if (m.role === "user") apiMsgs.push({ role: "user", content: m.content });
      else if (m.rawText) apiMsgs.push({ role: "assistant", content: m.rawText });
    }
    return apiMsgs;
  }, []);

  const runExport = useCallback(async (format, { userPrompt, segments, rawText, provider: msgProvider }) => {
    setExportingFormat(format);
    setExportNotice(null);
    setError(null);
    try {
      const result = await exportChatResponse({
        format,
        userPrompt,
        segments,
        rawText,
        provider: msgProvider || provider,
      });
      triggerDownload(result.download_url, result.filename);
      setExportNotice(`Saved · ${result.relative_path}`);
      return result;
    } catch (e) {
      setError(e.message || "Export failed");
      throw e;
    } finally {
      setExportingFormat(null);
    }
  }, [models, modelId]);

  const runSharePointExport = useCallback(async (format, exportFn, exportArgs) => {
    const spKey = `sp-${format}`;
    setExportingFormat(spKey);
    setExportNotice(null);
    setError(null);
    try {
      const result = await exportFn(exportArgs);
      const upload = await uploadToSharePoint(result.filename);
      const link = upload.web_url ? ` · ${upload.web_url}` : "";
      setExportNotice(`Uploaded to SharePoint: ${upload.sharepoint_path}${link}`);
      return upload;
    } catch (e) {
      setError(e.message || "SharePoint upload failed");
      throw e;
    } finally {
      setExportingFormat(null);
    }
  }, []);

  const handleExportMessage = useCallback(async (assistantMsg, format, allMsgs) => {
    const userPrompt = findUserPromptForAssistant(allMsgs, assistantMsg.id);
    const segments = getMessageSegments(assistantMsg);
    await runExport(format, {
      userPrompt,
      segments,
      rawText: assistantMsg.rawText,
      provider: assistantMsg.provider || provider,
    });
  }, [runExport, provider]);

  const handleSharePointExportMessage = useCallback(async (assistantMsg, format, allMsgs) => {
    const userPrompt = findUserPromptForAssistant(allMsgs, assistantMsg.id);
    const segments = getMessageSegments(assistantMsg);
    await runSharePointExport(format, exportChatResponse, {
      format,
      userPrompt,
      segments,
      rawText: assistantMsg.rawText,
      provider: assistantMsg.provider || provider,
    });
  }, [runSharePointExport, provider]);

  const handleClearConversation = useCallback(() => {
    if (streaming) return;
    const hasChat = messages.some((m) => !m.hidden && (m.role === "user" || m.role === "assistant"));
    if (!hasChat) return;
    if (!window.confirm("Clear this conversation? All messages in this chat will be removed.")) return;
    const scanCtx = messages.find((m) => m.id === "scan-context");
    setMessages(scanCtx ? [scanCtx] : []);
    setSessionUsageList([]);
    setExportNotice(null);
    setError(null);
    setInput("");
    clearChatSession();
  }, [messages, streaming]);

  const conversationTurns = useMemo(() => buildConversationTurns(messages), [messages]);

  const handleConversationExport = useCallback(async (format) => {
    if (!conversationTurns.length) return;
    setExportingFormat(format);
    setExportNotice(null);
    setError(null);
    try {
      const result = await exportChatConversation({
        format,
        turns: conversationTurns,
        provider,
      });
      triggerDownload(result.download_url, result.filename);
      setExportNotice(`Saved · ${result.relative_path}`);
    } catch (e) {
      setError(e.message || "Export failed");
    } finally {
      setExportingFormat(null);
    }
  }, [conversationTurns, provider]);

  const handleConversationSharePointExport = useCallback(async (format) => {
    if (!conversationTurns.length) return;
    await runSharePointExport(format, exportChatConversation, {
      format,
      turns: conversationTurns,
      provider,
    });
  }, [conversationTurns, provider, runSharePointExport]);

  const sendMessage = useCallback(async (text) => {
    const trimmed = (text || "").trim();
    const sel = models.find((m) => m.id === modelId);
    if (!trimmed || streaming || !sel) return;

    setError(null);
    setExportNotice(null);
    const userMsg = { role: "user", content: trimmed, id: Date.now() };
    const nextMessages = [...messages, userMsg];
    setMessages(nextMessages);
    setInput("");
    setStreaming(true);
    setStreamBuffer("");
    setLiveTools([]);
    setStreamPhase(null);
    setStreamStatus("");

    const controller = new AbortController();
    abortRef.current = controller;
    const streamUrl = agenticChat ? "/api/finops-chat/agentic-stream" : "/api/chat/stream";

    try {
      const res = await fetch(streamUrl, {
        method: "POST",
        credentials: "same-origin",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          model_id: modelId,
          provider: sel.provider,
          model: sel.model,
          messages: getApiMessages(nextMessages),
          max_tokens: agenticChat ? 3200 : 2400,
          system: SYSTEM_PROMPT,
          stream: true,
        }),
        signal: controller.signal,
      });

      if (!res.ok) {
        const err = await res.json().catch(() => ({}));
        throw new Error(err.detail || `Request failed (${res.status})`);
      }

      const reader = res.body.getReader();
      const decoder = new TextDecoder();
      let buffer = "";
      let fullText = "";
      let toolCalls = [];
      let suggestedActions = [];
      let responseUsage = null;
      let streamPattern = null;
      let serverFollowups = [];

      while (true) {
        const { done, value } = await reader.read();
        if (done) break;
        buffer += decoder.decode(value, { stream: true });
        const lines = buffer.split("\n");
        buffer = lines.pop() || "";
        for (const line of lines) {
          if (!line.startsWith("data: ")) continue;
          const payload = line.slice(6).trim();
          if (payload === "[DONE]") continue;
          try {
            const parsed = JSON.parse(payload);
            if (parsed?.type === "error" || parsed?.error) {
              throw new Error(parsed.error || "Stream failed");
            }
            if (parsed?.type === "routing") {
              streamPattern = parsed.pattern || null;
              setStreamStatus(parsed.reason || "");
            } else if (parsed?.type === "status") {
              setStreamPhase(parsed.phase || null);
              setStreamStatus(parsed.message || "");
            } else if (parsed?.type === "tool_trace") {
              setLiveTools(parsed.tools || []);
              setStreamPhase("retrieval");
            } else if (parsed?.type === "tool_done") {
              setLiveTools((prev) => {
                const next = prev.map((t) =>
                  t.tool === parsed.tool ? { ...t, ...parsed } : t
                );
                return next.length ? next : prev;
              });
            } else if (parsed?.type === "tool_calls") {
              toolCalls = parsed.tools || [];
            } else if (parsed?.type === "actions") {
              suggestedActions = parsed.items || [];
            } else if (parsed?.type === "followups") {
              serverFollowups = parsed.items || [];
            } else if (parsed?.type === "usage") {
              responseUsage = parsed;
            } else if (parsed?.type === "content_block_delta") {
              setStreamPhase("answer");
              const delta = parsed?.delta?.text;
              if (delta) { fullText += delta; setStreamBuffer(fullText); }
            } else {
              const delta = parsed?.delta?.text;
              if (delta) { fullText += delta; setStreamBuffer(fullText); }
            }
          } catch (parseErr) {
            if (parseErr instanceof SyntaxError) continue;
            throw parseErr;
          }
        }
      }

      if (!fullText.trim()) {
        throw new Error("No response received from the selected provider.");
      }

      const cleanedText = stripStaticFollowupBoilerplate(fullText);
      const followups = serverFollowups.length
        ? serverFollowups
        : suggestFollowupQuestions(
            trimmed,
            cleanedText,
            scanDataForFollowups(scanData),
            { queryPattern: streamPattern },
          );

      const assistantId = Date.now() + 1;
      const actions = suggestedActions.length
        ? suggestedActions
        : buildDefaultSuggestedActions(trimmed, { recommendationsEnabled });

      const hydrated = hydrateAssistantMessage({
        role: "assistant",
        rawText: cleanedText,
        id: assistantId,
        provider: sel.provider,
        toolCalls: toolCalls.length ? toolCalls : undefined,
        actions,
        followups,
        usage: responseUsage || undefined,
      });

      if (responseUsage?.total_tokens) {
        setSessionUsageList((prev) => [...prev, responseUsage]);
      }

      setMessages((prev) => [...prev, hydrated]);
    } catch (e) {
      if (e.name !== "AbortError") setError(e.message || "Stream failed");
    } finally {
      setStreaming(false);
      setStreamBuffer("");
      setLiveTools([]);
      setStreamPhase(null);
      setStreamStatus("");
      abortRef.current = null;
    }
  }, [messages, streaming, getApiMessages, modelId, models, agenticChat, recommendationsEnabled, scanData]);

  const handleUseFollowUp = useCallback((question) => {
    setInput(question);
    inputRef.current?.focus();
  }, []);

  const stopStream = () => {
    abortRef.current?.abort();
    setStreaming(false);
    setStreamBuffer("");
  };

  const handleEditMessage = (msg) => {
    const idx = messages.findIndex((m) => m.id === msg.id);
    if (idx < 0) return;
    setMessages(messages.slice(0, idx));
    setInput(msg.content);
    inputRef.current?.focus();
  };

  const visibleMessages = messages.filter((m) => !m.hidden);
  const showSuggestions = visibleMessages.filter((m) => m.role === "user").length === 0 && !streaming;
  const streamingSegments = parseSegments(streamBuffer);
  const msgCount = visibleMessages.filter((m) => m.role === "user").length;

  return (
    <div className="crg-root">
      {!open && !minimized && (
        <button type="button" className="crg-fab" onClick={() => { setOpen(true); setMinimized(false); }}>
          <span className="crg-fab-icon">✦</span>
          <span className="crg-fab-label">FinOps AI</span>
          {msgCount > 0 && <span className="crg-fab-count">{msgCount}</span>}
        </button>
      )}

      {minimized && !open && (
        <button type="button" className="crg-mini-bar" onClick={() => { setOpen(true); setMinimized(false); }}>
          <span className="crg-mini-dot" />
          <span className="crg-mini-text">FinOps AI · {msgCount} message{msgCount === 1 ? "" : "s"}</span>
        </button>
      )}

      {open && <div className="crg-backdrop" onClick={() => setOpen(false)} aria-hidden="true" />}

      <div className={"crg-drawer" + (wide ? " crg-drawer-wide" : "") + (open ? " crg-drawer-open" : " crg-drawer-closed")}>
        <div className="crg-header">
          <div className="crg-header-left">
            <div className="crg-header-icon">
              <svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2">
                <path d="M12 2a4 4 0 014 4v1h3a2 2 0 012 2v10a2 2 0 01-2 2H7a2 2 0 01-2-2V9a2 2 0 012-2h3V6a4 4 0 014-4z"/>
              </svg>
            </div>
            <div>
              <div className="crg-header-title">FinOps AI Assistant</div>
              <div className="crg-header-sub">
                {scanData?.available === false
                  ? "Run a scan to enable live data"
                  : !providerReady
                    ? "Configure Azure OpenAI or Anthropic in .env"
                    : contextReady
                      ? agenticChat
                        ? `${activeModel.label} · MCP retrieval`
                        : activeModel.label
                      : "Loading scan context…"}
              </div>
            </div>
          </div>
          <div className="crg-header-actions">
            <ModelSelector
              models={models}
              modelId={modelId}
              onChange={setModelId}
              disabled={streaming}
              azureHint={azureHint}
            />
            <button
              type="button"
              className="crg-icon-btn crg-clear-btn"
              onClick={handleClearConversation}
              disabled={streaming || msgCount === 0}
              title="Clear conversation"
            >
              Clear
            </button>
            <span className="crg-status-dot" title="Online" />
            <button type="button" className="crg-icon-btn" onClick={() => setWide((w) => !w)}
              title={wide ? "Standard width" : "Wide panel"}>{wide ? "◧" : "◨"}</button>
            <button type="button" className="crg-icon-btn" onClick={() => { setOpen(false); setMinimized(true); }} title="Minimize">—</button>
            <button type="button" className="crg-icon-btn" onClick={() => setOpen(false)} title="Close">×</button>
          </div>
        </div>

        {showAzureHint && (
          <div className="crg-hint-banner" title={azureHint}>
            {azureHint}
          </div>
        )}

        {!agenticChat && agenticSetupHint && (
          <div className="crg-hint-banner crg-hint-banner-warn" title={agenticSetupHint}>
            MCP retrieval off — set {agenticSetupHint} and restart the app for full agentic chat.
          </div>
        )}

        {error && <div className="crg-error-banner">{error}</div>}

        <div className="crg-messages">
          {visibleMessages.length === 0 && !streaming && (
            <div className="crg-welcome">
              <div className="crg-welcome-icon">✦</div>
              <h3 className="crg-welcome-title">Azure FinOps Intelligence</h3>
              <p className="crg-welcome-text">
                Executive-ready insights from your latest scan — costs, idle resources,
                utilisation, and optimisation actions with inline charts and tables.
              </p>
            </div>
          )}

          {messages.filter((m) => !m.hidden).map((msg) => (
            <MessageBubble
              key={msg.id}
              msg={msg}
              allMessages={messages}
              onEditMessage={handleEditMessage}
              onExportMessage={handleExportMessage}
              onSharePointExportMessage={sharepointEnabled ? handleSharePointExportMessage : null}
              exportingFormat={exportingFormat}
              sharepointEnabled={sharepointEnabled}
              onRunAction={runAction}
              actionRunning={actionRunning}
              onUseFollowUp={handleUseFollowUp}
            />
          ))}

          {streaming && (liveTools.length > 0 || streamPhase === "retrieval" || streamStatus) && !streamBuffer && (
            <div className="crg-ai-row">
              <div className="crg-ai-avatar">AI</div>
              <div className="crg-ai-body">
                <ToolTracePanel tools={liveTools} phase={streamPhase} message={streamStatus} />
              </div>
            </div>
          )}

          {streaming && streamPhase === "answer" && streamStatus && streamBuffer && (
            <div className="crg-status-hint">{streamStatus}</div>
          )}

          {streaming && streamBuffer && (
            <MessageBubble msg={{
              role: "assistant",
              segments: streamingSegments,
              streaming: true,
              toolCalls: liveTools.filter((t) => t.status === "complete").map((t) => t.tool),
              id: "streaming",
            }} streaming />
          )}

          {streaming && !streamBuffer && !liveTools.length && streamPhase !== "retrieval" && (
            <div className="crg-ai-row">
              <div className="crg-ai-avatar">AI</div>
              <div className="crg-typing">
                <span className="crg-typing-dot" /><span className="crg-typing-dot" /><span className="crg-typing-dot" />
              </div>
            </div>
          )}
          <div ref={bottomRef} />
        </div>

        {showSuggestions && (
          <div className="crg-suggestions">
            {SUGGESTIONS.map((s) => (
              <button key={s} type="button" className="crg-suggestion-chip" onClick={() => sendMessage(s)}>{s}</button>
            ))}
          </div>
        )}

        <ConversationExportBar
          turnCount={conversationTurns.length}
          onExport={handleConversationExport}
          onSharePointExport={sharepointEnabled ? handleConversationSharePointExport : null}
          exporting={exportingFormat}
          exportNotice={exportNotice}
          sessionUsage={sessionUsage}
          sharepointEnabled={sharepointEnabled}
        />

        <div className="crg-input-area">
          <div className="crg-input-row">
            <textarea ref={inputRef} className="crg-textarea" rows={3}
              placeholder={providerReady
                ? "Ask about costs, idle resources, utilisation…"
                : "Select a configured AI provider to start chatting"}
              value={input} onChange={(e) => setInput(e.target.value)}
              onKeyDown={(e) => { if (e.key === "Enter" && !e.shiftKey) { e.preventDefault(); sendMessage(input); } }}
              disabled={streaming || !providerReady} />
            <button type="button" className={"crg-send-btn" + (streaming ? " crg-stop" : "")}
              onClick={() => (streaming ? stopStream() : sendMessage(input))}
              disabled={!streaming && !providerReady}>
              {streaming ? "■" : "↑"}
            </button>
          </div>
          <div className="crg-input-note">
            Enter to send · Shift+Enter for new line · {activeModel?.label || "No model selected"}
          </div>
        </div>
      </div>
    </div>
  );
}

export { parseSegments };
