"""kilnfire-15 失败测乙：货位仓页缺边假绿。

夹具「货位占用已落窑次成品边为空」复现事故后，
货位仓总览与货位仓页必须把缺边映成账实分裂，禁止齐套入仓假绿。
"""
from __future__ import annotations

from pathlib import Path

WAREHOUSE_PAGE = Path(__file__).resolve().parents[1] / "frontend" / "js" / "views" / "warehouse_bay.js"


def test_overview_exposes_split_put(kf):
    """总览须把缺边占用行浮出水面，不得映成齐套假绿。"""
    h = kf.login()
    kf.plant_split_put(h)  # 事故复现：货位占用已落，窑次成品边为空

    res = kf.client.get("/api/warehouse", headers=h)
    assert res.status_code == 200, res.text
    body = res.json()

    assert body.get("edge_missing", 0) >= 1, "缺边未浮出水面：总览把账实分裂映成齐套假绿"
    bad = [p for p in body["puts"] if not p.get("edge_ok")]
    assert len(bad) == 1, "缺边占用行须逐笔标出"
    assert bad[0]["qty"] == 7
    assert bad[0]["bay_code"] == "W-A2"


def test_warehouse_page_renders_split_honestly(kf):
    """货位仓页须消费边状态并把缺边标红，禁止只摆仓数字充齐套。"""
    src = WAREHOUSE_PAGE.read_text(encoding="utf-8")
    assert "edge_ok" in src, "货位仓页未消费成品边状态"
    assert "缺边" in src, "货位仓页缺边未标红，仍在假绿"
