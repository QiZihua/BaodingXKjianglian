# -*- coding: utf-8 -*-
"""FastAPI 应用装配：鉴权、错误信封、CORS、生命周期。

安全基线（docs/4.0/01-架构决策.md ADR-002）：
    · 只绑 127.0.0.1，不对外；
    · 除 /health 外都要 X-KX-Token；
    · token 由 Tauri 生成、经环境变量传入，比较用常数时间；
    · CORS 只放行本机开发端口与 Tauri 的 origin，绝不用 *。
"""
import hmac
import logging
import os
import traceback
from contextlib import asynccontextmanager

from fastapi import FastAPI, HTTPException, Request, WebSocket
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse

from . import state as kstate
from .schemas import ApiError, ApiFail

log = logging.getLogger("xk.core")

# 不需要 token 的路径：健康检查要给启动探活用；docs 只在开发态开放
PUBLIC_PATHS = {"/health", "/docs", "/openapi.json", "/redoc"}
ALLOWED_ORIGINS = [
    "http://127.0.0.1:5173",
    "http://localhost:5173",
    "http://tauri.localhost",
    "tauri://localhost",
]


@asynccontextmanager
async def _lifespan(app: FastAPI):
    """启动即加载题库；失败也照常对外服务（/health 会说明原因）。"""
    kstate.STATE.mode = os.environ.get("XK_MODE", "student")
    log.info("内核启动：mode=%s api=%s", kstate.STATE.mode, kstate.API_VERSION)
    # ★ 记下事件循环：教师端 TCP 服务线程、学生端轮询线程要往这里投事件
    import asyncio
    from . import events as kevents
    kevents.set_loop(asyncio.get_running_loop())
    kstate.load_bank()
    log.info("题库：%s（%d 题，%dms）",
             kstate.STATE.bank_status, kstate.STATE.bank_total,
             kstate.STATE.bank_load_ms)

    # 练习盘（虚拟盘 Z:）—— 与 3.x 同一套 src.vdrive：
    #   · subst 把一个**可写副本目录**映射成盘符（Z: 被占则退 Y/X/W…）；
    #   · **空盘 + 按题抽取**：启动时盘是空的，学生打开哪道题，
    #     deploy 才把那道题的素材发到它自己的目录下（Z:\0301001\WORD01\1.docx）；
    #   · 挂上之后 deploy/q_base 自动走盘符路径，发卷、判分、清空与 3.x 完全一致。
    # 挂不上也不影响做题（退回本机工作目录），只是学生看不到 Z: 盘。
    # ★ 三种模式分别对待（4.0 讲题模式对齐 3.x）：
    #   student —— 全套：练习盘 + 教师机发现 + 教室呼叫轮询
    #   teach   —— **只要练习盘**（讲题要打开素材）；不要 reporter：
    #              3.x 明确「讲题不上报成绩，绝不混进班级统计」
    #   teacher —— 教师机：起 TCP 服务端收学生上报；**也挂练习盘**
    #              （4.0 把讲题合并进教师端了 —— 老师在同一台机器上
    #                既看全班成绩、又打开素材讲题，Z: 盘必须有）。
    #              但**不要** reporter / 教室呼叫轮询：
    #              教师机自己不是学生，不能把自己的操作当成学生上报。
    mode = kstate.STATE.mode
    # ★ 2026-11-13 离线版：由 core/main.py 的 --offline 设 XK_OFFLINE，
    #   这里统一落到 KernelState，后面所有路由/服务都只读 STATE.offline。
    kstate.STATE.offline = os.environ.get("XK_OFFLINE") == "1"
    offline = kstate.STATE.offline
    is_teacher = mode == "teacher"
    is_teach = mode == "teach"
    if not is_teach:
        try:
            from src import vdrive
            drive, _root = vdrive.ensure()
            if drive:
                log.info("练习盘已挂载：%s（空盘，打开哪题发哪题）", drive)
            else:
                log.warning("练习盘挂载失败（%s），退回本机工作目录，"
                            "做题与判分不受影响", vdrive.last_reason() or "未知原因")
        except Exception:
            log.warning("练习盘挂载异常，退回本机工作目录，做题与判分不受影响")

    # 教师机发现 + 教室呼叫轮询：全程后台线程。
    # 找不到教师机就一直停在"单机模式"，做题、判分、成绩记录完全不受影响
    # （3.x reporter 的设计红线，4.0 原样继承）。
    # ★ 教师端不用这套（它自己就是那个"教师机"）。
    # ★ 讲题模式也不用（3.x：讲题不上报、不进班级统计）。
    # ★ 离线版：这两个线程是唯一的局域网出站源（UDP 教师机发现 / 呼叫轮询），
    #   必须真正不启动；只把 monitor.json 的 enabled 关掉是不够的
    #   （reporter.start_auto() 只看 has_identity()，仍会每 8 秒广播）。
    if not is_teacher and not is_teach and not offline:
        try:
            from src import reporter
            reporter.start_auto()
        except Exception:                       # noqa: BLE001 —— 兜住一切，别拖垮启动
            log.warning("教师机自动发现线程启动失败，学生端按单机模式运行")
        try:
            from .routers import profile as profile_router
            profile_router.start_watch()
        except Exception:                       # noqa: BLE001
            log.warning("教室呼叫轮询启动失败，求指教将不可用")
        # ★ 5.4.0：题库回到学生端本机（安装目录的「题库」），
        #   不再向教师端拉远程索引 —— 见 core/routers/bank.py 顶部说明。
        # ★ 5.10：开机从教师端整包同步题库（后台线程，不阻塞内核启动）。
        #   只在"正常学生模式"起：讲题模式不上报也不需要跟教师端对齐，
        #   离线版没有局域网。同步失败只影响版本，不影响做题与判分
        #   （判分全程本机，见 docs/5.10-学生端瘦壳重启设计（草案）.md）。
        try:
            from src.content_sync import ContentSync
            sync = ContentSync(on_reload=kstate.load_bank)
            kstate.STATE.content_sync = sync
            sync.start()
        except Exception:                       # noqa: BLE001
            log.warning("内容同步启动失败，按本地题库继续（不影响做题）")
        # ★ 6.4.1：程序自更新 —— 学生端只留壳，内核/规则/界面都从教师端拉。
        #   只"落盘 + 标待生效"，不动正在跑的东西；下次启动才是新版本。
        #   拉不到、包坏了都不影响本堂课（这正是 6.4.0 回退链留的后路）。
        try:
            from src.app_update_sync import AppUpdateSync
            ups = AppUpdateSync()
            kstate.STATE.app_update = ups
            ups.start()
        except Exception:                       # noqa: BLE001
            log.warning("程序自更新启动失败（不影响做题，只是不会自动跟版）")
    try:
        from .routers import call as call_router
        call_router.start()
    except Exception:                       # noqa: BLE001
        log.warning("待发回执读取失败")

    # ★ 教师端模式：起 TCP 服务端，接学生端上报（成绩 / 教室呼叫）。
    #   协议与 3.x 教师端完全一致（src/netproto.py），所以 3.x 的学生端和
    #   4.0 的学生端都能连上来 —— 一个班混跑两代完全没问题。
    if kstate.STATE.mode == "teacher":
        try:
            from .routers import teacher as teacher_router
            r = teacher_router.start_server()
            if r.get("ok"):
                log.info("教师端服务已监听：%d（学生端往这里上报）", r["port"])
            else:
                log.warning("教师端服务启动失败：%s（界面照常可用，只是收不到上报）",
                            r.get("error"))
        except Exception:                   # noqa: BLE001
            log.warning("教师端服务启动异常（界面照常可用）")
        # ★ 5.10：起内容服务，把题库整包发给学生（HTTP，19101 起顺延）。
        #   ★ 与 5.4.0 删掉那个"19101 内容服务"**不是一回事**：
        #     那次是"集中判分的配套"，学生端上课时逐题依赖它，它 accept 一断
        #     全班评分就全失败（2026-12-10 事故）。现在它只在学生**开机那一刻**
        #     被用到，上课后学生端不再碰它 —— 它挂了最多是这次开机没拉成，
        #     判分与上报完全不受影响。独立性也做了：它在自己的线程里，
        #     与 19100 上报通道互不影响。
        try:
            from src.teacher.content_service import ContentService
            # ★ 6.4.3：发给学生的那份题，必须是**正在判分用的那份**。
            #   原先只问 config.current_bank()，忽略了 --bank-root 指定的题库
            #   （壳带自定义题库根目录启动时，内容服务会答"还没有题库"）。
            #   bank_path 每次 load_bank 都刷新，换库 / 同步后自然跟着变。
            def _bank_provider():
                p = getattr(kstate.STATE, "bank_path", "") or ""
                if p:
                    from pathlib import Path as _P
                    d = _P(p)
                    if d.is_dir():
                        return d
                from src import config as _cfg
                return _cfg.current_bank()

            svc = ContentService(bank_dir_provider=_bank_provider)
            port = svc.start()
            kstate.STATE.content_service = svc
            # 立刻在后台算一次版本并打包：老师还没上课、还没学生来拉的时候，
            # 看板上就能显示"本堂课版本 xxxx"。以后整堂课都钉在这个版本上。
            svc.warm_up()
            log.info("内容服务已监听：%d（学生端开机从这里取题库）", port)
        except Exception as e:              # noqa: BLE001
            log.warning("内容服务启动失败：%s（学生端将用安装时的题库）", e)

        # ★ 5.11：预热题库自带的评分模块（.judge/）。
        #   首次加载要编译十来个文件、再跑几道题自检，几百毫秒到一两秒 ——
        #   放在这里，别落在学生点「评分」的那一刻（全班会同时点）。
        #   预热的结论不拦启动：自检不过就是回退内置评分，照常能判分。
        try:
            from src import judge_pkg
            js = judge_pkg.warm_up()
            if js.get("present"):
                log.info("评分模块：%s — %s", js.get("engine"), js.get("msg"))
        except Exception as e:              # noqa: BLE001
            log.warning("评分模块预热失败（用内置评分）：%s", e)
    # 说明：5.4.0 曾在此处注明"不再启动 19101 内容服务"，理由是它作为集中判分
    # 的配套会让学生端上课时依赖它。5.10 重新引入的是一个**只服务开机同步**的
    # 独立服务，学生上课后不再访问，判分与上报不经过它 —— 见上面那段注释。
    try:
        yield
    finally:
        # ★ 5.10：先停内容同步/内容服务，避免退出时线程还在写题库目录。
        for _name in ("content_sync", "content_service"):
            _obj = getattr(kstate.STATE, _name, None)
            if _obj is not None:
                try:
                    _obj.stop()
                except Exception:              # noqa: BLE001
                    pass
                setattr(kstate.STATE, _name, None)
        # ★ 先告诉教师端"我下线了"（学生端才发）：否则卡片要再挂 15 分钟在线。
        if mode == "student" and not offline:
            try:
                from src import reporter
                reporter.goodbye()
            except Exception:
                pass
        # 退出时卸载练习盘：残留的 Z: 会一直留在资源管理器里，学生会以为
        # 上次的卷还在。os._exit 走不到 atexit，所以退出路径上都要显式卸。
        try:
            from src import vdrive
            vdrive.unmount()
            log.info("练习盘已卸载")
        except Exception:
            pass


