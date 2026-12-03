/* 教师端内容服务客户端（5.2.0）
 *
 * 学生端瘦壳不从本机题库读题：地址与 token 由 TCP 19100 的 poll_ack 带回，
 * 再经 GET /api/assign 的 content 字段交给前端；这里只负责 HTTP 拉取。
 * 评分规则永远不经过这里 —— 公开题面里没有 answer / steps / raw_rules。
 */

export type ContentPeer = {
  host: string;
  port: number;
  token: string;
  version: string;
  enabled_types?: string[];
};

export type ContentQuestion = {
  qid: number;
  code: string;
  no: string;
  type: string;
  qtype?: string;
  subject: string;
  title: string;
  stem: string;
  desc: string;
  pnt: number;
  options: [string, string][];
  target: string;
  exam_dir: string;
  answer_dir: string;
  asset_pkg_hash: string;
  bank_version: string;
  deploy_hints?: {
    rule_dirs?: string[];
    initial_objects?: { path: string; kind: "dir" | "file" }[];
  };
};

export type ContentIndexItem = {
  qid: number;
  code: string;
  no: string;
  type: string;
  qtype?: string;
  title: string;
  pnt: number;
  bank_version: string;
  asset_pkg_hash: string;
};

export type AssetBaseline = {
  asset_dir?: string;
  files: { path: string; sha256: string; size: number }[];
  dirs: { path: string; empty: boolean }[];
};

function baseOf(peer: ContentPeer): string {
  if (!peer?.host || !peer?.port) throw new Error("教师端内容服务尚未就绪");
  return `http://${peer.host}:${peer.port}`;
}

async function get<T>(peer: ContentPeer, path: string): Promise<T> {
  const r = await fetch(baseOf(peer) + path, {
    headers: { "X-KX-Content-Token": peer.token },
  });
  if (!r.ok) throw new Error(`内容服务 ${r.status}：${path}`);
  return (await r.json()) as T;
}

export type GradeStatus = {
  attempt_id: string;
  qid: number;
  klass: string;
  student: string;
  bank_version: string;
  state: "queued" | "running" | "done" | "failed";
  got: number | null;
  total: number | null;
  error: string;
  created_at: number;
  finished_at: number | null;
};

export const contentApi = {
  index: (peer: ContentPeer) => get<ContentIndexItem[]>(peer, "/content/bank/index"),
  question: (peer: ContentPeer, qid: number) =>
    get<ContentQuestion>(peer, `/content/question/public?qid=${qid}`),
  assetBaseline: (peer: ContentPeer, hash: string) =>
    get<AssetBaseline>(peer, `/content/asset/manifest/${hash}`),
  async assetZip(peer: ContentPeer, hash: string): Promise<Blob> {
    const r = await fetch(baseOf(peer) + `/content/asset/${hash}`, {
      headers: { "X-KX-Content-Token": peer.token },
    });
    if (!r.ok) throw new Error(`素材包下载失败 ${r.status}`);
    return await r.blob();
  },
  async uploadSnapshot(peer: ContentPeer, snapshot: unknown): Promise<{ attempt_id: string }> {
    const r = await fetch(baseOf(peer) + "/content/snapshot", {
      method: "POST",
      headers: {
        "Content-Type": "application/json",
        "X-KX-Content-Token": peer.token,
      },
      body: JSON.stringify(snapshot),
    });
    if (!r.ok) throw new Error(`答案快照上传失败 ${r.status}`);
    return (await r.json()) as { attempt_id: string };
  },
  gradeStatus: (peer: ContentPeer, attemptId: string) =>
    get<GradeStatus>(peer, `/content/grade/status?attempt_id=${encodeURIComponent(attemptId)}`),
  gradeReport: (peer: ContentPeer, attemptId: string) =>
    get<import("@/lib/api").GradeReport>(
      peer, `/content/grade/report?attempt_id=${encodeURIComponent(attemptId)}`),
};
