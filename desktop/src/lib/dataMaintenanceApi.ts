/* 教师端数据源维护 API（5.3.5）。 */
import { post, request } from "./api";

export type Inventory = {
  path: string; size: number; totalRows: number;
  tables: { table: string; rows: number }[];
};
export type Finding = {
  type: string; table: string; label: string;
  severity: "info" | "warn" | "danger"; actionable: boolean; count: number;
};
export type ScanResult = { findings: Finding[]; checkedAt: number };
export type RowItem = Record<string, unknown> & {
  id?: number;
  /** ★ 5.5.0：空串 = 可清理；非空 = 受保护原因（近 7 天 / 进行中的课堂 / 系统设置…）。
   *  以前前端拿不到这个信息，勾了受保护的行点清理会被后端静默拒绝，列表不变，
   *  老师看到的就是「删了还在」。 */
  _protected?: string;
};
export type QuarantineItem = {
  id: number; batchId: string; table: string; refId: string;
  klass: string; student: string; reason: string; operator: string;
  deletedAt: number; restoredAt: number; purgedAt: number;
};
export type LogItem = {
  id: number; action: string; detail: Record<string, unknown>;
  operator: string; createdAt: number;
};

export const dataMaintenanceApi = {
  inventory: () => request<Inventory>("/api/teacher/data/inventory"),
  scan: () => post<ScanResult>("/api/teacher/data/scan", {}),
  rows: (kind: string, limit = 50, offset = 0) =>
    request<{ items: RowItem[]; columns: string[]; table: string }>(
      `/api/teacher/data/rows?kind=${encodeURIComponent(kind)}&limit=${limit}&offset=${offset}`),
  backup: () => post<{ ok: boolean; path: string; size: number; createdAt: number }>(
    "/api/teacher/data/backup", {}),
  quarantine: (items: { type: string; refId: number }[], reason: string) =>
    post<{ ok: boolean; batch: string; moved: unknown[]; refused: unknown[];
           backup: { path: string } }>("/api/teacher/data/quarantine", { items, reason }),
  quarantineList: (status = "active") =>
    request<{ items: QuarantineItem[] }>(
      `/api/teacher/data/quarantine?status=${encodeURIComponent(status)}&limit=100`),
  restore: (ids: number[]) =>
    post<{ ok: boolean; restored: number[]; failed: unknown[] }>(
      "/api/teacher/data/restore", { ids }),
  purge: (ids: number[], confirm: string) =>
    post<{ ok: boolean; purged: number[] }>("/api/teacher/data/purge", { ids, confirm }),
  log: () => request<{ items: LogItem[] }>("/api/teacher/data/log?limit=100"),
};
