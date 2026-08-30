#!/usr/bin/env python3
"""零停机发布编排演练 —— 滚动发布瞬间新旧实例共存时的安全网复现。

场景：滚动发布（≥2 worker）中旧实例排干、新实例已接流量 → 新旧短暂共存，
同一采集源可能被两个 worker 同时触发「立即抓取」。若运行守卫失效，同一源会
同时启动两次（双份任务行 / 双份落库 / 配额双扣）。

安全网（P0/P1/P2 已落地，见 docs/zero-downtime-deploy.md）：
- launch_run 跨进程单飞：分布式锁（GET_LOCK）+ crawl_runs 现有 running 行校验
  （新鲜 → 409「正在抓取中」；超期视为崩溃残留 → 标记失效放行）
- 优雅关闭：SIGINT → 置 stop events → 停调度器 → drain_inflight_runs(30) 排干在跑
- /healthz 存活探针（不查 DB）+ /api/v1/health 就绪

本脚本断言两件事：
  P1 并发触发同一源 → 恰好 1 个 2xx + 1 个 409（单飞守卫跨进程生效）
  P2 SIGINT 关掉持有在跑任务的 worker → 该任务被排干（不悬挂 running）、另一实例仍健康

用法：.venv/bin/python scripts/rollout_rehearse.py   （需本地 MySQL 可连，.env 配置就绪）
"""
import copy
import http.server
import os
import signal
import socketserver
import subprocess
import sys
import threading
import time

import httpx

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "src"))
PY = os.path.join(ROOT, ".venv", "bin", "python")

BASE_A = "http://127.0.0.1:8111"
BASE_B = "http://127.0.0.1:8112"
SLOW_PORT = 8899
ADMIN = ("admin", "@staticpw110")

ENV_EXTRA = {
    **os.environ,
    "PYTHONPATH": os.path.join(ROOT, "src"),
    # 演练源指向本地 127.0.0.1 → 仅本次演练放开内网目标（生产默认 CRAWL_ALLOW_INTERNAL_TARGETS=false 全拦）
    "CRAWL_ALLOW_INTERNAL_TARGETS": "true",
}

_procs: list[subprocess.Popen] = []
_sid: str | None = None  # 演练源 id（cleanup 删除）


def log(msg: str) -> None:
    print(f"[{time.strftime('%H:%M:%S')}] {msg}", flush=True)


def fail(msg: str) -> None:
    print("FAIL:", msg, flush=True)
    cleanup()
    sys.exit(1)


def ok(msg: str) -> None:
    print("  ok:", msg, flush=True)


# ── 本地慢速 HTTP 源（响应延迟 2s，把「在跑」窗口拉长到可观察）──
class SlowHandler(http.server.BaseHTTPRequestHandler):
    def do_GET(self):
        time.sleep(2)
        body = '<html><body><a href="/list/1">演练条目</a></body></html>'.encode()
        self.send_response(200)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *a):
        pass


def start_slow_server() -> socketserver.TCPServer:
    srv = socketserver.ThreadingTCPServer(("127.0.0.1", SLOW_PORT), SlowHandler)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    return srv


def boot_worker(port: int, tag: str) -> subprocess.Popen:
    p = subprocess.Popen(
        [PY, "-m", "octoever.main", "--host", "127.0.0.1", "--port", str(port)],
        cwd=ROOT, env=ENV_EXTRA,
        # 文件句柄须随子进程存活，不能用 with（SIM115 属误报）
        stdout=open(f"/tmp/rehearse_{tag}.log", "w"), stderr=subprocess.STDOUT, text=True)  # noqa: SIM115
    _procs.append(p)
    return p


def wait_health(base: str, timeout: float = 120) -> bool:
    t0 = time.time()
    while time.time() - t0 < timeout:
        try:
            if httpx.get(f"{base}/healthz", timeout=2).json()["status"] == "ok":
                return True
        except Exception:  # noqa: BLE001  探测期服务未就绪属常态
            time.sleep(1)
    return False


def create_source(tenant: str = "default") -> str:
    from octoever.crawl.source_store import get_crawl_source_store
    from octoever.models.base import get_meta_session
    from octoever.models.core import Tenant
    st = get_crawl_source_store()
    src = st.create(tenant, {
        "name": "演练-滚动发布源",
        "type": "list_page",
        "seeds": [f"http://127.0.0.1:{SLOW_PORT}/list"],
        "allowed_domains": ["127.0.0.1"],
        "respect_robots": False,
        "parse": {"selector": "a[href]", "content_selector": "body", "pagination": ""},
        "fetch": {"rate_per_min": 0, "timeout": 10, "retry": 0},
        "schedule": {"type": "manual"},   # 定时调度不碰它，避免演练被调度器干扰
    }, "admin")
    # 直写 approved + enabled：approve 端点会跑 auto_check 网络探测，演练不适合
    session = get_meta_session()
    try:
        row = session.query(Tenant).filter(Tenant.tenant_id == tenant).first()
        # config 是 SQLAlchemy JSON 列：读到即 dict、赋值须 dict（json.dumps 会二次编码）；
        # 且必须 deepcopy 再改——浅拷贝复用内层 list 会让 SQLAlchemy 静默不落库（source_store 同款坑）
        cfg = copy.deepcopy(row.config or {})
        for s in cfg.setdefault("crawl_sources", []):
            if s.get("id") == src["id"]:
                s["status"] = "approved"
                s["approved_by"] = "admin"
                s["approved_at"] = time.strftime("%Y-%m-%d %H:%M:%S")
                s["enabled"] = True
        row.config = cfg
        session.commit()
    finally:
        session.close()
    global _sid
    _sid = src["id"]
    log(f"演练源已建: {src['id']}")
    return src["id"]


