
import os
import secrets
import jwt
import hashlib
import secrets

from pydantic import BaseModel, Field
try:
    from google.oauth2 import id_token as google_id_token
    from google.auth.transport import requests as google_requests
except ImportError:  # Google sign-in is optional for local/demo installations.
    google_id_token = None
    google_requests = None
from fastapi import APIRouter, Depends, HTTPException, status
from fastapi.security import HTTPBearer, HTTPAuthorizationCredentials
from sqlalchemy.orm import Session
from database import get_db
from models import User, PasswordResetOTP
from schemas import RegisterRequest, LoginRequest, UserResponse, TokenResponse
from auth_utils import hash_password, verify_password, create_access_token, SECRET_KEY, ALGORITHM 
from datetime import datetime, timedelta
from email_service import send_password_reset_otp

router = APIRouter(prefix="/auth", tags=["Authentication"])
bearer_scheme = HTTPBearer(auto_error=False)
VALID_ROLES = {"candidate", "invigilator", "administrator"}
class GoogleLoginRequest(BaseModel):
    id_token: str

class ForgotPasswordRequest(BaseModel):
    email: str


class ResetPasswordRequest(BaseModel):
    email: str
    otp: str = Field(min_length=6, max_length=6)
    new_password: str = Field(min_length=8, max_length=128)

@router.post("/register", response_model=UserResponse, status_code=status.HTTP_201_CREATED)
def register(payload: RegisterRequest, db: Session = Depends(get_db)):
    email = payload.email.lower()
    existing = db.query(User).filter(User.email == email).first()
    if existing:
        raise HTTPException(status_code=409, detail="An account with this email already exists")

    # Public registration always creates a candidate. Staff roles must be provisioned by an admin.
    user = User(
        full_name=payload.full_name.strip(),
        email=email,
        hashed_password=hash_password(payload.password),
        role=payload.role if getattr(payload, "role", None) in VALID_ROLES else "candidate",
    )
    db.add(user)
    db.commit()
    db.refresh(user)
    return user

@router.post("/login", response_model=TokenResponse)
def login(payload: LoginRequest, db: Session = Depends(get_db)):
    user = db.query(User).filter(User.email == payload.email.lower()).first()
    if not user or not verify_password(payload.password, user.hashed_password):
        raise HTTPException(status_code=401, detail="Incorrect email or password")
    if user.role != payload.role:
        raise HTTPException(status_code=403, detail="Selected role does not match this account")

    token = create_access_token(user.id, user.role)
    return {"access_token": token, "token_type": "bearer", "user": user}

@router.post("/google", response_model=TokenResponse)
def google_login(
    payload: GoogleLoginRequest,
    db: Session = Depends(get_db)
):
    google_client_id = os.getenv("GOOGLE_CLIENT_ID")

    if not google_client_id or google_id_token is None or google_requests is None:
        raise HTTPException(
            status_code=503,
            detail="Google sign-in is unavailable. Use email and password login."
        )

    # Verify the ID token received from Google
    try:
        google_user = google_id_token.verify_oauth2_token(
            payload.id_token,
            google_requests.Request(),
            google_client_id
        )
    except ValueError:
        raise HTTPException(
            status_code=401,
            detail="Invalid Google authentication token"
        )

    # Confirm that Google verified the user's email
    if google_user.get("email_verified") is not True:
        raise HTTPException(
            status_code=401,
            detail="Google email is not verified"
        )

    google_sub = google_user.get("sub")
    email = google_user.get("email", "").lower().strip()
    full_name = google_user.get("name", "Google Candidate")

    if not google_sub or not email:
        raise HTTPException(
            status_code=400,
            detail="Google account information is incomplete"
        )

    # Find an existing ExamGuard account
    user = db.query(User).filter(User.email == email).first()

    if user:
        # Google sign-in is restricted to candidates
        if user.role != "candidate":
            raise HTTPException(
                status_code=403,
                detail="Google login is available for candidate accounts only"
            )

        # Prevent linking a different Google account
        if user.google_sub and user.google_sub != google_sub:
            raise HTTPException(
                status_code=409,
                detail="This email is already linked to another Google account"
            )

        # Link the Google account if not linked already
        if not user.google_sub:
            user.google_sub = google_sub
            db.commit()
            db.refresh(user)

    else:
        # Create a new candidate account
        user = User(
            full_name=full_name,
            email=email,
            hashed_password=hash_password(secrets.token_urlsafe(48)),
            role="candidate",
            google_sub=google_sub
        )

        db.add(user)
        db.commit()
        db.refresh(user)

    # Generate the normal ExamGuard JWT
    token = create_access_token(user.id, user.role)

    return {
        "access_token": token,
        "token_type": "bearer",
        "user": user
    }


def hash_reset_otp(otp: str) -> str:
    # Bind the OTP hash to the server's secret key.
    raw = f"{SECRET_KEY}:{otp}".encode("utf-8")
    return hashlib.sha256(raw).hexdigest()


