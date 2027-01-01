
const API = (window.EXAMGUARD_API_BASE || "http://127.0.0.1:8000");

// ======================================
// FORM ELEMENTS
// ======================================

const form = document.getElementById("registerForm");
const msg = document.getElementById("registerMessage");

const role = document.getElementById("accountRole");

const fullName = document.getElementById("fullName");
const email = document.getElementById("email");
const password = document.getElementById("password");
const confirmPassword = document.getElementById("confirmPassword");

// ======================================
// CAMERA ELEMENTS
// ======================================

const video = document.getElementById("cameraPreview");
const canvas = document.getElementById("photoCanvas");
const photoPreview = document.getElementById("photoPreview");
const photoStatus = document.getElementById("photoStatus");

const enableCameraBtn = document.getElementById("enableCamera");
const capturePhotoBtn = document.getElementById("capturePhoto");

// ======================================
// VARIABLES
// ======================================

let stream = null;
let photoData = null;
let isSubmitting = false;


// ======================================
// STOP CAMERA
// ======================================

function stopCamera() {

    if (stream) {

        stream.getTracks().forEach(track => {
            track.stop();
        });

        stream = null;
    }

    video.srcObject = null;
    video.style.display = "none";

    capturePhotoBtn.disabled = true;
}


// ======================================
// CLEAR CAPTURED PHOTO
// ======================================

function clearPhoto() {

    photoData = null;

    photoPreview.src = "";
    photoPreview.style.display = "none";

    photoStatus.textContent =
        "Allow camera access, then capture a clear face photo.";

}


// ======================================
// ACCOUNT ROLE CHANGE
// ======================================

role.addEventListener("change", function () {

    stopCamera();
    clearPhoto();

    if (role.value === "candidate") {

        enableCameraBtn.disabled = false;

        photoStatus.textContent =
            "Enable the camera and capture your registration photo.";

    } else {

        enableCameraBtn.disabled = true;

        photoStatus.textContent =
            "Registration photo is required only for candidates.";

    }

});


// ======================================
// ENABLE CAMERA
// ======================================

enableCameraBtn.addEventListener("click", async function () {

    try {

        if (role.value !== "candidate") {
            return;
        }

        // Stop any previously active camera
        stopCamera();

        clearPhoto();

        photoStatus.textContent = "Starting camera...";

        // Check browser camera support
        if (!navigator.mediaDevices ||
            !navigator.mediaDevices.getUserMedia) {

            throw new Error(
                "Camera is not supported. Please use localhost or HTTPS."
            );

        }

        // Request camera permission
        stream = await navigator.mediaDevices.getUserMedia({

            video: {
                facingMode: "user",
                width: { ideal: 1280 },
                height: { ideal: 720 }
            },

            audio: false

        });

        // Display live camera
        video.srcObject = stream;

        video.style.display = "block";

        // Wait for camera video to become ready
        await new Promise((resolve, reject) => {

            video.onloadedmetadata = resolve;

            video.onerror = () => {
                reject(new Error("Unable to load camera preview."));
            };

        });

        await video.play();

        // Enable capture button
        capturePhotoBtn.disabled = false;

        photoStatus.textContent =
            "Camera enabled. Position your face and capture a photo.";

        enableCameraBtn.textContent = "Restart camera";

    }

    catch (error) {

        stopCamera();

        photoStatus.textContent =
            error.message || "Camera access failed.";

        console.error("Camera error:", error);

    }

});


// ======================================
// CAPTURE REGISTRATION PHOTO
// ======================================

capturePhotoBtn.addEventListener("click", function () {

    // Check camera availability
    if (!stream || !video.videoWidth || !video.videoHeight) {

        photoStatus.textContent =
            "Please enable the camera before capturing a photo.";

        return;

    }

    try {

        // Set canvas dimensions
        canvas.width = video.videoWidth;
        canvas.height = video.videoHeight;

        const context = canvas.getContext("2d");

        // Capture camera frame
        context.drawImage(
            video,
            0,
            0,
            canvas.width,
            canvas.height
        );

        // Convert captured image to Base64
        photoData = canvas.toDataURL("image/jpeg", 0.85);

        // Display captured photo
        photoPreview.src = photoData;

        photoPreview.style.display = "block";

        photoStatus.textContent =
            "Photo captured successfully.";

        // Stop camera after capturing
        stopCamera();

        enableCameraBtn.textContent = "Retake photo";

    }

    catch (error) {

        photoData = null;

        photoStatus.textContent =
            "Unable to capture photo. Please try again.";

        console.error("Photo capture error:", error);

    }

});


