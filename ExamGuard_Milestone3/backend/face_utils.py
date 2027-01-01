"""OpenCV face presence detection helpers for ExamGuard.

Important distinction:
    Haar Cascade detection checks ONLY whether one or more human faces are
    visible in an image frame (face presence detection). It does NOT perform
    facial recognition, biometric matching, or registered-candidate identity
    verification.
"""

from __future__ import annotations

import base64
import re
from typing import TypedDict

import cv2
import numpy as np

DATA_URI_PATTERN = re.compile(
    r"data:image/(jpeg|jpg|png);base64,([A-Za-z0-9+/=]+)"
)

_CASCADE_DETECTOR: cv2.CascadeClassifier | None = None


class FacePresenceResult(TypedDict):
    face_detected: bool
    faces_detected: int
    detection_method: str


def _get_face_detector() -> cv2.CascadeClassifier:
    """Return a cached Haar Cascade classifier for frontal face presence."""
    global _CASCADE_DETECTOR
    if _CASCADE_DETECTOR is None:
        cascade_path = cv2.data.haarcascades + "haarcascade_frontalface_default.xml"
        detector = cv2.CascadeClassifier(cascade_path)
        if detector.empty():
            raise RuntimeError("Failed to load OpenCV Haar cascade classifier")
        _CASCADE_DETECTOR = detector
    return _CASCADE_DETECTOR


def decode_base64_image(image_data: str) -> np.ndarray:
    """Decode a base64 JPEG/PNG data URI into an OpenCV BGR image array.

    Raises:
        ValueError: If the payload is not a valid JPEG/PNG data URI or cannot be decoded.
    """
    if not isinstance(image_data, str):
        raise ValueError("Send a JPEG or PNG camera image")

    match = DATA_URI_PATTERN.fullmatch(image_data.strip())
    if not match:
        raise ValueError("Send a JPEG or PNG camera image")

    try:
        raw = base64.b64decode(match.group(2), validate=True)
        arr = np.frombuffer(raw, dtype=np.uint8)
        frame = cv2.imdecode(arr, cv2.IMREAD_COLOR)
        if frame is None:
            raise ValueError("The captured image could not be decoded")
        return frame
    except ValueError:
        raise
    except Exception as exc:
        raise ValueError("The captured image could not be decoded") from exc


def detect_face_presence(frame: np.ndarray) -> FacePresenceResult:
    """Detect whether a frontal face is present in the supplied BGR frame.

    Note:
        This performs face presence detection only using OpenCV Haar Cascade,
        not identity verification against a registration photo.
    """
    gray = cv2.cvtColor(frame, cv2.COLOR_BGR2GRAY)
    detector = _get_face_detector()
    faces = detector.detectMultiScale(
        gray,
        scaleFactor=1.1,
        minNeighbors=5,
        minSize=(40, 40),
    )
    count = int(len(faces))
    return {
        "face_detected": count > 0,
        "faces_detected": count,
        "detection_method": "opencv_haar_cascade_presence",
    }
