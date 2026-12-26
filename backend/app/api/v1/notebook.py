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
from app.models.entities import JournalEntry, NotebookFolder, User

router = APIRouter(prefix="/notebook", tags=["Notebook"])


class FolderCreate(BaseModel):
    name: str
    parent_id: Optional[str] = None
    color: str = "#6366F1"


class NoteCreate(BaseModel):
    title: str = "Untitled Note"
    content: str = ""
    entry_type: str = "note"
    folder_id: Optional[str] = None
    account_id: Optional[str] = None
    strategy_id: Optional[str] = None
    trade_id: Optional[str] = None
    entry_date: Optional[date] = None
    checklist_json: list = []
    tags_json: list = []
    is_pinned: bool = False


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


def _serialize_note(n: JournalEntry) -> dict:
    return {
        "id": n.id,
        "folder_id": n.folder_id,
        "account_id": n.account_id,
        "strategy_id": n.strategy_id,
        "trade_id": n.trade_id,
        "entry_type": n.entry_type,
        "entry_date": n.entry_date.isoformat() if n.entry_date else None,
        "title": n.title,
        "content": n.content,
        "pre_market_plan": n.pre_market_plan,
        "daily_goals": n.daily_goals,
        "post_market_review": n.post_market_review,
        "checklist_json": n.checklist_json or [],
        "tags_json": n.tags_json or [],
        "is_pinned": n.is_pinned,
        "created_at": n.created_at.isoformat() if n.created_at else None,
        "updated_at": n.updated_at.isoformat() if n.updated_at else None,
    }


@router.get("/folders")
def list_folders(user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    rows = db.query(NotebookFolder).filter(NotebookFolder.user_id == user.id).order_by(NotebookFolder.sort_order, NotebookFolder.name).all()
    return [{"id": f.id, "parent_id": f.parent_id, "name": f.name, "color": f.color} for f in rows]


@router.post("/folders", status_code=status.HTTP_201_CREATED)
def create_folder(payload: FolderCreate, user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    folder = NotebookFolder(user_id=user.id, name=payload.name.strip(), parent_id=payload.parent_id, color=payload.color)
    db.add(folder)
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
    if search:
        like = f"%{search.strip()}%"
        q = q.filter(or_(JournalEntry.title.ilike(like), JournalEntry.content.ilike(like), JournalEntry.lessons_learned.ilike(like)))
    rows = q.order_by(JournalEntry.is_pinned.desc(), JournalEntry.updated_at.desc()).all()
    return [_serialize_note(n) for n in rows]


@router.post("/notes", status_code=status.HTTP_201_CREATED)
def create_note(payload: NoteCreate, user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    note = JournalEntry(user_id=user.id, **payload.model_dump())
    db.add(note)
    db.commit()
    db.refresh(note)
    return _serialize_note(note)


@router.patch("/notes/{note_id}")
def update_note(note_id: str, payload: NoteUpdate, user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    note = db.query(JournalEntry).filter(JournalEntry.id == note_id, JournalEntry.user_id == user.id).first()
    if not note:
        raise HTTPException(status_code=404, detail="Note not found.")
    for k, v in payload.model_dump(exclude_unset=True).items():
        setattr(note, k, v)
    db.commit()
    db.refresh(note)
    return _serialize_note(note)


@router.delete("/notes/{note_id}")
def delete_note(note_id: str, user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    note = db.query(JournalEntry).filter(JournalEntry.id == note_id, JournalEntry.user_id == user.id).first()
    if not note:
        raise HTTPException(status_code=404, detail="Note not found.")
    db.delete(note)
    db.commit()
    return {"ok": True}