// ======================================
// CREATE ACCOUNT
// ======================================

form.addEventListener("submit", async function (e) {

    e.preventDefault();

    if (isSubmitting) {
        return;
    }

    msg.textContent = "";

    // Get form values
    const nameValue = fullName.value.trim();
    const emailValue = email.value.trim();
    const passwordValue = password.value;
    const confirmPasswordValue = confirmPassword.value;
    const selectedRole = role.value;


    // ==================================
    // VALIDATION
    // ==================================

    if (!nameValue || !emailValue ||
        !passwordValue || !confirmPasswordValue) {

        msg.textContent = "Please fill in all required fields.";

        return;

    }

    if (passwordValue.length < 8) {

        msg.textContent =
            "Password must contain at least 8 characters.";

        return;

    }

    if (passwordValue !== confirmPasswordValue) {

        msg.textContent = "Passwords do not match.";

        return;

    }

    // Candidate photo validation
    if (selectedRole === "candidate" && !photoData) {

        photoStatus.textContent =
            "Please capture your registration photo before creating your account.";

        return;

    }


    // ==================================
    // REGISTRATION REQUEST
    // ==================================

    isSubmitting = true;

    const submitButton = form.querySelector(
        'button[type="submit"]'
    );

    submitButton.disabled = true;

    msg.textContent = "Creating account...";

    try {

        const body = {

            full_name: nameValue,

            email: emailValue,

            password: passwordValue,

            role: selectedRole

        };


        const response = await fetch(
            API + "/auth/register",
            {

                method: "POST",

                headers: {
                    "Content-Type": "application/json"
                },

                body: JSON.stringify(body)

            }
        );


        const data = await response.json();


        if (!response.ok) {

            throw new Error(
                data.detail || "Registration failed."
            );

        }


        // ==================================
        // PHOTO UPLOAD
        // ==================================

        if (photoData) {

            msg.textContent =
                "Account created. Uploading registration photo...";


            // Login to obtain access token
            const loginResponse = await fetch(
                API + "/auth/login",
                {

                    method: "POST",

                    headers: {
                        "Content-Type": "application/json"
                    },

                    body: JSON.stringify({

                        email: emailValue,

                        password: passwordValue,

                        role: selectedRole

                    })

                }
            );


            const loginData = await loginResponse.json();


            if (!loginResponse.ok) {

                throw new Error(
                    "Account created, but login failed: " +
                    (loginData.detail || "Unable to authenticate.")
                );

            }


            // Check access token
            if (!loginData.access_token) {

                throw new Error(
                    "Account created, but access token was not received."
                );

            }


            // Upload registration photo
            const photoResponse = await fetch(
                API + "/profile/photo",
                {

                    method: "POST",

                    headers: {

                        "Authorization":
                            "Bearer " + loginData.access_token,

                        "Content-Type": "application/json"

                    },

                    body: JSON.stringify({

                        image_data: photoData

                    })

                }
            );


            const photoResult = await photoResponse.json();


            if (!photoResponse.ok) {

                throw new Error(
                    "Account created, but photo upload failed: " +
                    (photoResult.detail || "Unable to save photograph.")
                );

            }

        }


        // ==================================
        // SUCCESS
        // ==================================

        stopCamera();

        msg.textContent =
            "Account created successfully! Redirecting to login...";

        photoStatus.textContent =
            "Registration completed successfully.";

        // Clear captured photo
        photoData = null;

        photoPreview.src = "";
        photoPreview.style.display = "none";

        setTimeout(function () {

            window.location.href = "login.html";

        }, 1500);


    }

    catch (error) {

        msg.textContent = error.message;

        console.error("Registration error:", error);

    }

    finally {

        isSubmitting = false;

        submitButton.disabled = false;

    }

});


// ======================================
// CLEANUP WHEN PAGE IS CLOSED
// ======================================

window.addEventListener("beforeunload", function () {

    stopCamera();

});
