"""kilnfire-15 并发双请求脚本：两路抢「货位成品联写互斥」。

用法：先起服务（uvicorn app:app --port 12640），再执行
    python scripts/kf_f15_race.py [base_url]

断言：
  1. 无锁双请求 → 双双 409，正式货位与成品边零增，只留争用痕；
  2. 一持锁一空手并发 → 恰一成一败。
"""
from __future__ import annotations

import sys
from concurrent.futures import ThreadPoolExecutor

import httpx

BASE = sys.argv[1] if len(sys.argv) > 1 else "http://127.0.0.1:12640"
JOINT_LOCK_KEY = "货位成品联写互斥"


def login(client: httpx.Client, username: str) -> dict:
    r = client.post("/api/login", json={"username": username, "password": "kiln-demo"})
    r.raise_for_status()
    return {"Authorization": f"Bearer {r.json()['token']}"}


def main() -> int:
    with httpx.Client(base_url=BASE, timeout=10) as client:
        chief = login(client, "chief")
        firer = login(client, "firer")

        # 备一笔对齐封存的检选批次（种子窑次 id=1 已封存）
        client.post("/api/locks/acquire", headers=chief, json={"lock_key": "inspect-write", "ttl_seconds": 180})
        r = client.post(
            "/api/inspect",
            headers=chief,
            json={"firing_id": 1, "grade": "优等", "qty": 10, "mode": "formal", "lock_key": "inspect-write"},
        )
        r.raise_for_status()
        lot_id = r.json()["id"]

        def put(headers: dict, qty: int) -> int:
            return client.post(
                "/api/warehouse/puts",
                headers=headers,
                json={"inspect_lot_id": lot_id, "bay_code": "W-A2", "qty": qty},
            ).status_code

        # 第一段：无锁双请求并发抢写口
        with ThreadPoolExecutor(max_workers=2) as pool:
            codes = sorted(pool.map(lambda _: put(chief, 4), range(2)))
        print(f"[无锁双请求] {codes} 期望 [409, 409]")
        if codes != [409, 409]:
            print("FAIL: 无锁双成，写口未钉互斥")
            return 1

        # 第二段：chief 持互斥，与 firer 并发双请求
        r = client.post("/api/locks/acquire", headers=chief, json={"lock_key": JOINT_LOCK_KEY, "ttl_seconds": 180})
        r.raise_for_status()
        with ThreadPoolExecutor(max_workers=2) as pool:
            futs = [pool.submit(put, chief, 3), pool.submit(put, firer, 3)]
            codes2 = sorted(f.result() for f in futs)
        print(f"[持锁对空手] {codes2} 期望 [200, 409]")
        if codes2 != [200, 409]:
            print("FAIL: 持锁方未独写")
            return 1

        locks = client.get("/api/locks", headers=chief).json()
        lost = [t for t in locks["traces"] if t["lock_key"] == JOINT_LOCK_KEY and t["result"] == "lost"]
        print(f"[争用痕] {JOINT_LOCK_KEY} lost={len(lost)}（须 ≥3）")
        if len(lost) < 3:
            print("FAIL: 落败方未只记联写争用痕")
            return 1

        wh = client.get("/api/warehouse", headers=chief).json()
        print(f"[账实] puts={len(wh['puts'])} edge_missing={wh.get('edge_missing')}")
        if wh.get("edge_missing") != 0:
            print("FAIL: 存在缺边占用行，账实分裂")
            return 1

    print("OK: 联写互斥生效，无锁双成已灭")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
