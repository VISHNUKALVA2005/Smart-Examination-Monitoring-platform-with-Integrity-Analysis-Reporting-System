from pathlib import Path
import cv2
from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session
from database import get_db
from face_utils import decode_base64_image, detect_face_presence
from models import RegistrationPhoto, User
from routers.authentication import require_role

router = APIRouter(prefix="/profile", tags=["Registration Photo"])
PHOTO_DIR = Path(__file__).resolve().parents[1] / "uploads" / "registration_photos"
PHOTO_DIR.mkdir(parents=True, exist_ok=True)

class PhotoPayload(BaseModel):
    image_data: str = Field(min_length=50, max_length=5_000_000)

@router.post("/photo")
def save_registration_photo(payload: PhotoPayload, user: User = Depends(require_role("candidate")), db: Session = Depends(get_db)):
    try:
        frame = decode_base64_image(payload.image_data)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    presence = detect_face_presence(frame)
    file_path = PHOTO_DIR / f"candidate_{user.id}.jpg"
    if not cv2.imwrite(str(file_path), frame): raise HTTPException(status_code=500, detail="Could not save photo")
    record = db.query(RegistrationPhoto).filter(RegistrationPhoto.user_id == user.id).first()
    if record is None: record = RegistrationPhoto(user_id=user.id, file_path=str(file_path))
    record.file_path = str(file_path); record.face_detected = presence["face_detected"]
    db.add(record); db.commit()
    return {"message": "Registration photo saved", "face_detected": presence["face_detected"], "faces_detected": presence["faces_detected"]}