def delete_source(sid: str, tenant: str = "default") -> None:
    from octoever.crawl.source_store import get_crawl_source_store
    try:
        get_crawl_source_store().delete(tenant, sid)
        log(f"演练源已删: {sid}")
    except Exception as e:  # noqa: BLE001  清理阶段尽力而为
        log(f"删演练源失败(忽略): {e}")


def run_status(client: httpx.Client, base: str, token: str, run_id: int) -> str:
    r = client.get(f"{base}/api/v1/crawl/tasks?source_id=&status=&time=",
                   headers={"Authorization": f"Bearer {token}"})
    rows = r.json() if isinstance(r.json(), list) else (r.json().get("items") or [])
    for row in rows:
        if int(row["id"]) == run_id:
            return row["status"]
    return "unknown"


def main() -> None:
    start_slow_server()  # daemon 线程持引用，无需存返回值
    sid = create_source()

    log("启动 worker A(8111) / B(8112)…")
    pa = boot_worker(8111, "A")
    boot_worker(8112, "B")
    if not (wait_health(BASE_A) and wait_health(BASE_B)):
        fail("worker 未就绪（healthz）— 见 /tmp/rehearse_A.log /tmp/rehearse_B.log")
    ok("两个 worker 均 /healthz 200")

    client = httpx.Client(timeout=30)
    token = httpx.post(f"{BASE_A}/api/v1/auth/login",
                       json={"username": ADMIN[0], "password": ADMIN[1]}, timeout=15).json()["token"]
    H = {"Authorization": f"Bearer {token}"}

    # ── P1：跨进程单飞 ──
    log("P1 并发触发同一源（A + B 同时）…")
    results = {}
    def fire(base: str, tag: str):
        try:
            r = client.post(f"{base}/api/v1/crawl/sources/{sid}/run", headers=H, timeout=30)
            results[tag] = (r.status_code, r.text[:80])
        except Exception as e:  # noqa: BLE001  网络异常按结果收集，断言统一判定
            results[tag] = (0, str(e))
    t1 = threading.Thread(target=fire, args=(BASE_A, "A"))
    t2 = threading.Thread(target=fire, args=(BASE_B, "B"))
    t1.start(); t2.start(); t1.join(); t2.join()
    codes = sorted(v[0] for v in results.values())
    log(f"  A→{results['A']}  B→{results['B']}")
    if codes != [200, 409]:
        fail(f"跨进程单飞守卫应 [200,409]，实际 {codes}")
    ok("并发触发：恰好 1 个 200（started）+ 1 个 409（正在抓取中）")

    # 等 P1 在跑任务收尾（慢源 2s + 余量），避免干扰 P2
    time.sleep(4)

    # ── P2：优雅关闭排干在跑 ──
    log("P2 在 worker A 上触发新任务 → 400ms 后 SIGINT A …")
    r = client.post(f"{BASE_A}/api/v1/crawl/sources/{sid}/run", headers=H, timeout=30)
    if r.status_code != 200:
        fail(f"P2 前置触发应 200，实际 {r.status_code}: {r.text[:120]}")
    run_id = int(r.json()["run_id"])
    time.sleep(0.4)
    pa.send_signal(signal.SIGINT)
    pa.wait(timeout=45)
    log(f"worker A 已退出（rc={pa.returncode}）")

    st = run_status(client, BASE_B, token, run_id)
    if st in ("running", "unknown"):
        fail(f"SIGINT 后任务应被排干（非 running），实际 status={st}（run_id={run_id}）")
    ok(f"SIGINT 排干：在跑任务 run#{run_id} 收尾为 {st}，未悬挂 running")

    if not wait_health(BASE_B, timeout=10):
        fail("worker B 在 A 关闭后应保持健康（healthz 200）")
    ok("worker B 在滚动切换后仍存活可服务")

    log("全部断言通过 ✅")


def cleanup() -> None:
    if _sid:
        delete_source(_sid)
    for p in _procs:
        try:
            p.send_signal(signal.SIGTERM)
        except Exception:  # noqa: BLE001,S110  进程可能已退出，尽力而为
            pass
    for p in _procs:
        try:
            p.wait(timeout=10)
        except Exception:  # noqa: BLE001  超时未退则强杀
            try:
                p.kill()
            except Exception:  # noqa: BLE001,S110
                pass


if __name__ == "__main__":
    try:
        main()
    finally:
        cleanup()
        log("演练清理完成")
