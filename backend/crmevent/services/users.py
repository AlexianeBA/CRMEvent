from passlib.context import CryptContext
from sqlalchemy.orm import Session
from crmevent.models.users import Users
from fastapi import HTTPException

from crmevent.schemas.users import UsersCreate, UserAdminCreate, UserAdminUpdate
from crmevent.core.security import decode_password_reset_token, password_fingerprint_matches

pwd_context = CryptContext(
    schemes=["bcrypt_sha256", "bcrypt"],
    deprecated="auto",
)


def hash_password(password: str) -> str:
    return pwd_context.hash(password)

def verify_password(plain_password: str, hashed_password: str) -> bool:
    return pwd_context.verify(plain_password, hashed_password)

def create_user(db: Session, data: UsersCreate, role: str = "commercial", is_active: bool = True, manager_id: int | None = None):
    user = Users(
        email=data.email,
        password_hash=hash_password(data.password),
        is_active=int(is_active),
        role=role,
        manager_id=manager_id,
    )
    db.add(user)
    db.commit()
    db.refresh(user)
    return user


def create_user_by_admin(db: Session, data: UserAdminCreate):
    if db.query(Users).filter(Users.email == data.email).first():
        raise HTTPException(status_code=409, detail="Cette adresse email est déjà utilisée")
    validate_manager(db, data.manager_id, data.role.value)
    return create_user(db, data, data.role.value, data.is_active, data.manager_id)


def update_user_by_admin(db: Session, user_id: int, data: UserAdminUpdate, current_user: Users):
    user = db.query(Users).filter(Users.id == user_id).first()
    if not user:
        raise HTTPException(status_code=404, detail="Utilisateur introuvable")

    payload = data.model_dump(exclude_unset=True)
    if ("role" in payload and payload["role"] is None) or ("is_active" in payload and payload["is_active"] is None):
        raise HTTPException(422, "Le rôle et l'état du compte sont obligatoires")
    next_role = payload.get("role", user.role)
    next_role = getattr(next_role, "value", next_role)
    manager_id = payload.get("manager_id", user.manager_id)
    if next_role != "commercial" and "manager_id" not in payload:
        manager_id = None
    validate_manager(db, manager_id, next_role, user.id)
    if user.role == "manager" and (next_role != "manager" or payload.get("is_active") is False):
        if db.query(Users.id).filter(Users.manager_id == user.id).first():
            raise HTTPException(409, "Réaffectez les membres de son équipe avant de modifier ce manager")
    if user.id == current_user.id and payload.get("is_active") is False:
        raise HTTPException(status_code=400, detail="Vous ne pouvez pas désactiver votre propre compte")
    if user.id == current_user.id and payload.get("role") not in {None, "admin"}:
        raise HTTPException(status_code=400, detail="Vous ne pouvez pas retirer votre propre rôle administrateur")

    if "role" in payload:
        user.role = payload["role"].value
    if "is_active" in payload:
        user.is_active = int(payload["is_active"])
    user.manager_id = manager_id

    db.commit()
    db.refresh(user)
    return user


def reset_user_password(db: Session, user_id: int, password: str):
    user = db.query(Users).filter(Users.id == user_id).first()
    if not user:
        raise HTTPException(status_code=404, detail="Utilisateur introuvable")
    user.password_hash = hash_password(password)
    db.commit()
    return user


def change_own_password(db: Session, user: Users, current_password: str, new_password: str):
    if not verify_password(current_password, user.password_hash):
        raise HTTPException(status_code=400, detail="Le mot de passe actuel est incorrect")
    if verify_password(new_password, user.password_hash):
        raise HTTPException(
            status_code=400,
            detail="Le nouveau mot de passe doit être différent du mot de passe actuel",
        )

    user.password_hash = hash_password(new_password)
    db.commit()

def authenticate_user(db: Session, email: str, password: str):
    user = db.query(Users).filter(Users.email == email).first()
    if not user:
        return None
    if not verify_password(password, user.password_hash):
        return None
    return user


def reset_forgotten_password(db: Session, token: str, new_password: str):
    email, fingerprint = decode_password_reset_token(token)
    user = db.query(Users).filter(Users.email == email).first()
    if not user or not user.is_active or not password_fingerprint_matches(user.password_hash, fingerprint):
        raise HTTPException(status_code=400, detail="Lien de réinitialisation invalide ou expiré")
    if verify_password(new_password, user.password_hash):
        raise HTTPException(
            status_code=400,
            detail="Le nouveau mot de passe doit être différent de l'ancien",
        )
    user.password_hash = hash_password(new_password)
    db.commit()


def validate_manager(db, manager_id, role, user_id=None):
    if manager_id is None:
        return

    if role != "commercial" or manager_id == user_id:
        raise HTTPException(
            status_code=422,
            detail="Seul un commercial peut être rattaché à un autre manager",
        )

    manager = (
        db.query(Users)
        .filter(
            Users.id == manager_id,
            Users.role == "manager",
            Users.is_active == 1,
        )
        .first()
    )

    if manager is None:
        raise HTTPException(
            status_code=422,
            detail="Le responsable doit être un manager actif",
        )
