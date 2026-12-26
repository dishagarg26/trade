"""Tags Management API with trade usage counts & P&L attribution."""
from __future__ import annotations

from collections import defaultdict
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from app.core.database import get_db
from app.core.deps import get_current_user
from app.models.entities import Tag, Trade, TradeTag, User

router = APIRouter(prefix="/tags", tags=["Tags"])


class TagCreate(BaseModel):
    name: str = Field(min_length=1, max_length=64)
    category: str = "setup"
    color: str = "#6366F1"
    description: str = ""


class TagUpdate(BaseModel):
    name: Optional[str] = None
    category: Optional[str] = None
    color: Optional[str] = None
    description: Optional[str] = None


@router.get("")
def list_tags(user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    tags = db.query(Tag).filter(Tag.user_id == user.id).order_by(Tag.category, Tag.name).all()
    links = (
        db.query(TradeTag, Trade)
        .join(Trade, Trade.id == TradeTag.trade_id)
        .filter(Trade.user_id == user.id)
        .all()
    )
    stats: dict[str, dict] = defaultdict(lambda: {"trades": 0, "wins": 0, "net_pnl": 0.0})
    for tl, t in links:
        stats[tl.tag_id]["trades"] += 1
        if t.status in ("closed", "partial"):
            pnl = float(t.net_pnl)
            stats[tl.tag_id]["net_pnl"] += pnl
            if pnl > 0.01:
                stats[tl.tag_id]["wins"] += 1

    return [
        {
            "id": tg.id,
            "name": tg.name,
            "category": tg.category,
            "color": tg.color,
            "description": tg.description,
            "trade_count": stats[tg.id]["trades"],
            "win_rate": round(stats[tg.id]["wins"] / stats[tg.id]["trades"] * 100, 1) if stats[tg.id]["trades"] else 0.0,
            "net_pnl": round(stats[tg.id]["net_pnl"], 2),
        }
        for tg in tags
    ]


@router.post("", status_code=status.HTTP_201_CREATED)
def create_tag(payload: TagCreate, user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    exists = db.query(Tag).filter(Tag.user_id == user.id, Tag.name == payload.name.strip()).first()
    if exists:
        raise HTTPException(status_code=400, detail="Tag with this name already exists.")
    tg = Tag(user_id=user.id, name=payload.name.strip(), category=payload.category, color=payload.color, description=payload.description)
    db.add(tg)
    db.commit()
    db.refresh(tg)
    return {"id": tg.id, "name": tg.name, "category": tg.category, "color": tg.color, "description": tg.description, "trade_count": 0, "win_rate": 0.0, "net_pnl": 0.0}


@router.patch("/{tag_id}")
def update_tag(tag_id: str, payload: TagUpdate, user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    tg = db.query(Tag).filter(Tag.id == tag_id, Tag.user_id == user.id).first()
    if not tg:
        raise HTTPException(status_code=404, detail="Tag not found.")
    for k, v in payload.model_dump(exclude_unset=True).items():
        setattr(tg, k, v)
    db.commit()
    return {"id": tg.id, "name": tg.name, "category": tg.category, "color": tg.color, "description": tg.description}


@router.delete("/{tag_id}")
def delete_tag(tag_id: str, user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    tg = db.query(Tag).filter(Tag.id == tag_id, Tag.user_id == user.id).first()
    if not tg:
        raise HTTPException(status_code=404, detail="Tag not found.")
    db.delete(tg)
    db.commit()
    return {"ok": True}
