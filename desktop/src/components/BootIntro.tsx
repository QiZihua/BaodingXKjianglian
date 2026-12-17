/**
 * 启动过场动画（约 5.6 秒）
 *
 * 3.x 的开机图是静态 splash.png（白底 + 顶部浅蓝邮箱 + 圆环对勾 Logo + 信考操作练习）。
 * 4.0 换成一段过场：圆环描出 → 对勾画出 → 产品名浮起 → **邮箱占主角**
 * （字距由 0.42em 收到 0.06em + 下划线扫过）。
 *
 * 为什么邮箱是主角：软件是免费公益项目，老师/教研员遇到题目或判分问题
 * 只能靠邮件反馈 —— 那是唯一官方入口，得让人在开机这一下就记住。
 *
 * 时序由 boot.css 里的 animation-delay 控制，组件只负责结构与"退场"。
 * 样式集中在 styles/boot.css：改动画改那里，预览文件 docs/启动动画-预览.html 同源。
 *
 * ★ 起播闸门（2026-11-05）：boot.css 里所有动画默认 animation-play-state: paused。
 *   本组件等两次 requestAnimationFrame（确保首帧已经真正画到屏幕上）才给根节点加
 *   .xk-boot--run 开始播放；窗口被隐藏/最小化时退回 paused。
 *   原因：CSS 动画从元素创建就开始计时，而 Tauri 窗口预热期这段时间用户是**看不到**的，
 *   以前开头白白流逝，实机启动越快、看到的越少 —— 这就是"来不及看完启动动画"的根因。
 */
import { useEffect, useState } from "react";
import "@/styles/boot.css";

export default function BootIntro({
  /** true = 开始淡出（父组件在动画播完后置位） */
  exiting = false,
  /** 真实同步进度 0-100；null / undefined = 没有真实进度（教师端或单机），走时间基线 */
  percent = null,
  /** 等待中的说明文字，空则不显示 */
  stage = "",
  /** 第二行细节（教师端地址、端口是否可达、已等多久） */
  detail = "",
}: {
  exiting?: boolean;
  percent?: number | null;
  stage?: string;
  detail?: string;
}) {
  /* 是否已经可以起播。必须是 false → true 的过渡：首次渲染时动画处于 paused，
     下一帧恢复 running 才会从头开始走，而不是接着"元素创建时刻"的进度继续。 */
  const [run, setRun] = useState(false);

  /* 5.10：进度条接真实进度。
     时间基线（5.65s 走到 92%）和真实进度取大 —— 同步比动画快时，进度条照样
     按规定节奏走完，不会"一闪就满"；同步慢时停在真实进度上等人，等多久都等。 */
  const [clock, setClock] = useState(0);
  useEffect(() => {
    const t0 = performance.now();
    const id = window.setInterval(() => {
      const ms = performance.now() - t0;
      setClock(ms);
      if (ms > 6500) window.clearInterval(id);
    }, 100);
    return () => window.clearInterval(id);
  }, []);
  const timePct = (() => {
    const t = Math.min(1, clock / 5650);
    return 92 * (1 - Math.pow(1 - t, 2));
  })();
  const shown = Math.max(timePct, Math.min(100, percent ?? 0));

  useEffect(() => {
    let raf1 = 0;
    let raf2 = 0;

    const start = () => {
      /* 双 rAF：第一帧把静态首帧交给合成器，第二帧确认已上屏再起播。
         后台窗口里 rAF 会被浏览器挂起，天然不会空转。 */
      raf1 = requestAnimationFrame(() => {
        raf2 = requestAnimationFrame(() => setRun(true));
      });
    };

    const sync = () => {
      if (document.visibilityState === "hidden") {
        /* 被最小化/切走：暂停，回来后从暂停处继续（play-state 会冻结 delay 阶段，
           所以不会出现"回来时动画已经跑完"的情况）。 */
        cancelAnimationFrame(raf1);
        cancelAnimationFrame(raf2);
        setRun(false);
        return;
      }
      start();
    };

    sync();
    document.addEventListener("visibilitychange", sync);
    return () => {
      cancelAnimationFrame(raf1);
      cancelAnimationFrame(raf2);
      document.removeEventListener("visibilitychange", sync);
    };
  }, []);

  return (
    <div
      className={`xk-boot${run ? " xk-boot--run" : ""}${exiting ? " xk-boot--exiting" : ""}`}
    >
      {/* 两团柔光：左上蓝、右下绿，缓慢呼吸，避免启动时"死黑一片" */}
      <div className="xk-boot__glow xk-boot__glow--a" />
      <div className="xk-boot__glow xk-boot__glow--b" />

      <div className="xk-boot__inner">
        <svg className="xk-boot__mark" viewBox="0 0 100 100" aria-hidden="true">
          {/* 圆环：周长 2πr = 2×3.1416×46 ≈ 289，dasharray 与 css 对齐 */}
          <circle className="xk-boot__ring" cx="50" cy="50" r="46" />
          <path className="xk-boot__tick" d="M30 51.5 L44 65 L71 37" />
        </svg>

        <div className="xk-boot__title">信考讲练</div>
        <div className="xk-boot__sub">信息技术操作题 · 练习与自动评分</div>

        <div className="xk-boot__mail">
          <span className="xk-boot__mail-label">问题反馈 · 教学建议</span>
          <span className="xk-boot__mail-addr">liyang_lssz@outlook.com</span>
        </div>
      </div>

      {stage ? <div className="xk-boot__stage">{stage}</div> : null}
      {detail ? <div className="xk-boot__detail">{detail}</div> : null}

      <div className="xk-boot__progress">
        <i style={{ transform: `scaleX(${(shown / 100).toFixed(4)})` }} />
      </div>
    </div>
  );
}
