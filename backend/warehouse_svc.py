"""成品货位入仓：检选批次驱动。

kilnfire-15 能力主链「货位占用与窑次成品边同事务联写」：
- 择定甲路径（单一写口，禁双轨）：货位占用行、仓数字、窑次成品边
  在同一事务齐落；任一侧失败则整事务回滚，正式两侧零脏增。
- 并发另开一段：写口钉占位键「货位成品联写互斥」；未持锁的落败方
  只记联写争用痕，正式货位与成品边禁写。
"""
from __future__ import annotations

import sqlite3
from datetime import datetime, timezone

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field

from backend import auth, db

router = APIRouter(prefix="/api/warehouse", tags=["warehouse"])

JOINT_LOCK_KEY = "货位成品联写互斥"


class BayIn(BaseModel):
    bay_code: str
    capacity: int = Field(gt=0, le=100000)


class PutIn(BaseModel):
    inspect_lot_id: int
    bay_code: str
    qty: int = Field(gt=0)


@router.get("")
def overview(_user=Depends(auth.current_user)):
    conn = db.connect()
    try:
        puts = db.rows(
            conn,
            """
            SELECT p.*, e.id AS edge_id, e.firing_id AS edge_firing_id,
              CASE WHEN e.id IS NULL THEN 0 ELSE 1 END AS edge_ok
            FROM warehouse_puts p
            LEFT JOIN firing_goods_edges e ON e.put_id=p.id
            ORDER BY p.id DESC LIMIT 100
            """,
        )
        edge_missing = sum(1 for p in puts if not p["edge_ok"])
        return {
            "bays": db.rows(conn, "SELECT * FROM warehouse_slots ORDER BY bay_code"),
            "puts": puts,
            "edge_missing": edge_missing,
            "joint_lock_key": JOINT_LOCK_KEY,
        }
    finally:
        conn.close()


@router.post("/bays")
def create_bay(body: BayIn, user=Depends(auth.current_user)):
    conn = db.connect()
    try:
        cur = conn.execute(
            "INSERT INTO warehouse_slots(bay_code, capacity, used) VALUES (?,?,0)",
            (body.bay_code, body.capacity),
        )
        db.audit(conn, user["username"], "warehouse.bay", f"bay:{body.bay_code}", body.model_dump())
        conn.commit()
        return db.one(conn, "SELECT * FROM warehouse_slots WHERE id=?", (cur.lastrowid,))
    finally:
        conn.close()


@router.post("/puts")
def put_stock(body: PutIn, user=Depends(auth.current_user)):
    """甲路径唯一写口：货位占用与窑次成品边同事务联写。"""
    conn = db.connect()
    try:
        now = datetime.now(timezone.utc).isoformat()
        # 并发段：占位键「货位成品联写互斥」。落败方只记联写争用痕，正式两侧禁写。
        holder = db.one(conn, "SELECT * FROM lock_holders WHERE lock_key=?", (JOINT_LOCK_KEY,))
        if not holder or holder["holder"] != user["username"]:
            conn.execute(
                "INSERT INTO contention_traces(lock_key, actor, result, created_at) VALUES (?,?,?,?)",
                (JOINT_LOCK_KEY, user["username"], "lost", now),
            )
            conn.commit()
            raise HTTPException(status_code=409, detail="未持「货位成品联写互斥」，正式货位与成品边禁写")

        lot = db.one(conn, "SELECT * FROM inspect_lots WHERE id=?", (body.inspect_lot_id,))
        if not lot:
            raise HTTPException(status_code=404, detail="检选批次不存在")
        if not lot["aligned_seal"]:
            raise HTTPException(status_code=409, detail="未对齐封存的检选禁止入仓")
        bay = db.one(conn, "SELECT * FROM warehouse_slots WHERE bay_code=?", (body.bay_code,))
        if not bay:
            raise HTTPException(status_code=404, detail="货位不存在")
        if bay["used"] + body.qty > bay["capacity"]:
            raise HTTPException(status_code=409, detail="货位容量不足")

        # 联写落库：货位占用行 + 仓数字 + 窑次成品边，同事务齐落；
        # 任一侧失败则整事务回滚，正式两侧均零脏增。
        try:
            cur = conn.execute(
                "INSERT INTO warehouse_puts(inspect_lot_id, bay_code, qty, created_at) VALUES (?,?,?,?)",
                (body.inspect_lot_id, body.bay_code, body.qty, now),
            )
            put_id = cur.lastrowid
            ecur = conn.execute(
                """
                INSERT INTO firing_goods_edges(firing_id, inspect_lot_id, put_id, bay_code, qty, created_at)
                VALUES (?,?,?,?,?,?)
                """,
                (lot["firing_id"], body.inspect_lot_id, put_id, body.bay_code, body.qty, now),
            )
            edge_id = ecur.lastrowid
            conn.execute(
                "UPDATE warehouse_slots SET used=used+? WHERE bay_code=?",
                (body.qty, body.bay_code),
            )
        except sqlite3.Error as exc:
            conn.rollback()
            raise HTTPException(status_code=409, detail=f"货位成品联写失败，事务已整体回滚: {exc}") from exc

        db.audit(
            conn,
            user["username"],
            "warehouse.put",
            f"bay:{body.bay_code}",
            {**body.model_dump(), "put_id": put_id, "edge_id": edge_id, "firing_id": lot["firing_id"]},
        )
        conn.commit()
        return {"ok": True, "put_id": put_id, "edge_id": edge_id}
    finally:
        conn.close()
