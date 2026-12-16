import { useEffect, useState } from "react";
import Modal from "@/components/Modal";
import { Button } from "@/components/ui/kit";
import { cn } from "@/lib/cn";
import type { RosterCheck } from "@/lib/apiTeacher";

/* 登记 / 修改「班级 + 姓名」（3.x src/ui_qt/mainwin.py ask_identity 的 4.0 版）。

   3.x 的原文与规则，一个字没改：
   · 标题「登记班级和姓名」/「修改班级和姓名」；
   · 副标题「教师端靠这两项区分是谁做的题，两项都必填。」；
   · 两项都必填：空着点确定 → 提示「请填完整 / 班级和姓名都要填。」；
   · 班级纯数字、姓名纯汉字（校验在内核 src/validate.py，前端不重复实现规则，
     只把内核返回的人话提示原样显示）；
   · 换人了就把上一位的成绩记录清掉（内核做，前端刷新记录列表）。

   差别只有一处：3.x 弹的是模态 QDialog，4.0 是模态浮层 —— 行为一致。 */

export type IdentityError = { title: string; message: string };

export default function IdentityDialog({
  mode,
  klass,
  student,
  busy,
  error,
  onSubmit,
  onCancel,
  onCheck,
}: {
  /** register = 启动时登记；edit = 双击班级姓名后修改 */
  mode: "register" | "edit";
  klass: string;
  student: string;
  busy?: boolean;
  error?: IdentityError | null;
  onSubmit: (klass: string, student: string) => void;
  onCancel?: () => void;
  /** 边填边验：问内核"这个人在名单里吗"（不传就退回只验格式） */
  onCheck?: (klass: string, student: string) => Promise<RosterCheck>;
}) {
  const [k, setK] = useState(klass);
  const [n, setN] = useState(student);
  const [local, setLocal] = useState<IdentityError | null>(null);
  /* ★ 5.0.5 名单校验：姓名输入停 350ms 才问一次教师机。
     状态：idle（还没填全）/ checking / ok / unknown / no_roster / unreachable / invalid */
  const [chk, setChk] = useState<RosterCheck | null>(null);
  const [checking, setChecking] = useState(false);

  // 上次的值变了（重新打开弹窗）就同步进输入框
  useEffect(() => {
    setK(klass);
    setN(student);
    setLocal(null);
  }, [klass, student]);

  useEffect(() => {
    if (!onCheck) return;
    const kk = k.trim();
    const nn = n.trim();
    if (!kk || !nn) {
      setChk(null);
      setChecking(false);
      return;
    }
    let alive = true;
    setChecking(true);
    const timer = setTimeout(async () => {
      try {
        const r = await onCheck(kk, nn);
        if (alive) setChk(r);
      } catch {
        if (alive) setChk(null);
      } finally {
        if (alive) setChecking(false);
      }
    }, 350);
    return () => {
      alive = false;
      clearTimeout(timer);
    };
  }, [k, n, onCheck]);

  const blocked = !!chk && chk.allowed === false;

  const submit = () => {
    if (!k.trim() || !n.trim()) {
      setLocal({ title: "请填完整", message: "班级和姓名都要填。" });
      return;
    }
    setLocal(null);
    onSubmit(k.trim(), n.trim());
  };

  const isRegister = mode === "register";
  const shown = error ?? local;

  const inputClass =
    "h-9 flex-1 rounded-[8px] border border-line bg-card px-3 text-sm text-ink outline-none placeholder:text-ink-faint focus:border-brand/50";

  return (
    <Modal
      title={isRegister ? "登记班级和姓名" : "修改班级和姓名"}
      subtitle="教师端靠这两项区分是谁做的题，两项都必填。"
      size="S"
      dismissible={!isRegister}
      escClosable={!isRegister}
      onClose={onCancel}
      footer={
        <>
          {!isRegister && (
            <Button variant="ghost" disabled={busy} onClick={onCancel}>
              取消
            </Button>
          )}
          <Button
            variant="primary"
            className={isRegister ? "ml-auto" : undefined}
            disabled={busy || checking || blocked}
            title={blocked ? chk?.message : undefined}
            onClick={submit}
          >
            {busy ? "正在保存…" : isRegister ? "登记并开始" : "保存身份"}
          </Button>
        </>
      }
    >
      <div className="space-y-3">
        <label className="flex items-center gap-3">
          <span className="w-[52px] shrink-0 text-[13px] text-ink-sub">班级：</span>
          <input
            value={k}
            onChange={(e) => {
              setK(e.target.value);
              setLocal(null);
            }}
            onKeyDown={(e) => {
              if (e.key === "Enter") submit();
            }}
            placeholder="纯数字，例如 3 或 2310"
            className={inputClass}
          />
        </label>
        <label className="flex items-center gap-3">
          <span className="w-[52px] shrink-0 text-[13px] text-ink-sub">姓名：</span>
          <input
            value={n}
            onChange={(e) => {
              setN(e.target.value);
              setLocal(null);
            }}
            onKeyDown={(e) => {
              if (e.key === "Enter") submit();
            }}
            placeholder="纯汉字，例如 张三"
            className={cn(
              inputClass,
              /* 名单没通过时把姓名框标红：只给文字提示不够，学生一眼要看到"是这个框" */
              blocked && "border-danger/60 bg-danger-soft/40 focus:border-danger",
              chk?.status === "ok" && "border-ok/50",
            )}
          />
        </label>

        {/* 名单核对结果：绿勾通过 / 红字说清错在哪 / 琥珀色说明"这次没验成" */}
        {!shown && chk ? (
          <div
            className={cn(
              "rounded-[8px] px-3 py-2 text-[12px] leading-5",
              chk.status === "ok"
                ? "bg-ok-soft text-ok"
                : chk.allowed
                  ? "bg-warn-soft text-warn"
                  : "bg-danger-soft text-danger",
            )}
          >
            {chk.status === "ok"
              ? chk.seatSource === "roster" && chk.seatNo
                ? `✓ 在名单里，座位 ${String(chk.seatNo).padStart(2, "0")} 号机，核对无误就点下面。`
                : "✓ 在名单里，核对无误就点下面。"
              : chk.message}
          </div>
        ) : null}
        {!shown && !chk && checking ? (
          <div className="text-[12px] text-ink-faint">正在核对名单…</div>
        ) : null}

        {shown && (
          <div className="rounded-[8px] border border-danger/25 bg-danger-soft px-3 py-2 text-[13px] leading-6 text-ink">
            <b>{shown.title}</b>：{shown.message}
          </div>
        )}
      </div>
    </Modal>
  );
}
