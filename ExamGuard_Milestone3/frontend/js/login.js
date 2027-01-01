
const passwordInput = document.getElementById("password");
const togglePassword = document.getElementById("togglePassword");

const loginForm = document.getElementById("loginForm");
const loginMessage = document.getElementById("loginMessage");
const googleButton = document.getElementById("googleSignInButton");

const API_BASE = (window.EXAMGUARD_API_BASE || "http://127.0.0.1:8000");

const GOOGLE_CLIENT_ID =
    "23118065496-sppkgftnm53gm50cnhimhtova2s6cmkg.apps.googleusercontent.com";

// Password visibility toggle
if (togglePassword) {
    togglePassword.addEventListener("click", () => {
        const show = passwordInput.type === "password";
        passwordInput.type = show ? "text" : "password";
        togglePassword.textContent = show ? "Hide" : "Show";
    });
}

// Redirect according to ExamGuard role
function redirectUser(role) {
    const destinations = {
        candidate: "candidate-dashboard.html",
        invigilator: "invigilator-dashboard.html",
        administrator: "admin-dashboard.html"
    };

    window.location.href = destinations[role] || "login.html";
}

// Normal email/password login
loginForm.addEventListener("submit", async (event) => {
    event.preventDefault();

    const role = document.getElementById("role").value;
    const email = document.getElementById("email").value.trim();
    const password = passwordInput.value;

    if (!role) {
        loginMessage.textContent = "Please select your role.";
        return;
    }

    const button = loginForm.querySelector('button[type="submit"]');
    button.disabled = true;
    loginMessage.textContent = "Signing in...";

    try {
        const response = await fetch(`${API_BASE}/auth/login`, {
            method: "POST",
            headers: {
                "Content-Type": "application/json"
            },
            body: JSON.stringify({ email, password, role })
        });

        const data = await response.json();

        if (!response.ok) {
            throw new Error(data.detail || "Login failed");
        }

        localStorage.setItem("examguard_access_token", data.access_token);
        localStorage.setItem("examguard_user", JSON.stringify(data.user));

        redirectUser(data.user.role);

    } catch (error) {
        loginMessage.textContent =
            error.message || "Unable to connect to the server.";
    } finally {
        button.disabled = false;
    }
});


// Google login callback
async function handleGoogleLogin(response) {
    const selectedRole = document.getElementById("role").value;

    if (selectedRole && selectedRole !== "candidate") {
        loginMessage.textContent =
            "Google sign-in is available for candidates only.";
        return;
    }

    loginMessage.textContent = "Verifying your Google account...";

    try {
        const result = await fetch(`${API_BASE}/auth/google`, {
            method: "POST",
            headers: {
                "Content-Type": "application/json"
            },
            body: JSON.stringify({
                id_token: response.credential
            })
        });

        const data = await result.json();

        if (!result.ok) {
            throw new Error(data.detail || "Google login failed");
        }

        localStorage.setItem("examguard_access_token", data.access_token);
        localStorage.setItem("examguard_user", JSON.stringify(data.user));

        redirectUser(data.user.role);

    } catch (error) {
        loginMessage.textContent =
            error.message || "Google sign-in failed. Please try again.";
    }
}


// Load Google Identity Services
function initializeGoogleSignIn() {
    if (!window.google || !window.google.accounts) {
        loginMessage.textContent =
            "Google sign-in could not load. Please refresh the page.";
        return;
    }

    google.accounts.id.initialize({
        client_id: GOOGLE_CLIENT_ID,
        callback: handleGoogleLogin
    });

    google.accounts.id.renderButton(
        googleButton,
        {
            type: "standard",
            theme: "outline",
            size: "large",
            text: "continue_with",
            shape: "rect",
            logo_alignment: "left",
            width: 320
        }
    );
}


// Load the Google script only once
function loadGoogleScript() {
    const script = document.createElement("script");

    script.src = "https://accounts.google.com/gsi/client";
    script.async = true;
    script.defer = true;

    script.onload = initializeGoogleSignIn;

    script.onerror = () => {
        loginMessage.textContent =
            "Unable to load Google sign-in. Check your internet connection.";
    };

    document.head.appendChild(script);
}

loadGoogleScript();


// =====================================
// EXAMGUARD FORGOT PASSWORD WITH OTP
// =====================================

const forgotLink = document.getElementById("forgotPasswordLink");

