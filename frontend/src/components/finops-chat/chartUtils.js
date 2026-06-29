/** Normalize chart payloads from LLM (key names vary). */

export function normalizeChart(chart) {
  const { chartType, title, data = [], config = {} } = chart;
  if (!data.length) return chart;

  const first = data[0];
  const keys = Object.keys(first);

  let valueKey = config.valueKey;
  let nameKey = config.nameKey || config.xKey;

  if (!valueKey || !(valueKey in first)) {
    const bars = config.bars || config.lines || config.radars || [];
    if (bars[0] && bars[0] in first) valueKey = bars[0];
    else {
      valueKey =
        keys.find((k) => typeof first[k] === "number") ||
        keys.find((k) => /cost|value|amount|count|score|actual|total/i.test(k)) ||
        "value";
    }
  }

  if (!nameKey || !(nameKey in first)) {
    nameKey =
      keys.find((k) => typeof first[k] === "string") ||
      keys.find((k) => /name|label|service|month|resource|group/i.test(k)) ||
      "name";
  }

  const normalizedData = data.map((row) => {
    const copy = { ...row };
    if (copy[valueKey] != null && typeof copy[valueKey] === "string") {
      const n = parseFloat(copy[valueKey].replace(/[^0-9.-]/g, ""));
      if (!Number.isNaN(n)) copy[valueKey] = n;
    }
    return copy;
  });

  return {
    ...chart,
    data: normalizedData,
    config: {
      ...config,
      xKey: config.xKey || nameKey,
      valueKey,
      nameKey,
      lines: config.lines?.length ? config.lines : [valueKey],
      bars: config.bars?.length ? config.bars : [valueKey],
      radars: config.radars?.length ? config.radars : [valueKey],
    },
  };
}
