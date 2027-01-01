
import os
try:
    import resend
except ImportError:  # Password reset email is optional for local/demo use.
    resend = None
from dotenv import load_dotenv

load_dotenv()

RESEND_API_KEY = os.getenv("RESEND_API_KEY")
RESEND_FROM_EMAIL = os.getenv(
    "RESEND_FROM_EMAIL",
    "onboarding@resend.dev"
)


def send_password_reset_otp(email: str, otp: str):
    if not RESEND_API_KEY or resend is None:
        raise RuntimeError("Password-reset email is not configured on this installation")

    resend.api_key = RESEND_API_KEY

    params = {
        "from": RESEND_FROM_EMAIL,
        "to": [email],
        "subject": "Your ExamGuard Password Reset OTP",
        "html": f"""
        <div style="font-family:Arial,sans-serif;max-width:520px;margin:auto;
                    padding:25px;color:#173d40">
            <h2 style="color:#1d7775">ExamGuard</h2>
            <h3>Password Reset Verification</h3>
            <p>We received a request to reset your ExamGuard password.</p>
            <p>Your one-time password is:</p>
            <div style="font-size:32px;font-weight:bold;letter-spacing:8px;
                        padding:18px;background:#f0f7f4;text-align:center;
                        border-radius:10px">
                {otp}
            </div>
            <p>This OTP expires in 5 minutes.</p>
            <p>If you did not request this, you can ignore this email.</p>
            <p style="color:#71827d;font-size:12px">
                ExamGuard Security Team
            </p>
        </div>
        """
    }

    return resend.Emails.send(params)
