# -*- coding: utf-8 -*-
"""教师端服务端：asyncio 单线程并发（TCP 收结果 + UDP 应答广播）。

3.0.0 起从「线程池 + 每连接一个线程」升级为 **asyncio 单线程事件循环**：

- **TCP**：``asyncio.start_server`` 单事件循环并发处理所有连接。原来 60 台
  学生机每 2.5 秒轮询 = 每秒 24 条短连接，旧版要在线程池里排队；现在一个
  事件循环里全是毫秒级协程，连接再多也不新建 OS 线程，内存/上下文切换开销
  从「与连接数成正比」降到「常量」。
- **UDP**：``asyncio.DatagramProtocol`` 同一事件循环里应答广播探测。
- **DB 写**：sqlite3 是**阻塞**的，不能直接在事件循环里调（会卡住所有连接）。
  所以 DB 的写/读操作一律 ``asyncio.to_thread`` 丢到默认线程池执行——事件循环
  只负责「网络 I/O + 调度」，阻塞的磁盘/锁操作交给线程池，两者互不拖累。
  ``TeacherDB`` 本身已线程安全（写连接加锁、读连接每线程独立、WAL），
  to_thread 下依旧成立。

为什么这样分：网络并发是**IO-bound**（等学生端发数据、等回包），asyncio 天然
合适；SQLite 写是**CPU/磁盘-bound**（拿锁、落盘），线程池合适。各用所长。

线程边界（与旧版一致，Qt 更严格）：asyncio 线程**不碰任何控件**，收到会改变
界面的消息只调 ``on_report`` 回调（外面接的是 ``queue.Queue.put``，主线程用
QTimer 轮询取走）。任何协程出错只影响它自己那条连接，不影响事件循环。
"""
import asyncio
import os
import socket
import threading
import time

from .. import auth_session, netproto, diaglog
from core import events as kevents
from . import db, paths as teacher_paths

def _own_ips():
    """本机的全部 IP（回环 + 各网卡局域网地址 + 主机名解析结果）。

    用途：识别**教师机自己那台学生端**。教师常在教师机上开学生端讲题，
    判分结果一样会报过来；若不识别，这些"满分演示"会混进班级统计，
    把每道题的平均分和满分率人为拉高，统计就失真了。

    判据很简单：**来源是本机**。学生机都在别的机器上，不会命中。
    枚举逻辑统一走 netproto（学生端广播探测用的是同一份），两端口径一致。
    """
    ips = set(netproto.local_ips_v4(include_loopback=True))
    # ::1 / ::ffff:127.0.0.1：IPv6 环境下的回环写法，本机上报可能是这两种
    ips.update(("::1", "::ffff:127.0.0.1"))
    return ips


