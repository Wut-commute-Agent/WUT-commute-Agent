export type ClarifyChoice =
  | { kind: "ambiguous"; slot: string; matched: string; value: string }
  | { kind: "missing"; slot: "origin" | "destination"; value: string }
  | { kind: "time" };

export const ORIGIN_SUGGESTIONS = ["爱特楼", "南湖图书馆", "马房山图书馆", "博学主楼"];
export const DESTINATION_SUGGESTIONS = ["博学主楼", "南湖图书馆", "马房山图书馆", "学海楼"];

function trimTail(text: string): string {
  return text.replace(/[\s，,。；;？?！!]+$/g, "").trim();
}

/** 把澄清选项改写成一条新的完整用户输入（agent 的 /chat 是无状态的，必须带回完整上下文）。 */
export function applyClarifyChoice(rawText: string, choice: ClarifyChoice): string {
  const text = String(rawText || "").trim();
  if (choice.kind === "ambiguous") {
    if (choice.matched && text.includes(choice.matched)) {
      return text.replace(choice.matched, choice.value);
    }
    return `${text}${text ? "，" : ""}${choice.value}`;
  }
  if (choice.kind === "missing") {
    const base = trimTail(text);
    if (choice.slot === "origin") return `${base}，从${choice.value}出发`;
    return `${base}，到${choice.value}`;
  }
  // 时间在过去：把“今天”改为“明天”，没有“今天”就补在句首
  if (text.includes("今天")) return text.replace("今天", "明天");
  if (text.includes("今日")) return text.replace("今日", "明天");
  return `明天${text}`;
}