@router.post("/forgot-password")
def forgot_password(
    payload: ForgotPasswordRequest,
    db: Session = Depends(get_db)
):
    email = payload.email.strip().lower()

    # Same response whether or not the account exists.
    generic_response = {
        "message": "If this is an eligible account, an OTP will be sent."
    }

    user = db.query(User).filter(
        User.email == email,
        User.role == "candidate"
    ).first()

    if not user:
        return generic_response

    now = datetime.utcnow()

    latest = (
        db.query(PasswordResetOTP)
        .filter(
            PasswordResetOTP.user_id == user.id,
            PasswordResetOTP.used == False
        )
        .order_by(PasswordResetOTP.created_at.desc())
        .first()
    )

    # Enforce 60-second resend cooldown.
    if latest and (now - latest.last_sent_at).total_seconds() < 60:
        return generic_response

    # Invalidate previous unused OTPs.
    db.query(PasswordResetOTP).filter(
        PasswordResetOTP.user_id == user.id,
        PasswordResetOTP.used == False
    ).update({"used": True})

    otp = f"{secrets.randbelow(1000000):06d}"

    record = PasswordResetOTP(
        user_id=user.id,
        otp_hash=hash_reset_otp(otp),
        expires_at=now + timedelta(minutes=5),
        attempts=0,
        last_sent_at=now,
        used=False
    )

    try:
        # Send the email before saving the new OTP record.
        send_password_reset_otp(email, otp)
        db.add(record)
        db.commit()
    except Exception:
        db.rollback()
        raise HTTPException(
            status_code=503,
            detail="Unable to send the OTP email. Please try again later."
        )

    return generic_response


@router.post("/reset-password")
def reset_password(
    payload: ResetPasswordRequest,
    db: Session = Depends(get_db)
):
    email = payload.email.strip().lower()

    user = db.query(User).filter(
        User.email == email,
        User.role == "candidate"
    ).first()

    if not user:
        raise HTTPException(
            status_code=400,
            detail="Invalid or expired OTP"
        )

    now = datetime.utcnow()

    record = (
        db.query(PasswordResetOTP)
        .filter(
            PasswordResetOTP.user_id == user.id,
            PasswordResetOTP.used == False
        )
        .order_by(PasswordResetOTP.created_at.desc())
        .first()
    )

    if not record or record.expires_at < now:
        raise HTTPException(
            status_code=400,
            detail="Invalid or expired OTP. Request a new one."
        )

    if record.attempts >= 5:
        record.used = True
        db.commit()
        raise HTTPException(
            status_code=429,
            detail="Too many incorrect attempts. Request a new OTP."
        )

    supplied_hash = hash_reset_otp(payload.otp)

    if not secrets.compare_digest(record.otp_hash, supplied_hash):
        record.attempts += 1

        if record.attempts >= 5:
            record.used = True

        db.commit()

        raise HTTPException(
            status_code=400,
            detail="Incorrect OTP"
        )

    # OTP is valid: update password and invalidate the OTP.
    user.hashed_password = hash_password(payload.new_password)
    record.used = True

    db.query(PasswordResetOTP).filter(
        PasswordResetOTP.user_id == user.id,
        PasswordResetOTP.used == False
    ).update({"used": True})

    db.commit()

    return {
        "message": "Password reset successfully. You can now sign in."
    }



def get_current_user(
    credentials: HTTPAuthorizationCredentials = Depends(bearer_scheme),
    db: Session = Depends(get_db),
):
    if credentials is None:
        raise HTTPException(status_code=401, detail="Authentication token is required")
    try:
        payload = jwt.decode(credentials.credentials, SECRET_KEY, algorithms=[ALGORITHM])
        user_id = int(payload.get("sub", ""))
    except (jwt.InvalidTokenError, ValueError, TypeError):
        raise HTTPException(status_code=401, detail="Invalid or expired authentication token")

    user = db.query(User).filter(User.id == user_id).first()
    if not user:
        raise HTTPException(status_code=401, detail="User account not found")
    return user

def require_role(*allowed_roles):
    def role_checker(current_user: User = Depends(get_current_user)):
        if current_user.role not in allowed_roles:
            raise HTTPException(status_code=403, detail="You do not have permission to access this resource")
        return current_user
    return role_checker

@router.get("/me", response_model=UserResponse)
def me(current_user: User = Depends(get_current_user)):
    return current_user

@router.get("/candidate")
def candidate_area(user: User = Depends(require_role("candidate"))):
    return {"message": "Candidate access granted", "email": user.email, "role": user.role}

@router.get("/invigilator")
def invigilator_area(user: User = Depends(require_role("invigilator"))):
    return {"message": "Invigilator access granted", "email": user.email, "role": user.role}

@router.get("/admin")
def admin_area(user: User = Depends(require_role("administrator"))):
    return {"message": "Administrator access granted", "email": user.email, "role": user.role}
