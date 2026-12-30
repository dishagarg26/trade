"""Rich-text Notebook API with folders/subfolders, search, templates & entity links."""
from __future__ import annotations

from datetime import date
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException, Query, status
from pydantic import BaseModel
from sqlalchemy import or_
from sqlalchemy.orm import Session

from app.core.database import get_db
from app.core.deps import get_current_user
from app.models.entities import JournalEntry, JournalTemplate, NotebookFolder, Strategy, Trade, TradingAccount, User

router = APIRouter(prefix="/notebook", tags=["Notebook"])


class FolderCreate(BaseModel):
    name: str
    parent_id: Optional[str] = None
    color: str = "#6366F1"


class FolderUpdate(BaseModel):
    name: Optional[str] = None
    parent_id: Optional[str] = None
    color: Optional[str] = None


def _ensure_no_folder_cycle(db: Session, user_id: str, folder_id: str, candidate_parent_id: Optional[str]) -> None:
    if not candidate_parent_id:
        return
    if candidate_parent_id == folder_id:
        raise HTTPException(status_code=400, detail="A folder cannot be its own parent.")
    cur_id = candidate_parent_id
    visited: set[str] = {folder_id}
    depth = 0
    while cur_id:
        if cur_id in visited:
            raise HTTPException(status_code=400, detail="Circular folder hierarchy is not allowed.")
        visited.add(cur_id)
        node = (
            db.query(NotebookFolder)
            .filter(NotebookFolder.id == cur_id, NotebookFolder.user_id == user_id)
            .first()
        )
        if not node:
            raise HTTPException(status_code=404, detail="Parent folder not found.")
        cur_id = node.parent_id
        depth += 1
        if depth > 64:
            raise HTTPException(status_code=400, detail="Folder nesting depth limit exceeded.")


class NoteCreate(BaseModel):
    title: str = "Untitled Note"
    content: str = ""
    entry_type: str = "note"
    folder_id: Optional[str] = None
    account_id: Optional[str] = None
    strategy_id: Optional[str] = None
    trade_id: Optional[str] = None
    template_id: Optional[str] = None
    entry_date: Optional[date] = None
    checklist_json: list = []
    tags_json: list = []
    is_pinned: bool = False
    is_favorite: bool = False


class NoteUpdate(BaseModel):
    title: Optional[str] = None
    content: Optional[str] = None
    entry_type: Optional[str] = None
    folder_id: Optional[str] = None
    account_id: Optional[str] = None
    strategy_id: Optional[str] = None
    trade_id: Optional[str] = None
    entry_date: Optional[date] = None
    checklist_json: Optional[list] = None
    tags_json: Optional[list] = None
    is_pinned: Optional[bool] = None
    is_favorite: Optional[bool] = None


def _serialize_note(n: JournalEntry) -> dict:
    return {
        "id": n.id,
        "folder_id": n.folder_id,
        "account_id": n.account_id,
        "strategy_id": n.strategy_id,
        "trade_id": n.trade_id,
        "template_id": n.template_id,
        "entry_type": n.entry_type,
        "entry_date": n.entry_date.isoformat() if n.entry_date else None,
        "title": n.title,
        "content": n.content,
        "pre_market_plan": n.pre_market_plan,
        "daily_goals": n.daily_goals,
        "post_market_review": n.post_market_review,
        "checklist_json": n.checklist_json or [],
        "tags_json": n.tags_json or [],
        "attachments_json": n.attachments_json or [],
        "is_pinned": n.is_pinned,
        "is_favorite": bool(getattr(n, "is_favorite", False)),
        "created_at": n.created_at.isoformat() if n.created_at else None,
        "updated_at": n.updated_at.isoformat() if n.updated_at else None,
    }


