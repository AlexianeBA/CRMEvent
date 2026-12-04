from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from crmevent.core.ownership import OWNER_FIELDS, RESOURCES, get_visible, require_write, validate_assignment
from crmevent.core.security import require_roles
from crmevent.db.base import get_db
from crmevent.models.task import Task
from crmevent.schemas.task import TaskUpdate
from crmevent.services.history import record_history
from crmevent.services.task import update_task


router = APIRouter(prefix="/ownership", tags=["ownership"])


class Assignment(BaseModel):
    owner_id: int = Field(gt=0)


@router.patch("/{resource}/{record_id}")
def assign(resource: str, record_id: int, data: Assignment,
           db: Session = Depends(get_db), user=Depends(require_roles("admin", "manager"))):
    model = RESOURCES.get(resource)
    if model is None:
        raise HTTPException(404, "Type de dossier inconnu")
    record = get_visible(db, model, record_id)
    require_write(db, record)
    validate_assignment(db, data.owner_id)
    previous_owner = getattr(record, OWNER_FIELDS[model])
    if model is Task:
        update_task(db, record_id, TaskUpdate(assigned_user_id=data.owner_id), user)
    else:
        setattr(record, OWNER_FIELDS[model], data.owner_id)
        db.commit()
    kind = {"companies": "company", "contacts": "contact", "opportunities": "opportunity",
            "events": "event", "quotes": "quote", "invoices": "invoice", "tasks": "task"}[resource]
    label = getattr(record, "title", getattr(record, "name", str(record_id)))
    context = {f"{kind}_id": record_id} if kind in {"company", "contact", "opportunity", "event", "quote", "invoice"} else {}
    record_history(db, user, "reassigned", kind, record_id, label,
                   f"Propriétaire réaffecté ({previous_owner} → {data.owner_id})", **context)
    return {"id": record_id, "owner_id": data.owner_id}
