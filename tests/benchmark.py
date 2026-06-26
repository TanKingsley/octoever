"""
NL2SQL 性能压测脚本。
用法: python tests/benchmark.py
"""

import asyncio
import time
import statistics
import sys
sys.path.insert(0, 'src')

import httpx

BASE = "http://127.0.0.1:8000"
TOKEN = None

async def get_token():
    global TOKEN
    if TOKEN:
        return TOKEN
    async with httpx.AsyncClient(timeout=10) as c:
        for attempt in range(3):
            try:
                r = await c.post(f"{BASE}/api/v1/auth/login", json={"username":"admin","password":"admin123"})
                data = r.json()
                if "token" in data:
                    TOKEN = data["token"]
                    return TOKEN
            except Exception:
                await asyncio.sleep(1)
    raise RuntimeError("无法获取登录 Token，服务是否正常?")

async def bench(name: str, func, n: int = 10):
    """运行 n 次并报告统计。"""
    times = []
    errors = 0
    for i in range(n):
        t0 = time.perf_counter()
        try:
            await func()
            times.append(time.perf_counter() - t0)
        except Exception as e:
            errors += 1
            times.append(time.perf_counter() - t0)
    if not times:
        return
    times.sort()
    avg = statistics.mean(times)
    p50 = times[len(times)//2]
    p95 = times[int(len(times)*0.95)]
    print(f"  {name:30s}  avg={avg*1000:5.0f}ms  p50={p50*1000:5.0f}ms  p95={p95*1000:5.0f}ms  err={errors}/{n}")

async def main():
    print("=" * 70)
    print("NL2SQL 性能压测")
    print("=" * 70)

    # 等待服务就绪
    print("等待服务就绪...")
    for i in range(10):
        try:
            async with httpx.AsyncClient(timeout=5) as c:
                r = await c.get(f"{BASE}/api/v1/health")
                if r.status_code == 200:
                    print(f"  ✅ 服务就绪 (尝试 {i+1})")
                    break
        except Exception:
            pass
        await asyncio.sleep(2)
    else:
        print("  ❌ 服务无法连接，请确认 ./run.sh 已启动")
        return

    token = await get_token()
    headers = {"Authorization": f"Bearer {token}"}

    async with httpx.AsyncClient(timeout=30) as client:

        # 1. 健康检查
        async def health():
            r = await client.get(f"{BASE}/api/v1/health")
            r.raise_for_status()

        # 2. Schema
        async def schema():
            r = await client.get(f"{BASE}/api/v1/schema", headers=headers)
            r.raise_for_status()

        # 3. 管理配置
        async def admin_config():
            r = await client.get(f"{BASE}/api/v1/admin/config", headers=headers)
            r.raise_for_status()

        # 4. 历史列表
        async def history():
            r = await client.get(f"{BASE}/api/v1/history?limit=20", headers=headers)
            r.raise_for_status()

        # 5. 简单查询(不执行)
        async def simple_query():
            r = await client.post(f"{BASE}/api/v1/query", json={
                "question": "查询所有数据", "execute": False, "dialect": "SQL"
            }, headers=headers)
            r.raise_for_status()

        print("\n--- 基准测试 (各 10 次) ---")
        await bench("GET /health", health, 10)
        await bench("GET /schema", schema, 10)
        await bench("GET /admin/config", admin_config, 10)
        await bench("GET /history", history, 10)

        print("\n--- 查询测试 (各 3 次，含 LLM) ---")
        await bench("POST /query (不执行)", simple_query, 3)

        # 并发测试
        print("\n--- 并发测试 (10 并发 × 3 轮) ---")
        for label, fn in [("health", health), ("schema", schema), ("history", history)]:
            t0 = time.perf_counter()
            tasks = [fn() for _ in range(10)]
            results = await asyncio.gather(*tasks, return_exceptions=True)
            elapsed = time.perf_counter() - t0
            ok = sum(1 for r in results if not isinstance(r, Exception))
            print(f"  {label:20s}  10并发 {elapsed*1000:5.0f}ms  成功={ok}/10")

    print("\n✅ 压测完成")

asyncio.run(main())
