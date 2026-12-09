/** 上课弹窗的班级 / 机号口径（P1-1 前端收口）。
 *
 * 后端 `src/validate.py::check_class()` 与 `TeacherDB.parse_seats()` 仍是真源；
 * 这里只把前端输入预览的同一份规则集中一处，避免多个页面各写一份。
 */
export const CLASS_MAX = 6;
export const SEAT_MIN = 1;
export const SEAT_MAX = 99;

function toHalfWidthDigits(raw: string): string {
  return String(raw || "").replace(/[\uFF10-\uFF19]/g, (ch) =>
    String.fromCharCode(ch.charCodeAt(0) - 0xFF10 + 0x30),
  );
}

export function normalizeClassText(raw: string): string {
  return toHalfWidthDigits(raw).replace(/[\u3000\u00a0\s]/g, "");
}

export function normalizeSeatText(raw: string): string {
  return toHalfWidthDigits(raw);
}

export type SeatParse = {
  seats: number[];
  count: number;
  max: number;
  invalid: string[];
  clamped: string[];
  empty: boolean;
};

export function parseSeatText(raw: string): SeatParse {
  const text = normalizeSeatText(raw).trim();
  const set = new Set<number>();
  const invalid: string[] = [];
  const clamped: string[] = [];
  for (const part of text.split(/[,，;；\s]+/).filter(Boolean)) {
    const m = /^(\d{1,3})(?:[-~–至](\d{1,3}))?$/.exec(part);
    if (!m) {
      invalid.push(part);
      continue;
    }
    let a = parseInt(m[1], 10);
    let b = parseInt(m[2] || m[1], 10);
    if (b < a) [a, b] = [b, a];
    if (a < SEAT_MIN || a > SEAT_MAX || b < SEAT_MIN || b > SEAT_MAX) {
      clamped.push(part);
    }
    for (let n = Math.max(SEAT_MIN, a); n <= Math.min(SEAT_MAX, b); n += 1) {
      set.add(n);
    }
  }
  const seats = [...set].sort((a, b) => a - b);
  return {
    seats,
    count: seats.length,
    max: seats.length ? seats[seats.length - 1] : 0,
    invalid,
    clamped,
    empty: !text,
  };
}

export function classError(raw: string): string {
  const k = normalizeClassText(raw);
  if (!k) return "上课前必须填班级";
  if (!/^[0-9]+$/.test(k)) return "班级只能填数字，例如 3";
  if (k.length > CLASS_MAX) return `班级号最多 ${CLASS_MAX} 位数字`;
  return "";
}