class TeacherServer:
    """asyncio 版教师端服务端。

    对外接口与旧版（线程池版）完全一致，调用方（teacher_main.py / ui6.py）
    无需改动：
      - ``.db`` ``.port`` ``.name`` ``.stats`` ``.on_report`` ``.own_ips``
      - ``.start()`` 同步返回（内部起 asyncio 线程）
      - ``.stop()`` 同步停止
    """

    def __init__(self, db_path, port=netproto.DEFAULT_PORT, name="教师机",
                 db_obj=None):
        self.port = port
        self.name = name
        # ★ 2026-11-12 加固：允许复用 core.routers.teacher.db() 的实例。
        #   原来路由层和 TCP 层各建一个 TeacherDB，同一个库两条写连接、两把
        #   互不相干的锁，交卷高峰容易撞 database is locked。
        self.db = db_obj if db_obj is not None else db.TeacherDB(db_path)
        self.running = False
        # 可选回调：收到"会改变界面数据"的消息后触发（判分结果 / 上线 / 求助 /
        # 学生回执）。**轮询不触发** —— 每 2.5 秒 × 全班会把界面刷到卡死。
        self.on_report = None
        # discover = 收到学生机广播探测的次数。**诊断"学生机找不到教师机"的关键指标**：
        # 为 0 → 广播根本没到本机（防火墙拦了入站 / 不同网段 / 发错网卡）；
        # 大于 0 → 广播到了，教师端也回了，问题在学生端收不到回包或地址不对。
        # polls = 学生端轮询次数（教室呼叫链路的心跳）：为 0 说明学生端连不上，
        # 界面上的"已点名"就永远停在"待送达"。
        self.stats = {"reports": 0, "pings": 0, "bad": 0, "demo": 0,
                      "discover": 0, "polls": 0, "helps": 0, "byes": 0,
                      # 写库失败 / 补发重复：顶栏对账与诊断脚本要用
                      "report_errors": 0, "report_duplicates": 0,
                      # P0-3：鉴权计数。unsigned = 旧版学生端无票据灰度放行，
                      # auth_reject = 伪造/错票据被拒，auth_ok = 校验通过
                      "unsigned": 0, "auth_ok": 0, "auth_reject": 0}
        # 19100 会话票据的私有密钥（只存教师机，不下发）。密钥文件持久化，
        # 教师端重启后学生端待发队列里的旧报文仍能验签补发。
        self.auth_secret = auth_session.load_or_create_secret(
            teacher_paths.user_dir())
        # 默认灰度：无票据的旧版学生端照常放行并计数；设 XK_AUTH_STRICT=1
        # 可切到严格模式（只收带有效票据的报文）。机房混版本时别开严格。
        self.auth_strict = str(os.environ.get("XK_AUTH_STRICT") or "").lower() \
            in ("1", "true", "yes", "on")
        # 同机同题短窗去重：只记**已成功入库**的键，写库失败仍可补发
        self._recent_reports = {}
        self.own_ips = _own_ips()  # 来源是本机的 → 直接拒收并清理（见 _serve / _purge_own）
        # asyncio 事件循环运行在独立线程；主线程（Qt）通过这两个对象通信。
        self._loop = None
        self._thread = None
        self._tcp_server = None
        self._udp = None
        self._purge_own()
        # 服务线程启动失败的原因（原来被静默吞掉，界面完全看不到）
        self.start_error = ""
        # 是否允许**回环地址**（127.0.0.1）来源的消息收发。
        #   默认 False = 与 3.x 完全一致（本机来源一律丢弃）；
        #   教师机本机要开学生端演示、且要能收教室呼叫时置 True
        #   （成绩照样标 demo 排除出统计，口径不变）。
        # 5.10 内容版本锁：教师端当前供的题库版本（由内核注入 ContentService.version_cached）。
        #   ★ 必须是 O(1)：poll 每 2.5 秒一次 × 60 台，这里绝不能算哈希或扫目录。
        self.content_version_fn = None
        # 学生上报的版本，**只放内存**不写库：进课堂看板用，重启即清（重启就是新的课）
        self._cver = {}
        self.allow_loopback = False

    def _purge_own(self):
        """启动即清掉历史里本机（教师机自己）留下的记录。

        旧版只把本机上报标 demo、却没拦住 seen，导致本机 ping/poll 照样写进 seen、
        名单里始终挂着教师机本机。现在 _serve 直接拒收本机上报，这里再把历史残留
        （seen 在线记录 + reports 成绩）按来源 IP 清掉，列表立刻干净。
        """
        try:
            ips = list(self.own_ips)
            if not ips:
                return
            qs = ",".join("?" for _ in ips)
            self.db.con.execute(
                "DELETE FROM reports WHERE ip IN (%s)" % qs, ips)
            self.db.con.execute(
                "DELETE FROM seen WHERE ip IN (%s)" % qs, ips)
            self.db.con.commit()
        except Exception:
            pass

    # ---------------- 生命周期 ----------------
    def start(self):
        """启动：在独立线程里跑 asyncio 事件循环，同步返回。

        绑定失败（端口占用）会抛 RuntimeError（与旧版一致，调用方据此给人话提示）。
        """
        if self.running:
            return True
        # 先在主线程里把 TCP/UDP 都 bind 好：bind 失败能**同步**抛给调用方，
        # 不必等事件循环线程起来后再发现端口占用。
        try:
            self._tcp_sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
            self._tcp_sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
            self._tcp_sock.bind(("", self.port))
            self._tcp_sock.listen(64)
            self._tcp_sock.setblocking(False)
            # ★ 端口传 0 时由系统挑一个空闲端口，**必须把实际端口读回来**：
            #   否则 self.port 永远是 0，界面显示「监听中 · 0」，
            #   学生端照着连也连不上（自动挑端口的场景下就是这么废的）。
            self.port = self._tcp_sock.getsockname()[1]
        except Exception as e:
            self._tcp_sock = None
            raise RuntimeError("TCP %d 端口监听失败：%s" % (self.port, e))
        try:
            self._udp_sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
            self._udp_sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
            self._udp_sock.bind(("", self.port))
            self._udp_sock.setblocking(False)
        except Exception:
            self._udp_sock = None   # 广播应答失败不影响 TCP 上报
        self.running = True
        # ★ 事件循环放独立线程，主线程（Qt）照跑自己的 app.exec()。
        #   daemon=True：主线程退出即被解释器回收，进程干净退出（沿用旧版守护线程的语义）。
        self._thread = threading.Thread(target=self._run_loop,
                                        daemon=True, name="t-asyncio")
        self._thread.start()
        return True

    def _run_loop(self):
        """事件循环线程：建 loop、挂协议、跑起来。"""
        loop = asyncio.new_event_loop()
        asyncio.set_event_loop(loop)
        self._loop = loop
        try:
            # TCP：把已 bind 的 socket 交给 asyncio
            self._tcp_server = loop.run_until_complete(
                asyncio.start_server(self._handle_conn, sock=self._tcp_sock))
            # UDP：广播探测应答
            if self._udp_sock is not None:
                self._udp = loop.run_until_complete(
                    loop.create_datagram_endpoint(
                        lambda: _DiscoverProtocol(self),
                        sock=self._udp_sock))
            loop.run_forever()
        except Exception as e:
            # ★ 这里原来写的是 `except Exception: pass` —— 静默吞掉异常，
            #   结果是"TCP 服务根本没起来"却毫无痕迹：UDP 在监听（netstat 能看到），
            #   TCP 没有，而 start() 已经返回 True（TCP socket 是在 start() 里
            #   bind 的，绑定成功 ≠ asyncio 接管成功）。
            #   学生端连不上教师机时，界面上什么都看不出来 —— 极难查。
            #   现在把异常打出来，并在教师端界面上能看到。
            import traceback
            import logging
            logging.getLogger("xk.teacher").error(
                "教师端服务线程异常退出：%s\n%s", e, traceback.format_exc())
            self.start_error = str(e)
            try:
                self._tcp_server = None
            except Exception:
                pass
        finally:
            # 收尾：关 TCP/UDP、关 DB，保证退出干净
            try:
                if self._tcp_server is not None:
                    self._tcp_server.close()
                    loop.run_until_complete(self._tcp_server.wait_closed())
            except Exception:
                pass
            try:
                if self._udp is not None:
                    self._udp[0].close()
            except Exception:
                pass
            self.running = False
            self._loop = None

    def stop(self):
        """停止：通知事件循环退出并等待线程结束。"""
        self.running = False
        loop = self._loop
        if loop is not None:
            # 跨线程安全地调度 loop.stop()，让 run_forever 返回
            try:
                loop.call_soon_threadsafe(loop.stop)
            except Exception:
                pass
        th = self._thread
        if th is not None and th.is_alive():
            th.join(timeout=3.0)
        self._thread = None
        try:
            self.db.close()
        except Exception:
            pass

    # ---------------- P0-3：19100 写操作鉴权与合理性 ----------------
    def _authorize(self, kind, msg, ip):
        """校验 report / pet_op 的会话票据与报文摘要。

        返回 False 表示**直接拒收**（不回写库结果）。无票据的旧版学生端
        默认灰度放行并记 unsigned；``XK_AUTH_STRICT=1`` 时改为拒收。
        """
        if kind not in ("report", "pet_op"):
            return True
        ticket = str(msg.get("ticket") or "")
        rid = str(msg.get("rid") or "")
        if not ticket:
            self.stats["unsigned"] += 1
            diaglog.log("unsigned_write",
                        "kind=%s ip=%s rid=%s" % (kind, ip, rid))
            if self.auth_strict:
                self.stats["auth_reject"] += 1
                return False
            return True
        info = auth_session.parse_ticket(self.auth_secret, ticket)
        if not info:
            self.stats["auth_reject"] += 1
            diaglog.log("auth_reject",
                        "reason=bad_ticket kind=%s ip=%s rid=%s" % (kind, ip, rid))
            return False
        # 票据绑定来源 IP：换机器拿着别人的票据也没用
        if str(info.get("ip") or "") != str(ip or ""):
            self.stats["auth_reject"] += 1
            diaglog.log("auth_reject",
                        "reason=ip kind=%s ip=%s ticket_ip=%s" %
                        (kind, ip, info.get("ip")))
            return False
        # 票据绑定身份：不能拿自己的票据报别人的名字 / 动别人的钱包
        if (str(info.get("k") or "") != str(msg.get("klass") or "").strip()
                or str(info.get("s") or "") != str(msg.get("student") or "").strip()):
            self.stats["auth_reject"] += 1
            diaglog.log("auth_reject",
                        "reason=identity kind=%s ip=%s ticket=%s/%s msg=%s/%s" %
                        (kind, ip, info.get("k"), info.get("s"),
                         msg.get("klass"), msg.get("student")))
            return False
        # 摘要覆盖报文字段：改分 / 改操作会被发现
        fields = (auth_session.report_fields(msg) if kind == "report"
                  else auth_session.pet_fields(msg))
        if not auth_session.verify(info.get("salt"), fields, msg.get("sig")):
            self.stats["auth_reject"] += 1
            diaglog.log("auth_reject",
                        "reason=signature kind=%s ip=%s rid=%s" % (kind, ip, rid))
            return False
        self.stats["auth_ok"] += 1
        return True

    @staticmethod
    def _reasonable_report(msg):
        """服务端合理性校验：挡住明显捏造的分数与空题号。"""
        try:
            total = float(msg.get("total") or 0)
            score = float(msg.get("score") or 0)
        except (TypeError, ValueError):
            return False
        if total < 0 or score < 0 or score > total:
            return False
        return bool(str(msg.get("qid") or "").strip())

    @staticmethod
    def _report_dup_key(msg, ip):
        return (str(ip or ""), str(msg.get("klass") or ""),
                str(msg.get("student") or "").strip(),
                str(msg.get("qid") or "").strip())

    def _too_soon(self, msg, ip, now=None):
        """同机同题 5 秒内换 rid 重发 → 真重复，不必再写库。

        ★ 放在网络层而不是 ``db.add``：数据层必须保留「重做后再次交卷」
        的语义（积分仍按轮次去重，不会重复发星），这里只挡传输层重发。
        """
        key = self._report_dup_key(msg, ip)
        prev = float(self._recent_reports.get(key, 0) or 0)
        return (now if now is not None else time.time()) - prev < 5.0

    def _mark_report(self, msg, ip):
        """只有真写入成功的报文才记入短窗，写库失败仍允许学生端补发。"""
        self._recent_reports[self._report_dup_key(msg, ip)] = time.time()

    # ---------------- TCP 处理（协程） ----------------
    async def _handle_conn(self, reader, writer):
        """一条连接一个协程：读一行 → 处理 → 回包 → 关。"""
        ip = ""
        try:
            peer = writer.get_extra_info("peername")
            if peer:
                ip = peer[0]
        except Exception:
            pass
        try:
            # 读一行（带超时，防止半包/慢连接占住协程）
            try:
                line = await asyncio.wait_for(reader.readline(),
                                              timeout=netproto.TIMEOUT * 4)
            except Exception:
                return
            if not line:
                return
            msg = netproto.loads(line)
            if not isinstance(msg, dict) or msg.get("magic") != netproto.MAGIC:
                self.stats["bad"] += 1
                return
            # ★ 讲题窗口下发的题目**必须先处理**：它就是从本机（127.0.0.1）发来的，
            #   而下面的 own_ips 会把本机来的消息全丢掉（那是防教师机自己的学生端
            #   污染统计）。不先接住的话，下发会被自己挡下来，永远发不出去。
            kind0 = msg.get("type")
            # ★ 5.0.5 名单校验：学生端登记时问一句"我在名单里吗"。
            #   放在 own_ips 过滤之前，是因为**教师机自己开的学生端**也要能登记
            #   （老师在本机演示/测试）。这是一次只读存在性查询，不写库、不计数。
            if kind0 == "roster_check":
                k_stu = (msg.get("klass") or "").strip()
                n_stu = (msg.get("student") or "").strip()
                # ★ 5.0.5：**在课中**时，"我填的班级"必须等于"这堂课上的班级"，
                #   否则就是走错教室 / 班级写错 —— 这一条不管名单有没有都成立。
                sess = await asyncio.to_thread(self.db.session)
                cur = str((sess or {}).get("klass") or "").strip()
                in_class = bool((sess or {}).get("started_at"))
                mixed = bool((sess or {}).get("mixed")) and in_class
                seat_info = {}
                if in_class and cur and k_stu and k_stu != cur:
                    status = "wrong_class"
                elif mixed:
                    # ★ 6.2.2 混班练习：不锁定班级 —— 任何班的学生都能登记，
                    #   仍按学生自报的班级查该班名单；座位表是每班一张，同一机号
                    #   在两个班的表里是两个人，混班下跳过座位校验（否则必打架）。
                    status = await asyncio.to_thread(
                        self.db.roster_check, k_stu, n_stu)
                else:
                    status = await asyncio.to_thread(
                        self.db.roster_check, k_stu, n_stu)
                    # ★ 5.0.7 座位判定：老师指定过座位，就得按座位坐。
                    #   机号从**这条连接的来源 IP** 取（机房固定 IP，稳）。
                    if status == "ok":
                        seat_no = self.db.seat_no(ip)
                        seat_info = await asyncio.to_thread(
                            self.db.check_seat, k_stu, n_stu, seat_no)
                        status = str(seat_info.get("status") or "ok")
                strict = await asyncio.to_thread(self.db.roster_strict)
                # P2-2：回给学生的「我的机号」也按名单优先、IP 兜底；
                # 上面的 seat_info 仍是**来源 IP 的实际机号**，用于坐错座位校验，
                # 两者不能混为一谈。
                my_seat, my_seat_src = await asyncio.to_thread(
                    self.db.seat_of_student, k_stu, n_stu, ip)
                writer.write(netproto.dumps(
                    {"type": "roster_check_ack", "magic": netproto.MAGIC,
                     "status": status, "strict": bool(strict),
                     "current": cur if in_class else "",
                     "mixed": mixed,
                     "seat": seat_info.get("seat", ""),
                     "occupant": seat_info.get("occupant", ""),
                     "mine": seat_info.get("mine", ""),
                     "seatNo": my_seat or "",
                     "seatSource": my_seat_src,
                     # P0-3：登记时就把会话票据给出去，之后 report / pet_op
                     # 都带这张票据 + 报文摘要（旧版学生端没有，走灰度）
                     "session": auth_session.issue_session(
                         self.auth_secret, k_stu, n_stu, ip)}))
                await writer.drain()
                return
            if kind0 in ("assign_set", "assign_clear"):
                if ip not in ("127.0.0.1", "::1", "::ffff:127.0.0.1"):
                    self.stats["bad"] += 1
                    return
                if kind0 == "assign_clear":
                    await asyncio.to_thread(self.db.assign_clear)
                    writer.write(netproto.dumps(
                        {"type": "assign_ack", "magic": netproto.MAGIC,
                         "ok": True, "ids": []}))
                    await writer.drain()
                    return
                ids_body = msg.get("ids") or []
                klass_body = msg.get("klass") or ""
                auto = 0
                try:
                    from .. import bank as bank_mod
                    auto = bank_mod.time_plan(
                        ids_body, self.db.timer_presets())[0]
                except Exception:
                    auto = 0
                dur = msg.get("duration")
                try:
                    dur = None if dur is None else max(0, int(dur))
                except (TypeError, ValueError):
                    dur = None
                ids = await asyncio.to_thread(
                    self.db.assign_set, ids_body, klass_body,
                    dur if dur is not None else auto, auto)
                writer.write(netproto.dumps(
                    {"type": "assign_ack", "magic": netproto.MAGIC,
                     "ok": bool(ids), "ids": ids}))
                await writer.drain()
                return
            # ★ 教师机本机（含本机另开的学生端 / 讲题窗口）一律不收：本机上报会写进
            #   seen/reports，污染班级名单与统计；讲题本就是纯本机演示，不进任何列表。
            #
            #   ★ 但**回环地址（127.0.0.1）例外**（2026-11 修）：
            #   原来这里把回环也一起丢了，导致"教师机本机开的学生端"既收不到
            #   成绩、也**收不到教室呼叫** —— 老师在自己机上点名演示，学生端
            #   毫无反应。现在改成：回环来源照常收发，但打上 demo 标记，
            #   统计照样排除（口径不变），呼叫链路却通了。
            #   非回环的本机地址（教师机用局域网 IP 开学生端）仍然整体丢弃。
            ip_loop = ip in ("127.0.0.1", "::1", "::ffff:127.0.0.1")
            if ip in self.own_ips and not (ip_loop and self.allow_loopback):
                return
            kind = msg.get("type")
            # P0-3：写操作先验票据与摘要，再验分数范围；不合法直接拒收
            if not self._authorize(kind, msg, ip):
                self.stats["bad"] += 1
                return
            if kind == "report" and not self._reasonable_report(msg):
                self.stats["bad"] += 1
                diaglog.log("report_invalid",
                            "ip=%s rid=%s qid=%s score=%s total=%s" %
                            (ip, msg.get("rid"), msg.get("qid"),
                             msg.get("score"), msg.get("total")))
                return
            reply = {"type": "ack", "magic": netproto.MAGIC}
            notify = True
            if kind == "report":
                if ip_loop:
                    # 回环来源的成绩标 demo：统计里排除，名单里也不算数
                    msg["demo"] = 1
                    self.stats["demo"] += 1
                rid = str(msg.get("rid") or "")
                # P0-3：5 秒内同一台机同一道题的换 rid 重发，直接回 duplicate ack，
                # 学生端据此清掉待发队列；数据层的重复交卷语义不受影响。
                if self._too_soon(msg, ip):
                    self.stats["report_duplicates"] += 1
                    reply["rid"] = rid
                    reply["duplicate"] = True
                    notify = False
                    writer.write(netproto.dumps(reply))
                    await writer.drain()
                    return
                # ★ 2026-11-12 加固：写库失败不再被外层 except 静默吞掉。
                #   回 error 包（而不是直接关连接），学生端才知道要保留待发队列。
                try:
                    added = await asyncio.to_thread(self.db.add, msg, ip)
                    self.stats["reports"] += 1
                    if added:
                        self._mark_report(msg, ip)
                    if rid:
                        reply["rid"] = rid
                    if not added:
                        self.stats["report_duplicates"] += 1
                        reply["duplicate"] = True
                    else:
                        # ★ 5.6.0 课堂任务：交卷成功后通知任务引擎更新进度。
                        #   correct_n/accuracy/streak 的达成判定由 features.py
                        #   内部从 reports 权威数据计算，这里只传题目与本次得分，
                        #   失败不影响成绩主流程（任务只是附加激励）。
                        try:
                            total = float(msg.get("total") or 0)
                            score = float(msg.get("score") or 0)
                            # ★ 5.8.4 修复（S1）：任务进度必须用 db.add 认过的
                            #   规范身份（名单原名，机号优先），不能用客户端
                            #   自报姓名 —— 否则星加在"张三丰"、任务进度记在
                            #   "张三"，领奖时又按规范名查到"未达成"。
                            await asyncio.to_thread(
                                self.db.task_report,
                                str(msg.get("_c_klass") or msg.get("klass") or ""),
                                str(msg.get("_c_student") or msg.get("student") or ""),
                                str(msg.get("qid") or ""),
                                bool(total > 0 and score >= total),
                                0,  # streak 由内部从 reports 计算
                                int(score / total * 100) if total > 0 else 0,
                            )
                        except Exception:  # noqa: BLE001  任务引擎不能拖垮收成绩
                            diaglog.log("task_report_error", "rid=%s" % rid)
                        # ★ 5.8.7：这题按彩蛋入了星 → 回给学生端（彩蛋窗据此
                        #   从「结算中…」翻成「★ +1」）；没入星就不带这个字段。
                        aw = msg.get("_award")
                        if isinstance(aw, dict):
                            reply["award"] = aw
                except Exception as e:
                    self.stats["report_errors"] += 1
                    diaglog.log("report_db_error",
                                "ip=%s rid=%s err=%r" % (ip, rid, e))
                    reply = {"type": "error", "magic": netproto.MAGIC,
                             "reason": "db", "rid": rid,
                             "message": "成绩写入失败，请稍后重试或联系老师"}
                    notify = False
            elif kind == "ping":
                await asyncio.to_thread(self.db.touch, msg, ip)
                self.stats["pings"] += 1
            elif kind == "bye":
                # ★ 学生端**正常退出**（关软件 / 关机）时会发这一条。
                #   在线判据是"last_seen 在 15 分钟内"，那是为扛网络抖动；
                #   但正常关机也挂 15 分钟，老师会以为学生还在（2026-11 机房反馈）。
                #   记一笔下线时间 → 界面立刻判离线；学生端崩溃/被强杀时没有这条，
                #   仍按 15 分钟窗口兜底。
                await asyncio.to_thread(self.db.mark_offline, msg)
                self.stats["byes"] += 1
            elif kind == "poll":
                # 轮询 = 这台学生机还活着（哪怕一题没做），顺手刷新在线时间。
                # ★ 降频写库：每 2.5 秒一次 × 全班会把磁盘写爆（见 db.touch_throttled）
                await asyncio.to_thread(self.db.touch_throttled, msg, ip)
                # ★ 5.10：顺手收下它开机同步到的题库版本（纯内存，零 IO）
                self._note_cver(msg)
                self.stats["polls"] += 1
                reply = await self._poll_reply(msg, ip)
                # 轮询每 2.5 秒一次，**不能**每次都去刷界面：
                # 60 台机器会把 Qt 主线程刷到卡死（界面本来就有 5 秒自动刷新兜着）
                notify = False
            elif kind == "help":
                await self._on_help(msg, ip)
                self.stats["helps"] += 1
            elif kind == "call_ack":
                await self._on_call_ack(msg)
            elif kind == "pet_op":
                reply = await self._on_pet_op(msg, ip)
            else:
                self.stats["bad"] += 1
                return
            writer.write(netproto.dumps(reply))
            await writer.drain()
            if self.on_report and notify:
                try:
                    self.on_report(msg)
                except Exception:
                    pass
        except Exception as e:
            # 连回包都没发出去的异常必须留痕（原来这里是裸 pass，现场无从查起）
            diaglog.log("conn_error", "ip=%s err=%r" % (ip, e))
        finally:
            try:
                writer.close()
            except Exception:
                pass

    # ---------------- 内容版本（5.10） ----------------
    def content_version(self) -> str:
        """本堂课钉住的题库版本。算不出来就返回空串（界面按"未知"显示）。"""
        fn = self.content_version_fn
        if fn is None:
            return ""
        try:
            return str(fn() or "")
        except Exception:            # noqa: BLE001  取版本失败不能影响学生轮询
            return ""

    def _note_cver(self, msg) -> None:
        """记下这台学生机开机时同步到的版本（内存，不写库）。

        键用「班级\\0姓名」：机房两个班同名学生的概率不低，只按姓名记会让
        A 班的旧版本记到 B 班同名同学头上，看板就标错人了。
        """
        student = str(msg.get("student") or "").strip()
        if not student:
            return
        ver = str(msg.get("content_version") or "").strip()
        if not ver:
            return
        key = "%s\u0000%s" % (str(msg.get("klass") or "").strip(), student)
        got = self._cver.get(key)
        if got and got[0] == ver:
            return
        self._cver[key] = (ver, time.time())

    def content_versions(self) -> dict:
        """看板数据：谁跟教师端同版本、谁是旧版本、谁还没报（更老的学生端）。"""
        exp = self.content_version()
        items = []
        mismatch = 0
        unknown = 0
        for key, (ver, ts) in sorted(self._cver.items()):
            klass, _, student = key.partition("\u0000")
            if not exp:
                state = "unknown"
            elif ver == exp:
                state = "ok"
            else:
                state = "old"
                mismatch += 1
            if state == "unknown":
                unknown += 1
            items.append({"klass": klass, "student": student, "version": ver,
                          "state": state, "at": int(ts)})
        return {"expected": exp, "items": items, "mismatch": mismatch,
                "unknown": unknown, "synced": len(items) - mismatch - unknown,
                "pinned": bool(exp)}

    # ---------------- 教室呼叫 ----------------
    async def _poll_reply(self, msg, ip=""):
        """学生端轮询：把发给它的呼叫取出来，并把它的求助状态回给它。

        ★ 老师发的呼叫在**取走时**才标 seen（见 db.take_calls），所以这里不必
          关心学生端有没有收到 —— 收到就是收到，没收到下一轮还会再来取。
        """
        klass = msg.get("klass") or ""
        student = msg.get("student") or ""
        # ★ 5.8.6：轮询也要认人。
        #   上报（db.add）把成绩和星记在「上课班级 + 名单姓名」名下，这里原来
        #   拿学生自报的班级名/姓名原样去查 —— 两边差一个字（"99" 与 "99班"、
        #   姓名末尾多个空格）整条链路就断了：学生端 0 星、图鉴空、券用不了，
        #   而老师那边一切正常。认人规则见 db.poll_identity（只读，不改数据）。
        #   · 教师机本机（回环）演示态不认：本机 IP 末段是 1，硬认会被当成 1 号机。
        #   · 认人失败不能拖垮轮询，出错就按原值查。
        if student and ip not in ("127.0.0.1", "::1", "::ffff:127.0.0.1"):
            try:
                k2, s2, _how = await asyncio.to_thread(
                    self.db.poll_identity, klass, student, ip)
                if s2:
                    klass, student = k2, s2
                if _how != "as-is":
                    diaglog.log("poll_identity", "ip=%s %r→%r how=%s" %
                                (ip, msg.get("student"), student, _how))
            except Exception:  # noqa: BLE001
                pass
        # 老师下发的题目：**按人判断**这位同学是不是都做满分了 ——
        # 满分了就不再下发给它（学生端题目栏恢复成普通样子），
        # 没做完的继续只显示这批题。
        # ★ 4.2.3 两个新口径：
        #   · **按班分发**：下发给初二(3)班的题，别的班轮询拿不到 ——
        #     以前 klass 存而不用，A 班下发 B 班也被"锁题"。
        #   · **全班做完自动结束**：这位同学刚好做完时顺带查一下全班 ——
        #     在机房里的人（轮询会刷 last_seen）全都做满 → 清掉 assign 表，
        #     老师顶栏的"下发中"胶囊下一轮 5 秒刷新就消失。
        assign = None
        auto_cleared = False
        try:
            a = await asyncio.to_thread(self.db.assign_get)
            if a and student and (not a.get("klass") or not klass
                                  or a["klass"] == klass):
                # ★ 5.1.3：这里的 since 是**本堂开始时间**（不是下发时刻）——
                #   用于把"下发前就做满分"的题也算进本轮完成。用下发时刻的话，
                #   那批记录 ts < 下发时刻，正好被排除掉，等于没修。
                since_lesson = await asyncio.to_thread(self._lesson_since)
                done, total = await asyncio.to_thread(
                    self.db.assign_progress, klass, student, a["ids"],
                    since_lesson, a.get("base_id") or 0)
                if total and done < total:
                    # ★ 5.1.1 计时：把截止时刻一起带给学生端（学生端只渲染，不自己算时长）
                    assign = {"ids": a["ids"], "ts": a["ts"],
                              "done": done, "total": total,
                              "duration_sec": int(a.get("duration_sec") or 0),
                              "deadline_ts": float(a.get("deadline_ts") or 0),
                              "auto_sec": int(a.get("auto_sec") or 0),
                              "on_expire": a.get("on_expire") or "none"}
                elif total and done >= total:
                    # ★ 4.3.1 这位满分收尾 → 立刻落库（幂等）。
                    #   必须在 assign 被清掉**之前**记，否则题号没了就再也
                    #   算不出谁完成过，教师端完成态和学生端积分都会丢。
                    await asyncio.to_thread(
                        self.db.mark_assign_done,
                        a["ts"], klass, student, done, total)
                    # 这位做完了 → 顺手查全班（查库成本低，只有做完的人触发）
                    n_act, n_done = await asyncio.to_thread(
                        self.db.assign_class_progress,
                        a.get("klass") or "", a["ids"], since_lesson,
                        a.get("base_id") or 0, a.get("ts") or 0)
                    # ★ 5.1.3 闸门：本轮还没有任何新成绩时不许自动清 ——
                    #   否则"全班课前就已满分"的班一下发就自己消失，老师会以为没发出去。
                    fresh = await asyncio.to_thread(
                        self.db.has_reports_after, a.get("base_id") or 0)
                    if fresh and n_act > 0 and n_done >= n_act:
                        # 最后做完的人可能还没轮到下一次轮询：按 reports
                        # 全量补一次完成名单，再清下发。
                        await asyncio.to_thread(
                            self.db.mark_round_completions,
                            a["ts"], a["ids"], since_lesson,
                            a.get("klass") or None, a.get("base_id") or 0)
                        await asyncio.to_thread(self.db.assign_clear)
                        auto_cleared = True
        except Exception:
            assign = None
        if auto_cleared and self.on_report:
            # 推一下教师端：顶栏胶囊别等 5 秒轮询，立刻消失
            try:
                self.on_report({"type": "assign_autoclear"})
            except Exception:
                pass
        calls = await asyncio.to_thread(self.db.take_calls, klass, student)
        help_state = await asyncio.to_thread(self.db.help_state, klass, student)
        ban_help = await asyncio.to_thread(self.db.ban_help)

        # 小组竞赛（课堂可选功能）：**每次轮询都回**，学生端据此显示/收起右栏。
        # 关闭时只回 {"on": false}，学生端连组信息都不需要拿。
        race = {"on": False}
        try:
            if await asyncio.to_thread(self.db.group_race):
                race = await asyncio.to_thread(self.db.group_panel, klass, student)
                if not isinstance(race, dict):
                    race = {"on": True, "group": None, "wrongs": [], "more": 0}
                race["on"] = True
        except Exception:
            race = {"on": False}

        # ★ 4.3.1 本堂积分：每次轮询都回，学生端状态栏常驻「★ N 轮全对」。
        #   下课归档后积分表清空，下一次上课自动从 0 开始。
        try:
            points = await asyncio.to_thread(self.db.points_of, klass, student)
        except Exception:
            points = 0

        # ★ 5.3.1 宠物：钱包 / 图鉴 / 配置 / 全班祝贺都搭这趟轮询，不新增端口。
        pet_data, celebrations = {}, []
        try:
            pet_data = {
                "wallet": await asyncio.to_thread(
                    self.db.pet_wallet, klass, student),
                "owned": await asyncio.to_thread(
                    self.db.pet_owned, klass, student),
                "config": await asyncio.to_thread(self.db.pet_config),
                "access": await asyncio.to_thread(self.db.pet_access_state),
            }
            celebrations = await asyncio.to_thread(
                self.db.pet_recent_celebrations, klass,
                msg.get("pet_after") or 0)
        except Exception:
            pass

        # ★ 5.8.7：任务结算走轮询这一趟。
        #   · 先兜底"到点还没结算"的（老师设了限时，学生没全对也不会漏）；
        #   · 再把本人还没播报的结算结果取走一次 —— 取即置 seen，
        #     学生端断线重连不会重复弹，离线时也会留着回来补播。
        settles = []
        try:
            await asyncio.to_thread(self.db.task_settle_due, klass, student)
            settles = await asyncio.to_thread(
                self.db.task_settle_take, klass, student)
        except Exception as e:  # noqa: BLE001
            diaglog.log("task_settle_error", "%r" % (e,))

        # ★ 5.1.1：带上教师机的当前时间 —— 学生端用它算时钟偏移，
        #   倒计时才对得上（机房机器各自时钟不准，不能用各自的本机时间）。
        return {"type": "poll_ack", "magic": netproto.MAGIC,
                "calls": calls, "help": help_state, "assign": assign,
                "ban_help": ban_help, "race": race, "points": points,
                "pet": pet_data, "pet_celebrations": celebrations,
                # ★ 5.8.7：本轮任务结算播报（完成彩蛋 / 截止结算）
                "task_settle": settles,
                # ★ 5.10：重新下发内容版本 —— 开机整包同步后，教师端要能告诉学生
                #   "我这份是哪个版本"，学生端拿它和本地版本比对，看板据此列出不一致的机号。
                #   5.4.0 删掉这个字段是因为当时整包链路下线了；现在只服务开机同步，成本是
                #   一次字符串拷贝（version_cached 是 O(1) 内存读），不再扫目录。
                "content_version": self.content_version(),
                "server_now": time.time(),
                # P0-3：每轮轮询换一张新票据，学生端据此给后续报文签名
                "session": auth_session.issue_session(
                    self.auth_secret, klass, student, ip)}

    async def _on_help(self, msg, ip):
        """学生端「求指教」/ 撤回。"""
        klass = msg.get("klass") or ""
        student = msg.get("student") or ""
        if not student:
            return
        if msg.get("on"):
            # 老师开了「禁止请教」：学生端的求指教不生效，直接忽略
            if await asyncio.to_thread(self.db.ban_help):
                return
            # 已经在求助中就不重复插一条：学生端双击、重发、断线重连都会重发
            # 这条消息，不判重会让教师端列表上叠出一串同样的"求指教"。
            cur = await asyncio.to_thread(self.db.help_state, klass, student)
            if cur != "open":
                await asyncio.to_thread(
                    self.db.add_call, klass, student, msg.get("host") or "",
                    netproto.CALL_HELP, (msg.get("text") or "").strip(),
                    qid=(msg.get("qid") or "").strip(),
                    src="student", state="open")
        else:
            await asyncio.to_thread(self.db.close_help, klass, student, "cancel")

    def _lesson_since(self) -> int:
        """本堂开始时间（没上课就退回 0，等于不限时间）。"""
        try:
            s = self.db.session() or {}
            return int(float(s.get("started_at") or 0))
        except Exception:
            return 0

    def _feature_state_for(self, klass, student):
        """5.6.0 学生端只读数据：任务(带本人进度) / 商店 / 羁绊(带激活态)。

        教师机算好一切，学生端只做展示；任一块失败不影响其它块
        （返回空列表而不是整体报错，避免一个功能坏掉拖垮整个宠物面板）。
        """
        out = {"ok": True, "tasks": [], "shop": [], "bonds": [], "pending": []}
        try:
            tasks = self.db.task_list(klass, True).get("items", [])
            prog = {p["taskId"]: p for p in
                    self.db.task_progress(klass).get("items", [])
                    if p.get("student") == student}
            for t in tasks:
                p = prog.get(t.get("taskId")) or {}
                out["tasks"].append({
                    "taskId": t.get("taskId"), "name": t.get("name"),
                    "template": t.get("template"), "target": t.get("target"),
                    "reward": t.get("reward"),
                    "progress": p.get("progress", 0),
                    "claimed": bool(p.get("claimed")),
                    "achievedAt": p.get("achievedAt", 0),
                    "done": bool(p.get("done")),
                    # ★ 5.8.7：结算按"全对题数 / 本轮题数"给，学生端要知道总数与截止
                    "total": t.get("target"),
                    "deadlineTs": t.get("deadlineTs", 0),
                })
        except Exception as e:  # noqa: BLE001
            diaglog.log("feature_tasks_error", "%r" % (e,))
        try:
            out["shop"] = self.db.shop_list(True, klass, student).get("items", [])
        except Exception as e:  # noqa: BLE001
            diaglog.log("feature_shop_error", "%r" % (e,))
        try:
            # ★ 5.8.1：已兑换未使用的清单，学生端「我的兑换」区据此显示
            out["pending"] = self.db.shop_pending(klass, student).get("items", [])
        except Exception as e:  # noqa: BLE001
            diaglog.log("feature_pending_error", "%r" % (e,))
        try:
            rules = self.db.bond_list(True).get("items", [])
            eff = self.db.bond_effective(klass, student) or {}
            active_ids = {a.get("bondId") for a in (eff.get("active") or [])}
            # ★ 5.8.8：把"已收集几只 / 需要几只"算在教师机。
            #   以前只回 active 布尔值，学生端遇到「任意 3 只闪光」这种
            #   稀有度条件时凑不出 3 个格子，永远显示 0/3 —— 明明已经生效，
            #   面板上却写"还差 3 只"，学生以为坏了。
            owned_ids = {str(r[0]) for r in self.db.q.execute(
                "SELECT pet_id FROM pet_owned WHERE klass=? AND student=?",
                (klass, student)).fetchall()}
            from src.pet_catalog import rarity_of as _rarity_of
            for b in rules:
                req = b.get("requirement") or {}
                want = [str(x) for x in (req.get("pets") or [])]
                rar = str(req.get("rarity") or "")
                need = max(1, int(req.get("count") or 1))
                if want:
                    need_n = len(want)
                    got = sum(1 for pid in want if pid in owned_ids)
                    slots = [{"petId": pid, "owned": pid in owned_ids,
                              "rarity": _rarity_of(pid)} for pid in want]
                elif rar:
                    need_n = need
                    shine_have = [pid for pid in owned_ids
                                  if _rarity_of(pid) == rar]
                    got = min(need_n, len(shine_have))
                    slots = [{"petId": "", "owned": i < got, "rarity": rar,
                              "anyShine": rar == "shine"} for i in range(need_n)]
                else:
                    need_n, got, slots = 0, 0, []
                out["bonds"].append({
                    "bondId": b.get("bondId"), "name": b.get("name"),
                    "requirement": req,
                    "effect": b.get("effect"),
                    "active": b.get("bondId") in active_ids,
                    "ownedCount": got, "requiredCount": need_n,
                    "pets": slots,
                })
        except Exception as e:  # noqa: BLE001
            diaglog.log("feature_bond_error", "%r" % (e,))
        return out

    async def _on_pet_op(self, msg, ip):
        """5.3.1 学生端宠物操作（TCP 小信令，不新增端口）。"""
        klass = str(msg.get("klass") or "").strip()
        student = str(msg.get("student") or "").strip()
        action = str(msg.get("action") or "").strip()
        try:
            klass, student = self.db.canonical_student(klass, student, ip)
        except Exception:
            pass
        if not student:
            return {"type": "pet_ack", "magic": netproto.MAGIC,
                    "result": {"ok": False, "error": "EMPTY"}}
        # ★ P0-3：canonical_student 在名单没座位时会回退到客户端自报姓名，
        #   原来这等于"报谁的名字就能动谁的钱包"。票据里的身份是教师端签发时
        #   确认过的，canonical 改写后必须仍是同一个人，否则拒绝。
        ticket = auth_session.parse_ticket(
            self.auth_secret, str(msg.get("ticket") or ""))
        if ticket and str(ticket.get("s") or "") != student:
            self.stats["auth_reject"] += 1
            diaglog.log("pet_identity_reject",
                        "ip=%s ticket=%s canonical=%s action=%s" %
                        (ip, ticket.get("s"), student, action))
            return {"type": "pet_ack", "magic": netproto.MAGIC,
                    "result": {"ok": False, "error": "FORBIDDEN"}}
        # 5.8.4：权限只剩一个开关。服务端强制校验，学生端拦截只是体验优化，
        # 绕过 UI 直连 19100 也动不了钱包。时段/单项操作已下线，不再逐项判定。
        access = await asyncio.to_thread(self.db.pet_access_state)
        if access.get("locked"):
            return {"type": "pet_ack", "magic": netproto.MAGIC,
                    "result": {"ok": False, "error": "LOCKED",
                               "reason": access.get("reason") or "功能未解禁，请在老师指导下使用"}}
        try:
            seat_no, _src = await asyncio.to_thread(
                self.db.seat_of_student, klass, student, ip)
        except Exception:
            seat_no = None
        seat_no = int(seat_no or 0)
        try:
            if action == "draw":
                # ★ 5.8.4 修复（S9）：带 reqId 的抽奖是幂等的 —— 学生端一次点击
                #   超时重发不会再扣一次星（教师机锁竞争下 2 秒超时很常见）。
                result = await asyncio.to_thread(
                    self.db.pet_draw, klass, student,
                    str(msg.get("pay") or "stars"),
                    str(msg.get("reqId") or ""))
            elif action == "open_egg":
                result = await asyncio.to_thread(
                    self.db.pet_open_egg, klass, student, seat_no)
            elif action == "train":
                result = await asyncio.to_thread(
                    self.db.pet_train, klass, student,
                    str(msg.get("petId") or ""),
                    str(msg.get("mode") or "specific"),
                    str(msg.get("attr") or "attr_int"))
            elif action == "upgrade":
                result = await asyncio.to_thread(
                    self.db.pet_upgrade, klass, student,
                    str(msg.get("petId") or ""),
                    str(msg.get("mode") or "sure"), seat_no)
            elif action == "equip":
                result = await asyncio.to_thread(
                    self.db.pet_equip, klass, student,
                    str(msg.get("petId") or ""))
            elif action == "inherit":
                result = await asyncio.to_thread(
                    self.db.pet_inherit, klass, student,
                    str(msg.get("fromPetId") or ""),
                    str(msg.get("toPetId") or ""))
            elif action == "claim_task":
                # ★ 5.6.0 课堂任务领奖（幂等：重复领取返回 duplicate，不重复发）
                result = await asyncio.to_thread(
                    self.db.task_claim, klass, student,
                    str(msg.get("taskId") or ""))
            elif action == "buy":
                # ★ 5.6.0 碎片商店兑换（价格/库存/限购校验都在数据层一把锁内）
                #   5.8.1 起只扣碎片+生成待用兑换，不直接发货
                result = await asyncio.to_thread(
                    self.db.shop_buy, klass, student,
                    str(msg.get("sku") or msg.get("itemId") or ""),
                    str(msg.get("reqId") or ""))
            elif action == "shop_use":
                # ★ 5.8.1：「我的兑换」里点使用才真正到账，重复点只发一次
                result = await asyncio.to_thread(
                    self.db.shop_use, klass, student,
                    msg.get("purchaseId") or msg.get("id") or 0)
            elif action == "feature_state":
                # ★ 5.6.0 学生端只读三块：任务（含本人进度）、商店、羁绊（含激活态）
                result = await asyncio.to_thread(
                    self._feature_state_for, klass, student)
            else:
                result = {"ok": False, "error": "BAD_ACTION"}
        except Exception as exc:
            result = {"ok": False, "error": "SERVER", "message": str(exc)}
        celeb = result.get("celebrate") if isinstance(result, dict) else None
        if celeb:
            try:
                kevents.emit({"type": "pet_celebrate", "changed": ["pet"],
                              "data": celeb, "klass": klass, "student": student})
            except Exception:
                pass
        if isinstance(result, dict) and result.get("ok"):
            try:
                kevents.emit({"type": "pet_balance", "changed": ["pet"],
                              "klass": klass, "student": student})
            except Exception:
                pass
        pet_data = {}
        try:
            pet_data = {
                "wallet": await asyncio.to_thread(
                    self.db.pet_wallet, klass, student),
                "owned": await asyncio.to_thread(self.db.pet_owned, klass, student),
                "config": await asyncio.to_thread(self.db.pet_config),
                "access": await asyncio.to_thread(self.db.pet_access_state),
            }
        except Exception:
            pass
        return {"type": "pet_ack", "magic": netproto.MAGIC,
                "result": result, "pet": pet_data}

    async def _on_call_ack(self, msg):
        """学生端对老师呼叫的回执：done=False 表示"知道了"，True 表示"已完成"。

        只认**发给这个学生自己**的呼叫：教室里谁都能连教师端，不能让学生 A
        随手把发给学生 B 的呼叫标成"已完成"（老师会以为他已经答了）。
        """
        cid = msg.get("id")
        if not cid:
            return
        owner = await asyncio.to_thread(self.db.call_owner, cid)
        if owner is None:
            return
        if owner != (msg.get("klass") or "", msg.get("student") or ""):
            return
        await asyncio.to_thread(self.db.set_call_state, cid,
                                "done" if msg.get("done") else "seen")


class _DiscoverProtocol(asyncio.DatagramProtocol):
    """UDP 广播探测应答：收到 discover 就回一句"我在这里 + 端口"。"""

    def __init__(self, server):
        self.server = server

    def datagram_received(self, data, addr):
        try:
            msg = netproto.loads(data)
            if not isinstance(msg, dict):
                return
            if msg.get("magic") != netproto.MAGIC or msg.get("type") != "discover":
                return
            self.server.stats["discover"] += 1
            self.server._udp_sock.sendto(netproto.dumps(
                {"type": "here", "magic": netproto.MAGIC,
                 "port": self.server.port, "name": self.server.name}), addr)
        except Exception:
            pass