def create_app(token: str = "", dev: bool = False) -> FastAPI:
    app = FastAPI(
        lifespan=_lifespan,
        title="信考讲练内核 API",
        version=kstate.API_VERSION,
        docs_url="/docs" if dev else None,
        redoc_url=None,
        openapi_url="/openapi.json" if dev else None,
    )
    app.state.token = token or ""
    app.state.dev = dev

    app.add_middleware(
        CORSMiddleware,
        allow_origins=ALLOWED_ORIGINS,
        allow_methods=["GET", "POST", "PUT", "DELETE"],
        allow_headers=["Content-Type", "X-KX-Token", "X-KX-Purpose"],
        allow_credentials=False,
    )

    # ------------------------------------------------------------ 鉴权
    @app.middleware("http")
    async def _auth(request: Request, call_next):
        path = request.url.path
        # ★ 6.4.1：/ui 是"外置界面"的静态文件（html/js/css/字体），浏览器直接加载，
        #   没法带 X-KX-Token —— 放行它。它只吐文件、不碰任何数据，放行不降低安全性：
        #   所有 /api/* 仍然要 token。
        if (request.method == "OPTIONS" or path in PUBLIC_PATHS
                or path == "/ui" or path.startswith("/ui/")):
            return await call_next(request)
        want = app.state.token
        if want and not app.state.dev:
            got = request.headers.get("X-KX-Token", "")
            if not hmac.compare_digest(got, want):
                return JSONResponse(
                    status_code=401,
                    content=ApiFail(error=ApiError(
                        code="UNAUTHORIZED",
                        message="内核鉴权失败：请从客户端启动，或检查 token。",
                    )).model_dump(),
                )
        return await call_next(request)

    # ------------------------------------------------- 数据用途（教师端合并讲题后）
    # ★ 4.0 把讲题合并进教师端了：**同一个进程**里有两个窗口 ——
    #   主窗口看全班成绩（数据目录 XKTeacher）
    #   讲题窗口做练习（数据目录 XKTeacher\teach）
    # 练习相关的东西（答题工作区 / 练习盘副本 / 成绩库）必须分开，
    # 否则「讲题时打开的题」会污染教师端记录，「清空成绩」会清掉讲题内容。
    # 讲题窗口的请求带一个头 X-KX-Purpose: teach → 这个请求里的
    # config.user_dir() 解析到讲题目录。其它模式只有一种用途，不受影响。
    @app.middleware("http")
    async def _purpose(request: Request, call_next):
        purpose = request.headers.get("X-KX-Purpose", "").strip().lower()
        token = None
        if purpose in ("teach", "main"):
            try:
                from src import config as kconfig
                token = kconfig.set_purpose_ctx(purpose)
            except Exception:
                token = None
        try:
            return await call_next(request)
        finally:
            if token is not None:
                try:
                    from src import config as kconfig
                    kconfig.reset_purpose_ctx(token)
                except Exception:
                    pass

    # ------------------------------------------------------------ 异常 → 统一信封
    @app.exception_handler(HTTPException)
    async def _http_err(request: Request, exc: HTTPException):
        code = "HTTP_%d" % exc.status_code
        message = exc.detail if isinstance(exc.detail, str) else "请求失败"
        return JSONResponse(
            status_code=exc.status_code,
            content=ApiFail(error=ApiError(code=code, message=message)).model_dump(),
        )

    @app.exception_handler(RequestValidationError)
    async def _valid_err(request: Request, exc: RequestValidationError):
        first = (exc.errors() or [{}])[0]
        loc = ".".join(str(x) for x in first.get("loc", []) if x != "body")
        return JSONResponse(
            status_code=400,
            content=ApiFail(error=ApiError(
                code="INVALID_INPUT",
                message="参数不合法：%s" % (first.get("msg", "校验失败")),
                detail=loc,
            )).model_dump(),
        )

    @app.exception_handler(Exception)
    async def _boom(request: Request, exc: Exception):
        # 客户端只看到规范化的错误，堆栈进日志
        log.error("未捕获异常 %s %s\n%s", request.method, request.url.path,
                  traceback.format_exc())
        return JSONResponse(
            status_code=500,
            content=ApiFail(error=ApiError(
                code="INTERNAL",
                message="内核处理出错，请把这一句反馈给开发者：%s" % type(exc).__name__,
            )).model_dump(),
        )

    # ------------------------------------------------- WebSocket 事件推送（E07）
    @app.websocket("/ws/events")
    async def _ws_events(ws: WebSocket):
        """把"有什么变了"推给前端。

        ★ 鉴权单独做：http 中间件不处理 websocket scope，
          而浏览器不能给 WebSocket 设自定义头 → token 走查询参数。
        ★ 推不动就断开：前端会自己重连，重连不上就退回轮询（轮询一直在）。
        """
        want = app.state.token
        if want and not app.state.dev:
            got = ws.query_params.get("token", "")
            if not hmac.compare_digest(got, want):
                await ws.close(code=1008)
                return
        from . import events as kevents
        await ws.accept()
        kevents.register(ws)
        try:
            while True:
                # 前端不发消息，这里只是等着；断开时 receive 会抛
                await ws.receive_text()
        except Exception:
            pass
        finally:
            kevents.unregister(ws)

    # ------------------------------------------------------------ 路由
    from .routers import assign as assign_router
    from .routers import bank as bank_router
    from .routers import boot as boot_router
    from .routers import call as call_router
    from .routers import exam as exam_router
    from .routers import health as health_router
    from .routers import profile as profile_router
    from .routers import pets as pets_router
    from .routers import system_update as system_router
    from .routers import teacher as teacher_router

    app.include_router(health_router.router)
    app.include_router(boot_router.router)
    app.include_router(assign_router.router)
    app.include_router(bank_router.router)
    app.include_router(exam_router.router)
    app.include_router(profile_router.router)
    app.include_router(call_router.router)
    app.include_router(teacher_router.router)
    app.include_router(pets_router.router)
    app.include_router(system_router.router)

    # --------------------------------------------------- 前端热更（6.4.1 M4）
    # 存在外置界面目录时，把 dist 挂到 /ui：壳据此把窗口导航到本机端口，
    # 前端就从"打进安装包的资源"变成"可随更新包替换的内容"。
    # ★ 不改默认路径：目录不存在就什么都不挂，窗口照旧走打包资源（零风险）。
    # ★ 只在本机回环上服务（内核只绑 127.0.0.1），且 /ui 是静态文件、不碰鉴权。
    try:
        from src import config as kconfig
        web_dir = kconfig.user_dir() / "kernel" / "web"
        if (web_dir / "index.html").is_file():
            from fastapi.staticfiles import StaticFiles
            app.mount("/ui", StaticFiles(directory=str(web_dir), html=True), name="ui")
            log.info("外置界面已挂载：%s → /ui", web_dir)
    except Exception as e:  # 挂载失败不能拖死内核：回退打包资源
        log.warning("外置界面挂载失败（忽略，走内置）：%s", e)

    return app