if (forgotLink) {

    // Create the reset password popup
    const modal = document.createElement("div");

    modal.id = "forgotPasswordModal";

    modal.innerHTML = `
        <div class="reset-box">

            <button type="button" id="closeReset"
                class="reset-close">&times;</button>

            <h2>Reset Password</h2>

            <p id="resetMessage">
                Enter your registered candidate email address.
            </p>

            <div id="requestOtpSection">

                <input
                    type="email"
                    id="resetEmail"
                    placeholder="Enter your email address"
                    required
                >

                <button type="button" id="sendOtpButton">
                    Send OTP
                </button>

            </div>

            <div id="verifyOtpSection" style="display:none">

                <input
                    type="text"
                    id="resetOtp"
                    placeholder="Enter 6-digit OTP"
                    maxlength="6"
                    inputmode="numeric"
                >

                <input
                    type="password"
                    id="newPassword"
                    placeholder="Enter new password (minimum 8 characters)"
                >

                <input
                    type="password"
                    id="confirmPassword"
                    placeholder="Confirm new password"
                >

                <button type="button" id="resetPasswordButton">
                    Reset Password
                </button>

                <button type="button" id="resendOtpButton"
                    class="resend-button">
                    Resend OTP
                </button>

            </div>

        </div>
    `;

    document.body.appendChild(modal);

    const style = document.createElement("style");

    style.textContent = `
        #forgotPasswordModal {
            position:fixed;
            inset:0;
            background:rgba(10,35,38,.65);
            display:none;
            align-items:center;
            justify-content:center;
            z-index:9999;
            padding:20px;
        }

        .reset-box {
            background:white;
            width:100%;
            max-width:420px;
            padding:30px;
            border-radius:16px;
            position:relative;
            color:#173d40;
        }

        .reset-box h2 {
            margin-top:0;
        }

        .reset-box p {
            color:#71827d;
            line-height:1.5;
        }

        .reset-box input {
            display:block;
            width:100%;
            padding:13px;
            margin:12px 0;
            border:1px solid #dce6e1;
            border-radius:8px;
            font:inherit;
            box-sizing:border-box;
        }

        .reset-box button {
            width:100%;
            padding:13px;
            background:#1d7775;
            color:white;
            border:0;
            border-radius:8px;
            font-weight:700;
            cursor:pointer;
            margin-top:8px;
        }

        .reset-box button:disabled {
            opacity:.6;
            cursor:not-allowed;
        }

        .reset-box .reset-close {
            position:absolute;
            right:15px;
            top:10px;
            width:auto;
            background:none;
            color:#173d40;
            font-size:25px;
            padding:0 8px;
        }

        .reset-box .resend-button {
            background:#edf4f1;
            color:#285b59;
        }
    `;

    document.head.appendChild(style);

    const resetModal = document.getElementById(
        "forgotPasswordModal"
    );

    const resetMessage = document.getElementById("resetMessage");

    const requestSection = document.getElementById(
        "requestOtpSection"
    );

    const verifySection = document.getElementById(
        "verifyOtpSection"
    );

    let lastOtpRequest = 0;

    forgotLink.addEventListener("click", (event) => {
        event.preventDefault();

        resetModal.style.display = "flex";
        resetMessage.textContent =
            "Enter your registered candidate email address.";
    });

    document.getElementById("closeReset").onclick = () => {
        resetModal.style.display = "none";
    };

    // Request OTP
    async function requestOtp() {

        const email = document.getElementById("resetEmail")
            .value.trim().toLowerCase();

        if (!email) {
            resetMessage.textContent = "Please enter your email.";
            return;
        }

        const button = document.getElementById("sendOtpButton");
        button.disabled = true;
        resetMessage.textContent = "Sending OTP...";

        try {

            const response = await fetch(
                `${API_BASE}/auth/forgot-password`,
                {
                    method: "POST",
                    headers: {
                        "Content-Type": "application/json"
                    },
                    body: JSON.stringify({ email })
                }
            );

            const data = await response.json();

            if (!response.ok) {
                throw new Error(data.detail || "Unable to send OTP.");
            }

            lastOtpRequest = Date.now();

            requestSection.style.display = "none";
            verifySection.style.display = "block";

            resetMessage.textContent =
                "If this is an eligible account, an OTP will be sent. Check your email.";

        } catch (error) {

            resetMessage.textContent = error.message;

        } finally {

            button.disabled = false;

        }
    }

    document.getElementById("sendOtpButton").onclick = requestOtp;

    // Verify OTP and reset password
    document.getElementById("resetPasswordButton").onclick =
        async () => {

            const email = document.getElementById("resetEmail")
                .value.trim().toLowerCase();

            const otp = document.getElementById("resetOtp").value.trim();

            const password = document.getElementById("newPassword").value;

            const confirm = document.getElementById("confirmPassword").value;

            if (!/^\d{6}$/.test(otp)) {
                resetMessage.textContent =
                    "Please enter a valid six-digit OTP.";
                return;
            }

            if (password.length < 8) {
                resetMessage.textContent =
                    "Password must contain at least 8 characters.";
                return;
            }

            if (password !== confirm) {
                resetMessage.textContent =
                    "Passwords do not match.";
                return;
            }

            const button = document.getElementById(
                "resetPasswordButton"
            );

            button.disabled = true;
            resetMessage.textContent = "Verifying OTP...";

            try {

                const response = await fetch(
                    `${API_BASE}/auth/reset-password`,
                    {
                        method: "POST",
                        headers: {
                            "Content-Type": "application/json"
                        },
                        body: JSON.stringify({
                            email,
                            otp,
                            new_password: password
                        })
                    }
                );

                const data = await response.json();

                if (!response.ok) {
                    throw new Error(
                        data.detail || "Password reset failed."
                    );
                }

                resetMessage.textContent =
                    "Password reset successfully! You can now log in.";

                requestSection.style.display = "none";
                verifySection.style.display = "none";

                setTimeout(() => {
                    resetModal.style.display = "none";
                    window.location.reload();
                }, 2000);

            } catch (error) {

                resetMessage.textContent = error.message;

            } finally {

                button.disabled = false;

            }
        };

    // Resend OTP
    document.getElementById("resendOtpButton").onclick = async () => {

        const seconds = Math.ceil(
            60 - (Date.now() - lastOtpRequest) / 1000
        );

        if (seconds > 0) {
            resetMessage.textContent =
                `Please wait ${seconds} seconds before requesting another OTP.`;
            return;
        }

        await requestOtp();
    };
}
