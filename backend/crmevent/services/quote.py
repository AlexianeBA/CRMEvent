from crmevent.core.ownership import validate_assignment
from crmevent.core.ownership import scoped_query
from decimal import Decimal
from sqlalchemy.orm import Session
from crmevent.models.quote import Quote, QuoteLine
from crmevent.schemas.quote import QuoteCreate, QuoteStatus
from crmevent.services.company import get_company
from crmevent.services.opportunity import get_opportunity
from crmevent.services.event import get_event
from crmevent.models.users import Users
from crmevent.services.workflow import ensure_transition_allowed, QUOTE_TRANSITIONS, block_if_final_status
from crmevent.services.invoice import create_invoice_from_quote
from crmevent.services.document_sequence import next_document_number

from fastapi import HTTPException

IMMUTABLE_AFTER_SENT = {"number", "company_id", "opportunity_id", "assigned_user_id", "event_id", "lines", "total_amount"}
IMMUTABLE_AFTER_FINAL = {"number", "title", "total_amount", "company_id", "opportunity_id", "assigned_user_id", "event_id", "status"}
ALLOWED_SORT = {
    "id": Quote.id,
    "title": Quote.title,
    "total_amount": Quote.total_amount,
}

def accept_quote(db: Session, quote_id: int):
    quote = scoped_query(db, Quote).filter(Quote.id == quote_id).first()
    if not quote:
        raise HTTPException(status_code=404, detail="Quote not found")

    ensure_transition_allowed(QUOTE_TRANSITIONS, quote.status, "accepted", "Quote")
    quote.status = "accepted"

    invoice = create_invoice_from_quote(db, quote.id)
    db.commit()
    db.refresh(quote)
    return quote, invoice

def generate_quote_number(db: Session):
    return next_document_number(db, "quote")


def _line_total(lines):
    return sum((
        Decimal(line.quantity) * Decimal(line.unit_price_excl_tax)
        * (Decimal("1") - Decimal(line.discount_rate) / Decimal("100"))
        for line in lines
    ), Decimal("0.00"))

def create_quote(db: Session, data: QuoteCreate):
    validate_assignment(db, data.assigned_user_id)
    if not get_company(db, data.company_id):
        raise HTTPException(status_code=404, detail=f"Company {data.company_id} not found")

    opportunity = get_opportunity(db, data.opportunity_id)
    if opportunity.company_id != data.company_id:
        raise HTTPException(status_code=422, detail="L'opportunité n'appartient pas à l'entreprise sélectionnée")

    user = db.query(Users).filter(Users.id == data.assigned_user_id).first()
    if not user:
        raise HTTPException(status_code=404, detail=f"User {data.assigned_user_id} not found")

    if data.event_id is not None:
        event = get_event(db, data.event_id)
        if not event:
            raise HTTPException(status_code=404, detail=f"Event {data.event_id} not found")
        if event.company_id != data.company_id or event.opportunity_id != data.opportunity_id:
            raise HTTPException(status_code=422, detail="L'événement ne correspond pas à l'entreprise et à l'opportunité sélectionnées")
    lines = data.lines
    payload = data.model_dump(exclude={"lines", "total_amount"})
    payload["number"] = generate_quote_number(db)
    payload["status"] = QuoteStatus.draft
    payload["total_amount"] = _line_total(lines)
    quote = Quote(**payload)
    quote.lines = [QuoteLine(**line.model_dump(mode="python")) for line in lines]
    db.add(quote)
    db.commit()
    db.refresh(quote)
    return quote

def get_quote(db: Session, quote_id: int):
    return scoped_query(db, Quote).filter(Quote.id == quote_id).first()

def get_quotes(db: Session, company_id: int | None = None, opportunity_id: int | None = None, assigned_user_id: int | None = None, event_id: int | None = None, q: str | None = None, sort_order: str = "desc", sort_by: str | None = None):
    query = scoped_query(db, Quote)

    if company_id is not None:
        query = query.filter(Quote.company_id == company_id)
    if opportunity_id is not None:
        query = query.filter(Quote.opportunity_id == opportunity_id)
    if assigned_user_id is not None:
        query = query.filter(Quote.assigned_user_id == assigned_user_id)
    if event_id is not None:
        query = query.filter(Quote.event_id == event_id)
    if q:
        search = f"%{q}%"
        query = query.filter(Quote.title.ilike(search))

    sort_column = ALLOWED_SORT.get(sort_by, Quote.id)

    if sort_order == "asc":
        query = query.order_by(sort_column.asc())
    else:
        query = query.order_by(sort_column.desc())

    return query.all()

def update_quote(db: Session, quote: Quote, data):
    payload = data.model_dump(exclude_unset=True)
    updated_lines = data.lines if "lines" in data.model_fields_set else None

    if quote.status in {"accepted", "rejected", "expired", "locked"}:
        raise HTTPException(status_code=400, detail=f"Quote is locked in status {quote.status}")
    
    if quote.status in {"sent"}:
        forbidden = IMMUTABLE_AFTER_SENT.intersection(payload.keys())
        if forbidden:
            raise HTTPException(
                status_code=400,
                detail=f"Immutable fields for Quote after sent: {', '.join(sorted(forbidden))}",
            )
    if "status" in payload:
        new_status = payload.pop("status").value
        ensure_transition_allowed(QUOTE_TRANSITIONS, quote.status, new_status, "Quote")
        quote.status = new_status

    payload.pop("lines", None)
    lines = updated_lines
    if lines is not None:
        quote.lines = [QuoteLine(**line.model_dump(mode="python")) for line in lines]
        payload["total_amount"] = _line_total(lines)

    for key, value in payload.items():
        setattr(quote, key, value)

    db.commit()
    db.refresh(quote)
    return quote

def update_quote_status(db: Session, quote_id: int, status: QuoteStatus):
    quote = scoped_query(db, Quote).filter(Quote.id == quote_id).first()
    if not quote:
        raise HTTPException(status_code=404, detail=f"Quote {quote_id} not found")

    ensure_transition_allowed(QUOTE_TRANSITIONS, quote.status, status.value, "Quote")
    quote.status = status.value
    db.commit()
    db.refresh(quote)
    return quote

def delete_quote(db: Session, quote: Quote):
    if quote.status in {"sent", "accepted", "rejected", "expired", "locked"}:
        raise HTTPException(status_code=400, detail="Cannot delete a quote after it enters workflow")
    db.delete(quote)
    db.commit()
