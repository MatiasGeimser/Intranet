from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy.orm import Session, selectinload
from typing import List

from app.core.database import get_db
from app.models.note import Note
from app.models.task import Task
from app.models.user import User
from app.schemas.note import NoteCreate, NoteOut, NoteUpdate
from app.api.deps import get_current_user

router = APIRouter()


def _is_own_task(task: Task, user: User) -> bool:
    return task.assigned_to_user_id == user.id or task.created_by_id == user.id


def can_see_note(note: Note, user: User) -> bool:
    """Proyecto sin personas asignadas: lo ven todos. Si tiene, solo el creador,
    esas personas y quien tenga tareas en él."""
    if not note.viewers or note.has_full_view(user):
        return True
    return any(_is_own_task(task, user) for task in note.tasks if task.daily_task_config_id is None)


def _resolve_viewers(db: Session, viewer_ids: List[int], creator: User) -> List[User]:
    ids = {int(i) for i in viewer_ids or []} - {creator.id}
    if not ids:
        return []
    users = db.query(User).filter(User.id.in_(ids), User.is_active.is_(True)).all()
    if len(users) != len(ids):
        raise HTTPException(status_code=400, detail="Alguna de las personas seleccionadas no es válida.")
    return users


def _note_payload(note: Note, user: User) -> dict:
    full_view = note.has_full_view(user)
    return {
        "id": note.id,
        "title": note.title,
        "area_id": note.area_id,
        "created_by_id": note.created_by_id,
        "created_at": note.created_at,
        "viewer_ids": note.viewer_ids,
        "tasks": [
            task for task in note.tasks
            if task.daily_task_config_id is None and (full_view or _is_own_task(task, user))
        ],
    }


@router.get("", response_model=List[NoteOut])
def read_notes(db: Session = Depends(get_db), current_user: User = Depends(get_current_user)):
    """
    Proyectos visibles para el usuario, con sus tareas (todas si tiene vista completa).
    """
    # Cargar tareas y personas con vista en pocas consultas (evita N+1).
    notes = db.query(Note).options(selectinload(Note.tasks), selectinload(Note.viewers)).order_by(Note.created_at.desc()).all()
    return [_note_payload(note, current_user) for note in notes if can_see_note(note, current_user)]


@router.post("", response_model=NoteOut, status_code=status.HTTP_201_CREATED)
def create_note(note_in: NoteCreate, db: Session = Depends(get_db), current_user: User = Depends(get_current_user)):
    """
    Crea un proyecto. Solo permitido para Administradores y Supervisores.
    """
    if current_user.role.name not in ["Administrador", "Supervisor"]:
        raise HTTPException(
            status_code=403,
            detail="Únicamente los administradores o supervisores pueden crear proyectos/notas."
        )

    area_id = current_user.area_id
    if current_user.role.name == "Administrador" and note_in.area_id is not None:
        area_id = note_in.area_id

    db_note = Note(
        title=note_in.title,
        created_by_id=current_user.id,
        area_id=area_id
    )
    db_note.viewers = _resolve_viewers(db, note_in.viewer_ids, current_user)
    db.add(db_note)
    db.commit()
    db.refresh(db_note)
    return _note_payload(db_note, current_user)


@router.put("/{note_id}", response_model=NoteOut)
def update_note(note_id: int, note_in: NoteUpdate, db: Session = Depends(get_db), current_user: User = Depends(get_current_user)):
    """
    Cambia el nombre o las personas con vista. Solo el creador o un Administrador.
    """
    db_note = db.query(Note).filter(Note.id == note_id).first()
    if not db_note:
        raise HTTPException(status_code=404, detail="Proyecto no encontrado.")
    if db_note.created_by_id != current_user.id and current_user.role.name != "Administrador":
        raise HTTPException(status_code=403, detail="Solo quien creó el proyecto puede modificarlo.")

    if note_in.title is not None:
        db_note.title = note_in.title
    if note_in.viewer_ids is not None:
        creator = db.query(User).filter(User.id == db_note.created_by_id).first() or current_user
        db_note.viewers = _resolve_viewers(db, note_in.viewer_ids, creator)
    db.commit()
    db.refresh(db_note)
    return _note_payload(db_note, current_user)


@router.delete("/{note_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_note(note_id: int, db: Session = Depends(get_db), current_user: User = Depends(get_current_user)):
    """
    Elimina una nota. Permitido para el creador o Administradores/Supervisores.
    """
    db_note = db.query(Note).filter(Note.id == note_id).first()
    if not db_note:
        raise HTTPException(status_code=404, detail="Nota no encontrada.")

    if db_note.created_by_id != current_user.id:
        raise HTTPException(status_code=403, detail="No autorizado para eliminar este proyecto/nota.")
    if any(task.assigned_to_user_id != current_user.id for task in db_note.tasks if task.daily_task_config_id is None):
        raise HTTPException(status_code=409, detail="No puedes eliminar un proyecto que contiene tareas asignadas a otras personas.")

    db.delete(db_note)
    db.commit()
    return None
