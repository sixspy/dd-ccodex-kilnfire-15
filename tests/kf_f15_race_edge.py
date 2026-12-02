"""kilnfire-15 争用失败测：两路抢「货位成品联写互斥」。

现网病灶：写口不验锁，无锁双成。
裁定：占位键「货位成品联写互斥」；落败方只记联写争用痕，
正式货位与窑次成品边禁写。
"""
from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor

JOINT_LOCK_KEY = "货位成品联写互斥"


def test_unlocked_double_put_both_rejected(kf):
    """并发双请求皆不持互斥：须双双落败，零脏增，只留争用痕。"""
    h = kf.login()
    lot_id = kf.make_aligned_lot(h)
    puts0 = kf.count("warehouse_puts")
    body = {"inspect_lot_id": lot_id, "bay_code": "W-A2", "qty": 4}

    with ThreadPoolExecutor(max_workers=2) as pool:
        rs = list(
            pool.map(
                lambda _: kf.client.post("/api/warehouse/puts", headers=h, json=body),
                range(2),
            )
        )

    assert all(r.status_code == 409 for r in rs), "无锁双成：写口未钉「货位成品联写互斥」"
    assert kf.count("warehouse_puts") == puts0, "落败方竟写正式货位"
    assert (kf.count("firing_goods_edges") or 0) == 0, "落败方竟写正式成品边"
    lost = kf.sql(
        "SELECT * FROM contention_traces WHERE lock_key=? AND result='lost'",
        (JOINT_LOCK_KEY,),
    )
    assert len(lost) >= 2, "落败方须只记联写争用痕"


def test_loser_only_leaves_contention_trace(kf):
    """互斥在他人手：落败方 409 + 一条争用痕，正式两侧禁写；持锁方双写齐落。"""
    chief = kf.login("chief")
    firer = kf.login("firer")
    lot_id = kf.make_aligned_lot(chief)
    assert kf.acquire(firer).status_code == 200  # firer 持「货位成品联写互斥」
    puts0 = kf.count("warehouse_puts")

    r = kf.client.post(
        "/api/warehouse/puts",
        headers=chief,
        json={"inspect_lot_id": lot_id, "bay_code": "W-A2", "qty": 3},
    )
    assert r.status_code == 409, "未持互斥却写正式：落败方禁写被破"
    assert kf.count("warehouse_puts") == puts0, "落败方竟写正式货位"
    assert (kf.count("firing_goods_edges") or 0) == 0, "落败方竟写正式成品边"
    lost = kf.sql(
        "SELECT * FROM contention_traces WHERE lock_key=? AND actor='chief' AND result='lost'",
        (JOINT_LOCK_KEY,),
    )
    assert len(lost) == 1, "落败方须只记一条联写争用痕"

    ok = kf.client.post(
        "/api/warehouse/puts",
        headers=firer,
        json={"inspect_lot_id": lot_id, "bay_code": "W-A2", "qty": 3},
    )
    assert ok.status_code == 200, ok.text
    assert kf.count("warehouse_puts") == puts0 + 1
    assert kf.count("firing_goods_edges") == 1, "持锁方联写须货位与成品边齐落"


def test_concurrent_holder_loser_single_winner(kf):
    """并发双请求一持锁一空手：恰一成一败，与调度先后无关。"""
    chief = kf.login("chief")
    firer = kf.login("firer")
    lot_id = kf.make_aligned_lot(chief)
    assert kf.acquire(chief).status_code == 200  # chief 持互斥
    body = {"inspect_lot_id": lot_id, "bay_code": "W-A2", "qty": 3}

    with ThreadPoolExecutor(max_workers=2) as pool:
        futs = [
            pool.submit(kf.client.post, "/api/warehouse/puts", headers=chief, json=body),
            pool.submit(kf.client.post, "/api/warehouse/puts", headers=firer, json=body),
        ]
        codes = sorted(f.result().status_code for f in futs)

    assert codes == [200, 409], "持锁方独写，落败方只记痕"
    assert kf.count("warehouse_puts") == 1
    assert kf.count("firing_goods_edges") == 1
