/* 教师端统一发放弹窗（5.3.2）：课堂奖励与手动补偿走同一条路径。 */
import { useEffect, useState } from "react";
import Modal from "@/components/Modal";
import { Button, TextInput } from "@/components/ui/kit";
import { petApi } from "@/lib/apiPets";

type Props = {
  klass: string;
  students: string[];
  initialStudent?: string;
  initialStudents?: string[];
  initialKind?: string;
  onClose: () => void;
  onDone?: () => void;
};

const KINDS = [
  { value: "points", label: "星 / 积分" },
  { value: "shards", label: "碎片" },
  { value: "eggs", label: "宠物蛋" },
  { value: "pet", label: "指定宠物" },
];

export default function PetGrantDialog({
  klass, students, initialStudent = "", initialStudents = [], initialKind = "points", onClose, onDone,
}: Props) {
  const batch = initialStudents.length > 1;
  const [student, setStudent] = useState(initialStudent || initialStudents[0] || "");
  const [kind, setKind] = useState(initialKind);
  const [amount, setAmount] = useState("1");
  const [petId, setPetId] = useState("");
  const [reason, setReason] = useState("");
  const [compensation, setCompensation] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");

  useEffect(() => {
    if (initialStudent || initialStudents.length) {
      setStudent(initialStudent || initialStudents[0] || "");
    }
  }, [initialStudent, initialStudents]);

  const send = async () => {
    setError("");
    const targets = batch ? initialStudents : [student];
    if (!targets.length || targets.some((s) => !s.trim())) { setError("请先选学生。"); return; }
    if (compensation && !reason.trim()) { setError("补偿必须填写原因。"); return; }
    if (kind === "pet" && !petId.trim()) { setError("请填宠物 id。"); return; }
    setBusy(true);
    try {
      for (const who of targets) {
        await petApi.grant({
          klass, student: who.trim(), kind,
          amount: Number(amount) || 1,
          petId: kind === "pet" ? petId.trim() : undefined,
          reason: compensation ? reason.trim() : undefined,
        });
      }
      onDone?.();
      onClose();
    } catch (e) {
      setError((e as Error).message || "发放失败，请重试");
    } finally {
      setBusy(false);
    }
  };

  return (
    <Modal title="发奖励" subtitle="宠物 / 星 / 碎片 / 蛋统一入口；补偿只是预设" width={460}
      onClose={onClose}
      footer={<>
        <Button variant="ghost" disabled={busy} onClick={onClose}>取消</Button>
        <Button variant="primary" className="ml-auto" disabled={busy} onClick={() => void send()}>
          {busy ? "发放中…" : "确认发放"}
        </Button>
      </>}>
      <div className="grid grid-cols-2 gap-2">
        <label className="block">
          <span className="mb-0.5 block text-[11px] text-ink-sub">学生</span>
          {batch ? (
            <div className="flex h-8 items-center rounded-[7px] border border-line bg-card px-2 text-[12px] text-ink-sub">
              已选 {initialStudents.length} 人（统一发放）
            </div>
          ) : (
            <select value={student} onChange={(e) => setStudent(e.target.value)}
              className="h-8 w-full rounded-[7px] border border-line bg-card px-2 text-[12px]">
              <option value="">请选择</option>
              {students.map((s) => <option key={s} value={s}>{s}</option>)}
            </select>
          )}
        </label>
        <label className="block">
          <span className="mb-0.5 block text-[11px] text-ink-sub">内容</span>
          <select value={kind} onChange={(e) => setKind(e.target.value)}
            className="h-8 w-full rounded-[7px] border border-line bg-card px-2 text-[12px]">
            {KINDS.map((k) => <option key={k.value} value={k.value}>{k.label}</option>)}
          </select>
        </label>
        <label className="block">
          <span className="mb-0.5 block text-[11px] text-ink-sub">数量</span>
          <TextInput value={amount} onChange={setAmount} />
        </label>
        {kind === "pet" ? (
          <label className="block">
            <span className="mb-0.5 block text-[11px] text-ink-sub">宠物 id</span>
            <TextInput value={petId} onChange={setPetId} placeholder="animal_08" />
          </label>
        ) : null}
      </div>
      <label className="mt-2 flex items-center gap-2 text-[12px] text-ink-sub">
        <input type="checkbox" checked={compensation} onChange={(e) => setCompensation(e.target.checked)} />
        这是补偿（原因必填，写进流水）
      </label>
      {compensation ? (
        <label className="mt-2 block">
          <span className="mb-0.5 block text-[11px] text-ink-sub">原因</span>
          <TextInput value={reason} onChange={setReason} placeholder="例如：课堂表现奖励补发" />
        </label>
      ) : null}
      {error ? <div className="mt-3 rounded-[8px] border border-danger/30 bg-danger-soft px-3 py-2 text-[11.5px] text-danger">{error}</div> : null}
    </Modal>
  );
}
