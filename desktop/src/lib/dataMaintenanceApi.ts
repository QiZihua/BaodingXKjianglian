/* 教师端清理与备份 API（5.3.5）。 */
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

/* ---------------------------------------------- 6.1：能动手清的四类对象 */
export type Overview = {
  db: { path: string; size: number; tables: number; rows: number };
  classroom: {
    archives: number; archivesEmpty: number;
    lessons: number; lessonsZero: number; lessonsRunning: number;
  };
  orphans: {
    people: number; peopleStars: number; peopleRows: number;
    classes: number; emptyClasses: number;
  };
  backups: { count: number; size: number; dir: string; keepDefault: number };
  trash: number;
};
export type ArchiveItem = {
  id: number; ts: number; label: string;
  reports: number; seen: number; calls: number; size: number; empty: boolean;
};
export type LessonItem = {
  id: number; klass: string; label: string;
  startedAt: number; endedAt: number; seconds: number;
  reports: number; sourceArchiveId: number; running: boolean;
};
export type ClassroomData = {
  archives: ArchiveItem[]; lessons: LessonItem[];
  counts: {
    archives: number; archivesEmpty: number;
    lessons: number; lessonsZero: number; lessonsRunning: number;
  };
};
export type OrphanPerson = {
  klass: string; student: string; ledger: number; wallet: number;
  stars: number; attempts: number; reports: number;
};
export type OrphanClass = {
  klass: string; roster: number; lessons: number;
  tasks: number; progress: number; orphan: boolean;
};
export type OrphansData = {
  people: OrphanPerson[]; classes: OrphanClass[];
  counts: {
    people: number; peopleStars: number; peopleRows: number;
    classes: number; emptyClasses: number;
  };
};
export type BackupItem = { name: string; size: number; ts: number };
export type BackupsData = {
  dir: string; count: number; size: number;
  items: BackupItem[]; keepDefault: number;
  /* ★ 7.2.2 数据防呆 */
  autoKeepDaily?: number; autoKeepWeekly?: number;
  mirrorDir?: string; mirrorCount?: number; mirrorSize?: number;
};
/** ★ 7.2.2 数据防呆：启动自检结果（当前库 vs 最近备份） */
export type HealthBackup = {
  name: string; ts: number; size: number; rows: number;
  roster: number; lessonReports: number; ok: boolean; reason: string;
};
export type DataHealth = {
  warn: boolean;
  current: { roster: number; lessonReports: number; reports: number; rows: number; size: number };
  backup: HealthBackup | null;
  candidates: HealthBackup[];
  dir: string;
};
export type RestoreBackupResult = {
  ok: boolean; restored: string; safety: string; rows: number;
  roster: number; lessonReports: number; reports: number;
};

/** 四类清理对象。kind 必须与后端 CLEAN_KINDS 一致。 */
export type CleanItem =
  | { kind: "archive"; id: number }
  | { kind: "lesson"; id: number }
  | { kind: "orphan_person"; klass: string; student: string }
  | { kind: "orphan_class"; klass: string };
export type CleanResult = {
  ok: boolean; batch: string;
  moved: Record<string, number>; total: number;
  refused: { kind: string; id?: number; klass?: string; student?: string; reason: string }[];
  backup: { path: string; size: number };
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

  // ------------------------------------------------------------ 6.1 新增
  overview: () => request<Overview>("/api/teacher/data/overview"),
  classroom: () => request<ClassroomData>("/api/teacher/data/classroom"),
  orphans: () => request<OrphansData>("/api/teacher/data/orphans"),
  backups: () => request<BackupsData>("/api/teacher/data/backups"),
  pruneBackups: (keep: number, weekly = 0) =>
    post<{ ok: boolean; deleted: number; freed: number; kept: number; keep: number;
           refused?: boolean; reason?: string }>(
      "/api/teacher/data/backups/prune", { keep, weekly }),
  /** ★ 7.2.2 数据防呆：启动自检（只读）—— 当前库是否明显比备份空 */
  health: () => request<DataHealth>("/api/teacher/data/health"),
  /** ★ 7.2.2 从整库备份恢复；confirm 必须传 "RESTORE" */
  restoreBackup: (name: string, confirm: string) =>
    post<RestoreBackupResult>("/api/teacher/data/backups/restore", { name, confirm }),
  clean: (items: CleanItem[], reason: string) =>
    post<CleanResult>("/api/teacher/data/clean", { items, reason }),
};
