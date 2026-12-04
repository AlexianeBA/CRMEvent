from crmevent.core.ownership import validate_assignment
from crmevent.core.ownership import scoped_query
from sqlalchemy import or_
from sqlalchemy.orm import Session
from fastapi import HTTPException


from crmevent.models.event import Event
from crmevent.schemas.event import EventCreate, EventUpdate
from crmevent.services.company import get_company
from crmevent.services.opportunity import get_opportunity
from crmevent.services.contact import get_contact
from crmevent.models.users import Users
from crmevent.services.workflow import ensure_transition_allowed, EVENT_TRANSITIONS
from crmevent.services.document_sequence import next_document_number

IMMUTABLE_AFTER_SCHEDULED = {
    "company_id",
    "opportunity_id",
    "assigned_user_id",
    "contact_id",
}

def create_event(db: Session, data: EventCreate):
    validate_assignment(db, data.assigned_user_id)
    if not get_company(db, data.company_id):
        raise HTTPException(status_code=404, detail=f"Company {data.company_id} not found")

    opportunity = get_opportunity(db, data.opportunity_id)
    if not opportunity:
        raise HTTPException(status_code=404, detail=f"Opportunity {data.opportunity_id} not found")
    if opportunity.company_id != data.company_id:
        raise HTTPException(status_code=422, detail="L'opportunité n'appartient pas à l'entreprise sélectionnée")
    if opportunity.status != "closed_won":
        raise HTTPException(
            status_code=422,
            detail="Seule une opportunité gagnée peut être transformée en événement",
        )

    user = db.query(Users).filter(Users.id == data.assigned_user_id).first()
    if not user:
        raise HTTPException(status_code=404, detail=f"User {data.assigned_user_id} not found")

    if data.contact_id is not None:
        contact = get_contact(db, data.contact_id)
        if not contact:
            raise HTTPException(status_code=404, detail=f"Contact {data.contact_id} not found")
        if contact.company_id != data.company_id:
            raise HTTPException(status_code=422, detail="Le contact n'appartient pas à l'entreprise sélectionnée")

    event = Event(**data.model_dump(), status="draft", number=next_document_number(db, "event"))
    db.add(event)
    db.commit()
    db.refresh(event)
    return event

def get_event(db: Session, event_id: int):
    return scoped_query(db, Event).filter(Event.id == event_id).first()


def get_events(
    db: Session,
    company_id: int | None = None,
    opportunity_id: int | None = None,
    assigned_user_id: int | None = None,
    q: str | None = None,
):
    query = scoped_query(db, Event)

    if company_id is not None:
        query = query.filter(Event.company_id == company_id)
    if opportunity_id is not None:
        query = query.filter(Event.opportunity_id == opportunity_id)
    if assigned_user_id is not None:
        query = query.filter(Event.assigned_user_id == assigned_user_id)
    if q:
        search = f"%{q}%"
        query = query.filter(
            or_(
                Event.title.ilike(search),
                Event.description.ilike(search),
                Event.location.ilike(search),
            )
        )

    return query.all()

def update_event(db: Session, event: Event, data: EventUpdate):
    if event.status in {"held", "canceled", "locked"}:
        raise HTTPException(status_code=400, detail="Cannot update an event that is held, canceled, or locked")
    
    payload = data.model_dump(exclude_unset=True)

    if event.status == "scheduled":
        forbidden_fields = IMMUTABLE_AFTER_SCHEDULED.intersection(payload.keys())
        if forbidden_fields:
            raise HTTPException(status_code=400, detail=( "The following fields are immutable after scheduling: "
                    + ", ".join(sorted(forbidden_fields))
                ),)

    company_id = payload.get("company_id", event.company_id)
    opportunity_id = payload.get("opportunity_id", event.opportunity_id)
    contact_id = payload.get("contact_id", event.contact_id)
    assigned_user_id = payload.get("assigned_user_id", event.assigned_user_id)
    validate_assignment(db, assigned_user_id)

    if not get_company(db, company_id):
        raise HTTPException(status_code=404, detail=f"Company {company_id} not found")
    opportunity = get_opportunity(db, opportunity_id)
    if not opportunity:
        raise HTTPException(status_code=404, detail=f"Opportunity {opportunity_id} not found")
    if opportunity.company_id != company_id:
        raise HTTPException(status_code=422, detail="L'opportunité n'appartient pas à l'entreprise sélectionnée")
    if opportunity.status != "closed_won":
        raise HTTPException(
            status_code=422,
            detail="Un événement doit rester rattaché à une opportunité gagnée",
        )
    if not db.query(Users).filter(Users.id == assigned_user_id).first():
        raise HTTPException(status_code=404, detail=f"User {assigned_user_id} not found")
    if contact_id is not None:
        contact = get_contact(db, contact_id)
        if not contact:
            raise HTTPException(status_code=404, detail=f"Contact {contact_id} not found")
        if contact.company_id != company_id:
            raise HTTPException(status_code=422, detail="Le contact n'appartient pas à l'entreprise sélectionnée")
            
    for key, value in payload.items():
        setattr(event, key, value)

    db.commit()
    db.refresh(event)
    return event

def update_event_status(db: Session, event_id: int, new_status: str):
    event = scoped_query(db, Event).filter(Event.id == event_id).first()
    if not event:
        raise HTTPException(status_code=404, detail=f"Event {event_id} not found")
    
    if event.status == "locked":
        raise HTTPException(status_code=400, detail="Un événement clôturé ne peut plus changer de statut")
    
    ensure_transition_allowed(EVENT_TRANSITIONS, event.status, new_status, "Event")
    event.status = new_status
    db.commit()
    db.refresh(event)
    return event

def delete_event(db: Session, event: Event):
    if event.status not in {"draft", "canceled"}:
        raise HTTPException(
            status_code=400,
            detail="Seul un événement brouillon ou annulé peut être supprimé",
        )
    if event.quotes:
        raise HTTPException(
            status_code=409,
            detail="Suppression impossible : l'événement est utilisé par un devis",
        )
    db.delete(event)
    db.commit()
