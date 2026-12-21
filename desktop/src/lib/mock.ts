import type { BankTree, Health, QuestionDetail } from "@/lib/api";

/* 内核没起来时的演示数据（= 设计稿那套）。
   文案与结构照 3.x 基线来，保证即使看演示也不会养成"错误的界面预期"。 */

export const MOCK_HEALTH: Health = {
  app: "信考讲练内核",
  api_version: "5.2.0",
  kernel_version: "3.0.2",
  mode: "student",
  pid: 0,
  started_at: new Date().toISOString(),
  bank: {
    loaded: true,
    status: "ok",
    name: "2026保定信息技术全抽题库",
    path: "",
    total: 355,
    stats: { word: 20, excel: 17, ppt: 11, win: 13, net: 12, single: 187, judge: 95 },
    load_ms: 170,
  },
  drive: { mounted: true, letter: "Z:", path: "Z:\\" },
};

const w = (id: number, code: string, title: string, pnt = 10) => ({
  id, code, type: "word", kind: "Word", title, pnt, is_choice: false,
});

export const MOCK_TREE: BankTree = {
  bank_name: "2026保定信息技术全抽题库",
  total: 355,
  groups: [
    // ★ 顺序 = 题号首位（1 单选 / 2 判断 / 3 Word / 4 PPT / 5 Excel /
    //   6 Windows / 8 因特网），与内核 /api/bank/tree 的排序规则一致；
    //   演示数据也用真实题号段，免得离线评审时顺序、题号跟真实环境对不上。
    {
      key: "single", name: "单选题", count: 187,
      questions: [
        { id: 10302, code: "010302", type: "single", kind: "单选题", title: "下列关于计算机病毒的说法，正确的是", pnt: 2, is_choice: true },
        { id: 10303, code: "010303", type: "single", kind: "单选题", title: "在 Windows 中，用于切换窗口的快捷键是", pnt: 2, is_choice: true },
      ],
    },
    {
      key: "judge", name: "判断题", count: 95,
      questions: [
        { id: 202001, code: "0202001", type: "judge", kind: "判断题", title: "计算机网络只能传输文字信息", pnt: 2, is_choice: true },
        { id: 202002, code: "0202002", type: "judge", kind: "判断题", title: "回收站中的文件不能被还原", pnt: 2, is_choice: true },
      ],
    },
    {
      key: "word", name: "Word", count: 20,
      questions: [
        w(301001, "0301001", "在“WORD01”文件夹中打开“1.docx”，完成下列操作:"),
        w(301002, "0301002", "在“WORD02”文件夹中打开“2.docx”，完成下列操作:"),
        w(301003, "0301003", "在“WORD03”文件夹中打开“3.docx”，完成下列操作:"),
        w(301004, "0301004", "在“WORD04”文件夹中打开“4.docx”，完成下列操作:"),
      ],
    },
    {
      key: "ppt", name: "PPT", count: 11,
      questions: [
        { id: 407001, code: "0407001", type: "ppt", kind: "PPT", title: "在“PPT01”文件夹中打开“1.pptx”，完成下列操作:", pnt: 10, is_choice: false },
      ],
    },
    {
      key: "excel", name: "Excel", count: 17,
      questions: [
        { id: 502004, code: "0502004", type: "excel", kind: "Excel", title: "在“EXCEL01”文件夹中打开“1.xlsx”，完成下列操作:", pnt: 10, is_choice: false },
        { id: 502007, code: "0502007", type: "excel", kind: "Excel", title: "在“EXCEL02”文件夹中打开“2.xlsx”，完成下列操作:", pnt: 10, is_choice: false },
      ],
    },
    {
      key: "win", name: "Windows", count: 13,
      questions: [
        { id: 607001, code: "0607001", type: "win", kind: "Windows", title: "在 Windows 中完成下列操作:", pnt: 10, is_choice: false },
      ],
    },
    {
      key: "net", name: "因特网", count: 12,
      questions: [
        { id: 801001, code: "0801001", type: "net", kind: "因特网", title: "在浏览器中完成下列操作:", pnt: 10, is_choice: false },
      ],
    },
  ],
};

export const MOCK_QUESTION: QuestionDetail = {
  id: 301001,
  code: "0301001",
  type: "word",
  kind: "Word",
  title: "在“WORD01”文件夹中打开“1.docx”，完成下列操作:",
  stem:
    "在“WORD01”文件夹中打开“1.docx”，完成下列操作:\r\n" +
    "1、将标题“成功者”转换成竖排文本框。\r\n" +
    "2、将正文第一段文字字体设置为加粗、倾斜。\r\n" +
    "3、将正文第3、4段文字对齐方式设置为右对齐、字符间距为加宽1.5磅。",
  pnt: 10,
  is_choice: false,
  qtype: "",
  options: [],
  steps: [
    { desc: "标题转换为竖排文本框", pnt: 4 },
    { desc: "正文第一段加粗、倾斜", pnt: 3 },
    { desc: "第 3、4 段右对齐", pnt: 2 },
    { desc: "字符间距加宽 1.5 磅", pnt: 1 },
  ],
  hints: [],
  asset_dir: "Exam/0301001",
  target: "1.docx",
};

