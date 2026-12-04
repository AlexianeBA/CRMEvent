"""Owner rules shared by all authenticated business queries."""
from fastapi import HTTPException
from sqlalchemy import String, and_, cast, false, or_, select, true
from sqlalchemy.orm import with_loader_criteria

from crmevent.models.activity import Activity
from crmevent.models.company import Company
from crmevent.models.contact import Contact
from crmevent.models.event import Event
from crmevent.models.history import HistoryEntry
from crmevent.models.invoice import Invoice, InvoiceLine, InvoicePayment
from crmevent.models.notification import Notification
from crmevent.models.opportunity import Opportunity
from crmevent.models.quote import Quote, QuoteLine
from crmevent.models.task import Task
from crmevent.models.users import Users

OWNER_FIELDS = {
    Company: "owner_id", Contact: "owner_id", Opportunity: "commercial_id",
    Event: "assigned_user_id", Quote: "assigned_user_id", Invoice: "assigned_user_id",
    Task: "assigned_user_id",
}
RESOURCES = {
    "companies": Company, "contacts": Contact, "opportunities": Opportunity,
    "events": Event, "quotes": Quote, "invoices": Invoice, "tasks": Task,
}


def bind_user(db, user):
    db.info["principal"] = user
    return user


def principal(db, user=None):
    user = user if user is not None else db.info.get("principal")
    if user is None:
        raise HTTPException(403, "Session sans périmètre d'accès")
    return user


def team_user_ids(user):
    members = Users.__table__.alias("scope_members")
    condition = members.c.id == user.id
    if user.role == "manager":
        condition = or_(condition, and_(members.c.manager_id == user.id, members.c.role == "commercial"))
    return select(members.c.id).where(condition)


def billing_quote_rule():
    return or_(Quote.status == "accepted", Quote.id.in_(select(Invoice.quote_id)))


def visible_ids(model, user):
    return select(model.id).where(visibility_rule(model, user))


def visibility_rule(model, user):
    if model is Notification:
        targets = [Notification.target_url.is_(None)]
        for resource, target in RESOURCES.items():
            targets.append(Notification.target_url.in_(
                select("/" + resource + "/" + cast(target.id, String)).where(visibility_rule(target, user))
            ))
        return and_(Notification.user_id == user.id, or_(*targets))
    if user.role == "admin":
        return true()
    if user.role == "comptable":
        if model in (Invoice, InvoiceLine, InvoicePayment):
            return true()
        if model is Quote:
            return billing_quote_rule()
        if model is QuoteLine:
            return QuoteLine.quote_id.in_(visible_ids(Quote, user))
        if model is Company:
            return or_(Company.id.in_(select(Invoice.company_id)), Company.id.in_(
                select(Quote.company_id).where(billing_quote_rule())))
        return false()
    if user.role not in {"commercial", "manager"}:
        return false()
    members = team_user_ids(user)
    if model is Company:
        conditions = [Company.owner_id.in_(members)]
        for child in (Opportunity, Event, Quote, Invoice):
            conditions.append(Company.id.in_(select(child.company_id).where(
                getattr(child, OWNER_FIELDS[child]).in_(members))))
        return or_(*conditions)
    if model is Contact:
        return or_(Contact.owner_id.in_(members),
                   Contact.id.in_(select(Opportunity.contact_id).where(Opportunity.commercial_id.in_(members))),
                   Contact.id.in_(select(Event.contact_id).where(Event.assigned_user_id.in_(members))))
    if model in OWNER_FIELDS:
        return getattr(model, OWNER_FIELDS[model]).in_(members)
    if model is Activity:
        return Activity.opportunity_id.in_(visible_ids(Opportunity, user))
    if model is QuoteLine:
        return QuoteLine.quote_id.in_(visible_ids(Quote, user))
    if model in (InvoiceLine, InvoicePayment):
        return model.invoice_id.in_(visible_ids(Invoice, user))
    if model is HistoryEntry:
        branches = []
        for kind, target in (("company", Company), ("contact", Contact), ("opportunity", Opportunity),
                             ("activity", Activity), ("event", Event), ("quote", Quote), ("invoice", Invoice), ("task", Task)):
            branches.append(and_(HistoryEntry.entity_type == kind, HistoryEntry.entity_id.in_(visible_ids(target, user))))
        branches.append(and_(HistoryEntry.action == "deleted", HistoryEntry.user_id.in_(members)))
        return or_(*branches)
    return false()


def scoped_query(db, model, user=None):
    user = principal(db, user)
    query = db.query(model).filter(visibility_rule(model, user))
    if model is Company:
        query = query.options(with_loader_criteria(Contact, visibility_rule(Contact, user), include_aliases=True))
    return query


def get_visible(db, model, record_id, user=None):
    record = scoped_query(db, model, user).filter(model.id == record_id).first()
    if record is None:
        raise HTTPException(404, "Dossier introuvable")
    return record


def assignment_options(db, user=None):
    user = principal(db, user)
    query = db.query(Users).filter(Users.is_active == 1, Users.role.in_(("admin", "manager", "commercial")))
    if user.role not in {"admin", "comptable"}:
        query = query.filter(Users.id.in_(team_user_ids(user)))
    return query.order_by(Users.email, Users.id)


def validate_assignment(db, owner_id, user=None):
    user = principal(db, user)
    if user.role == "comptable":
        raise HTTPException(403, "Attribution réservée à la gestion commerciale")
    owner = assignment_options(db, user).filter(Users.id == owner_id).first()
    if owner is None:
        raise HTTPException(403, "Propriétaire actif hors de votre périmètre")
    return owner


def can_write(db, record, user=None):
    user = principal(db, user)
    if user.role == "admin":
        return True
    if user.role == "comptable":
        return isinstance(record, (Invoice, InvoiceLine, InvoicePayment))
    if user.role not in {"commercial", "manager"}:
        return False
    field = OWNER_FIELDS.get(type(record))
    if field is not None:
        return db.query(Users.id).filter(Users.id == getattr(record, field), Users.id.in_(team_user_ids(user))).first() is not None
    if isinstance(record, Activity):
        return scoped_query(db, Opportunity, user).filter(Opportunity.id == record.opportunity_id).first() is not None
    return False


def require_write(db, record, user=None):
    if record is None:
        raise HTTPException(404, "Dossier introuvable")
    if not can_write(db, record, user):
        raise HTTPException(403, "Ce dossier appartient à un autre propriétaire")


def initial_owner(db, payload):
    user = principal(db)
    owner_id = payload.get("owner_id") or user.id
    validate_assignment(db, owner_id, user)
    return {**payload, "owner_id": owner_id}