@router.get("/folders")
def list_folders(user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    rows = db.query(NotebookFolder).filter(NotebookFolder.user_id == user.id).order_by(NotebookFolder.sort_order, NotebookFolder.name).all()
    return [{"id": f.id, "parent_id": f.parent_id, "name": f.name, "color": f.color} for f in rows]


@router.post("/folders", status_code=status.HTTP_201_CREATED)
def create_folder(payload: FolderCreate, user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    if payload.parent_id:
        parent = db.query(NotebookFolder.id).filter(NotebookFolder.id == payload.parent_id, NotebookFolder.user_id == user.id).first()
        if not parent:
            raise HTTPException(status_code=404, detail="Parent folder not found.")
    folder = NotebookFolder(user_id=user.id, name=payload.name.strip(), parent_id=payload.parent_id, color=payload.color)
    db.add(folder)
    db.commit()
    db.refresh(folder)
    return {"id": folder.id, "parent_id": folder.parent_id, "name": folder.name, "color": folder.color}


@router.patch("/folders/{folder_id}")
def update_folder(folder_id: str, payload: FolderUpdate, user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    folder = db.query(NotebookFolder).filter(NotebookFolder.id == folder_id, NotebookFolder.user_id == user.id).first()
    if not folder:
        raise HTTPException(status_code=404, detail="Folder not found.")
    data = payload.model_dump(exclude_unset=True)
    if "parent_id" in data:
        new_parent = data["parent_id"] or None
        _ensure_no_folder_cycle(db, user.id, folder.id, new_parent)
        folder.parent_id = new_parent
    if "name" in data and data["name"] is not None:
        folder.name = data["name"].strip() or folder.name
    if "color" in data and data["color"] is not None:
        folder.color = data["color"]
    db.commit()
    db.refresh(folder)
    return {"id": folder.id, "parent_id": folder.parent_id, "name": folder.name, "color": folder.color}


@router.delete("/folders/{folder_id}")
def delete_folder(folder_id: str, user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    folder = db.query(NotebookFolder).filter(NotebookFolder.id == folder_id, NotebookFolder.user_id == user.id).first()
    if not folder:
        raise HTTPException(status_code=404, detail="Folder not found.")
    db.delete(folder)
    db.commit()
    return {"ok": True}


@router.get("/notes")
def list_notes(
    folder_id: Optional[str] = None,
    entry_type: Optional[str] = None,
    trade_id: Optional[str] = None,
    strategy_id: Optional[str] = None,
    favorites_only: bool = False,
    tag: Optional[str] = None,
    search: Optional[str] = None,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    q = db.query(JournalEntry).filter(JournalEntry.user_id == user.id)
    if folder_id:
        q = q.filter(JournalEntry.folder_id == folder_id)
    if entry_type:
        q = q.filter(JournalEntry.entry_type == entry_type)
    if trade_id:
        q = q.filter(JournalEntry.trade_id == trade_id)
    if strategy_id:
        q = q.filter(JournalEntry.strategy_id == strategy_id)
    if favorites_only:
        q = q.filter(JournalEntry.is_favorite.is_(True))
    if search:
        like = f"%{search.strip()}%"
        q = q.filter(or_(JournalEntry.title.ilike(like), JournalEntry.content.ilike(like), JournalEntry.lessons_learned.ilike(like)))
    rows = q.order_by(JournalEntry.is_favorite.desc(), JournalEntry.is_pinned.desc(), JournalEntry.updated_at.desc()).all()
    if tag and tag.strip():
        needle = tag.strip().lower()
        rows = [n for n in rows if any(needle == str(t).lower() for t in (n.tags_json or []))]
    return [_serialize_note(n) for n in rows]


def _verify_note_links(db: Session, user_id: str, data: dict) -> None:
    if data.get("folder_id"):
        if not db.query(NotebookFolder.id).filter(NotebookFolder.id == data["folder_id"], NotebookFolder.user_id == user_id).first():
            raise HTTPException(status_code=404, detail="Folder not found.")
    if data.get("trade_id"):
        if not db.query(Trade.id).filter(Trade.id == data["trade_id"], Trade.user_id == user_id).first():
            raise HTTPException(status_code=404, detail="Trade not found.")
    if data.get("strategy_id"):
        if not db.query(Strategy.id).filter(Strategy.id == data["strategy_id"], Strategy.user_id == user_id).first():
            raise HTTPException(status_code=404, detail="Strategy not found.")
    if data.get("account_id"):
        if not db.query(TradingAccount.id).filter(TradingAccount.id == data["account_id"], TradingAccount.user_id == user_id).first():
            raise HTTPException(status_code=404, detail="Account not found.")
    if data.get("template_id"):
        if not db.query(JournalTemplate.id).filter(JournalTemplate.id == data["template_id"], JournalTemplate.user_id == user_id).first():
            raise HTTPException(status_code=404, detail="Template not found.")


@router.post("/notes", status_code=status.HTTP_201_CREATED)
def create_note(payload: NoteCreate, user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    data = payload.model_dump()
    _verify_note_links(db, user.id, data)
    note = JournalEntry(user_id=user.id, **data)
    db.add(note)
    db.commit()
    db.refresh(note)
    return _serialize_note(note)


@router.patch("/notes/{note_id}")
def update_note(note_id: str, payload: NoteUpdate, user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    note = db.query(JournalEntry).filter(JournalEntry.id == note_id, JournalEntry.user_id == user.id).first()
    if not note:
        raise HTTPException(status_code=404, detail="Note not found.")
    data = payload.model_dump(exclude_unset=True)
    _verify_note_links(db, user.id, data)
    for k, v in data.items():
        setattr(note, k, v)
    db.commit()
    db.refresh(note)
    return _serialize_note(note)


@router.post("/notes/{note_id}/duplicate", status_code=status.HTTP_201_CREATED)
def duplicate_note(note_id: str, user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    orig = db.query(JournalEntry).filter(JournalEntry.id == note_id, JournalEntry.user_id == user.id).first()
    if not orig:
        raise HTTPException(status_code=404, detail="Note not found.")
    copy = JournalEntry(
        user_id=user.id,
        folder_id=orig.folder_id,
        account_id=orig.account_id,
        strategy_id=orig.strategy_id,
        trade_id=orig.trade_id,
        template_id=orig.template_id,
        entry_type=orig.entry_type,
        entry_date=orig.entry_date,
        title=f"{orig.title} (Copy)"[:200],
        content=orig.content,
        pre_market_plan=orig.pre_market_plan,
        daily_goals=orig.daily_goals,
        post_market_review=orig.post_market_review,
        checklist_json=list(orig.checklist_json or []),
        tags_json=list(orig.tags_json or []),
        is_pinned=False,
        is_favorite=False,
    )
    db.add(copy)
    db.commit()
    db.refresh(copy)
    return _serialize_note(copy)


@router.delete("/notes/{note_id}")
def delete_note(note_id: str, user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    note = db.query(JournalEntry).filter(JournalEntry.id == note_id, JournalEntry.user_id == user.id).first()
    if not note:
        raise HTTPException(status_code=404, detail="Note not found.")
    db.delete(note)
    db.commit()
    return {"ok": True}
