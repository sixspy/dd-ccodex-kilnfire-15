"""kilnfire-15 失败测甲：货位占用与窑次成品边同事务联写。

盯点：货位 formal 行增而窑次成品边零增 = 账实分裂（事故原型）。
甲路径裁定：同事务双写，任一侧失败则事务失败，正式两侧均零脏增。
"""
from __future__ import annotations

JOINT_LOCK_KEY = "货位成品联写互斥"


def test_formal_put_lands_edge_same_tx(kf):
    """正式入仓：货位占用行与窑次成品边必须同事务双增，缺边即账实分裂。"""
    h = kf.login()
    kf.acquire(h)  # 持「货位成品联写互斥」
    lot_id = kf.make_aligned_lot(h)
    puts0 = kf.count("warehouse_puts")

    r = kf.client.post(
        "/api/warehouse/puts",
        headers=h,
        json={"inspect_lot_id": lot_id, "bay_code": "W-A2", "qty": 5},
    )
    assert r.status_code == 200, r.text

    assert kf.count("warehouse_puts") == puts0 + 1, "货位占用行未落"
    edges_n = kf.count("firing_goods_edges")
    assert edges_n == 1, f"货位 formal 行增而窑次成品边零增（edges={edges_n}）：账实分裂"

    edge = kf.sql("SELECT * FROM firing_goods_edges")[0]
    put = kf.sql("SELECT * FROM warehouse_puts ORDER BY id DESC LIMIT 1")[0]
    assert edge["put_id"] == put["id"], "成品边未钉在当笔货位占用行上"
    assert edge["firing_id"] == 1, "成品边未挂回窑次"
    assert edge["inspect_lot_id"] == lot_id
    assert edge["qty"] == 5


def test_edge_side_failure_rolls_back_both(kf):
    """任一侧失败则事务失败：成品边一侧被掐断时，货位行与仓数字零脏增。"""
    h = kf.login()
    kf.acquire(h)
    lot_id = kf.make_aligned_lot(h)
    # 掐断成品边一侧（模拟边写失败）
    kf.sql(
        """
        CREATE TRIGGER edge_side_boom BEFORE INSERT ON firing_goods_edges
        BEGIN SELECT RAISE(ABORT, 'edge side down'); END
        """
    )
    puts0 = kf.count("warehouse_puts")
    bay_used0 = kf.sql("SELECT used FROM warehouse_slots WHERE bay_code='W-A2'")[0]["used"]

    r = kf.client.post(
        "/api/warehouse/puts",
        headers=h,
        json={"inspect_lot_id": lot_id, "bay_code": "W-A2", "qty": 5},
    )
    assert r.status_code != 200, "边侧失败不得放行"

    assert kf.count("warehouse_puts") == puts0, "边失败而货位行脏增：事务未整体回滚"
    bay_used1 = kf.sql("SELECT used FROM warehouse_slots WHERE bay_code='W-A2'")[0]["used"]
    assert bay_used1 == bay_used0, "边失败而仓数字脏增：事务未整体回滚"
    assert (kf.count("firing_goods_edges") or 0) == 0, "边失败而成品边脏增"
