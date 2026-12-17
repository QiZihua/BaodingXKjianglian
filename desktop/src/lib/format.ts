/** 班级名统一显示。
 *
 * 老师上课时可能填「初二3班」「初二(3)」或只填「3」，界面里若一律补
 * 「 班」就会出现「初二3班 班」。已经以「班 / 年级」结尾的原样返回。
 * 空值给「全部班级」，用在顶栏 / 下发胶囊 / 错题页等所有露出班级名的地方。
 */
export function klassLabel(k?: string | null): string {
  const s = (k || "").trim();
  if (!s) return "全部班级";
  return /[班年级]$/.test(s) ? s : `${s} 班`;
}
/** 时间戳（秒）→ "今天 14:32" / "12-17 14:32"（学生端「最近记录」用） */
export function fmtTs(ts: number): string {
  const d = new Date(ts * 1000);
  const now = new Date();
  const hh = String(d.getHours()).padStart(2, "0");
  const mm = String(d.getMinutes()).padStart(2, "0");
  return d.toDateString() === now.toDateString()
    ? `今天 ${hh}:${mm}`
    : `${d.getMonth() + 1}-${d.getDate()} ${hh}:${mm}`;
}