/** 演示用单选题（内核没起来时也能看到"选项可作答"的完整形态） */
export const MOCK_SINGLE: QuestionDetail = {
  id: 10302,
  code: "010302",
  type: "single",
  kind: "单选题",
  title: "下列关于计算机病毒的说法，正确的是",
  stem: "下列关于计算机病毒的说法，正确的是（ ）",
  pnt: 2,
  is_choice: true,
  qtype: "single",
  options: [
    ["A", "计算机病毒是一种生物病毒"],
    ["B", "计算机病毒具有自我复制和传播的能力"],
    ["C", "计算机病毒只感染文本文件"],
    ["D", "安装杀毒软件后病毒会自动消失"],
  ],
  steps: [{ desc: "选对得 2 分", pnt: 2 }],
  hints: [],
  asset_dir: "",
  target: null,
};

/** 演示用判断题（判断题题库里没有 options，内核会补成"正确/错误"） */
export const MOCK_JUDGE: QuestionDetail = {
  id: 202001,
  code: "0202001",
  type: "judge",
  kind: "判断题",
  title: "计算机网络只能传输文字信息",
  stem: "计算机网络只能传输文字信息（ ）",
  pnt: 2,
  is_choice: true,
  qtype: "judge",
  options: [
    ["YES", "正确"],
    ["NO", "错误"],
  ],
  steps: [{ desc: "选对得 2 分", pnt: 2 }],
  hints: [],
  asset_dir: "",
  target: null,
};

/** 任意题号的演示详情：按题型取对应模板，避免点其他题目时空白 */
export function mockQuestion(id: number): QuestionDetail {
  const all = MOCK_TREE.groups.flatMap((g) => g.questions);
  const q = all.find((x) => x.id === id) ?? MOCK_QUESTION;
  const base =
    q.type === "single" ? MOCK_SINGLE : q.type === "judge" ? MOCK_JUDGE : MOCK_QUESTION;
  return {
    ...base,
    id: q.id,
    code: q.code,
    type: q.type,
    kind: q.kind,
    title: q.title,
    pnt: q.pnt,
    is_choice: q.is_choice,
  };
}


/** 评分报告演示数据（?report=mock 时展示，用于评审报告版式；真实数据走 /api/exam/grade） */
export const MOCK_REPORT: import("@/lib/api").GradeReport = {
  qid: 301001,
  subject: "word",
  total: 10,
  got: 4,
  percent: 40,
  error: "",
  unimplemented: [],
  steps: [
    {
      desc: "插入竖排文本框",
      score: 2,
      got: 0,
      sub: 1,
      subText: "将标题“成功者”转换成竖排文本框。",
      checks: [
        {
          ok: false,
          op: "textbox.vertical",
          label: "标题为竖排文本框",
          expect: "竖排文本框",
          actual: "普通段落",
          pnt: 2,
          sub: 1,
          group: 0,
          subText: "将标题“成功者”转换成竖排文本框。",
        },
      ],
    },
    {
      desc: "第一段加粗",
      score: 4,
      got: 4,
      sub: 2,
      subText: "将正文第一段文字字体设置为加粗、倾斜。",
      checks: [
        {
          ok: true,
          op: "font.bold",
          label: "第一段加粗",
          expect: "加粗",
          actual: "加粗",
          pnt: 2,
          sub: 2,
          group: 1,
          subText: "将正文第一段文字字体设置为加粗、倾斜。",
        },
        {
          ok: true,
          op: "font.italic",
          label: "第一段倾斜",
          expect: "倾斜",
          actual: "倾斜",
          pnt: 2,
          sub: 2,
          group: 2,
          subText: "将正文第一段文字字体设置为加粗、倾斜。",
        },
      ],
    },
    {
      desc: "对齐方式-右对齐",
      score: 2,
      got: 0,
      sub: 3,
      subText: "将正文第 3、4 段文字对齐方式设置为右对齐、字符间距为加宽 1.5 磅。",
      checks: [
        {
          ok: false,
          op: "para.align",
          label: "第 3 段右对齐",
          expect: "右对齐",
          actual: "左对齐",
          pnt: 2,
          sub: 3,
          group: 3,
          subText: "将正文第 3、4 段文字对齐方式设置为右对齐、字符间距为加宽 1.5 磅。",
        },
      ],
    },
  ],
  at: Date.now() / 1000,
};
