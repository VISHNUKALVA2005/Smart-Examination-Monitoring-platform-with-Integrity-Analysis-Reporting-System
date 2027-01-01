
/* =====================================================
   EXAMGUARD - CANDIDATE EXAMINATION
   ===================================================== */

const API = (window.EXAMGUARD_API_BASE || "http://127.0.0.1:8000");

const token = localStorage.getItem("examguard_access_token");

const auth = {
    "Authorization": "Bearer " + token,
    "Content-Type": "application/json"
};

const el = id => document.getElementById(id);


/* =====================================================
   GLOBAL VARIABLES
   ===================================================== */

let activeExam = null;
let sessionId = null;
let status = "not_started";

let currentIndex = 0;
let seconds = 0;

let tick = null;

let pendingExamId = null;
let existingSession = false;
let examCameraReady = false;


/* =====================================================
   EXAMGUARD – EXAMINATION MONITORING
   =====================================================

   BROWSER/PAGE-LEVEL MONITORING
   ──────────────────────────────
   We track document.visibilitychange (the most reliable
   cross-browser signal), supplemented by window blur/focus
   events (for same-tab focus shifts) and the beforeunload /
   pagehide event (for navigation away).

   NOTE ON pagehide LIMITATIONS:
   pagehide is not guaranteed to fire in all browsers or in
   all navigation scenarios (back/forward cache, mobile Safari
   crash). We therefore use document.visibilitychange as the
   primary page-leave signal and fall back to window.blur only
   when the page is still visible.  We do NOT exclusively rely
   on pagehide or beforeunload for PAGE_LEAVE.

   WEBCAM FACE PRESENCE MONITORING
   ────────────────────────────────
   OpenCV Haar Cascade on the backend checks whether a face IS
   PRESENT in the captured frame. This is face presence
   detection ONLY – it does NOT perform identity verification
   or comparison against the registration photo.

   Frames are captured at a controlled interval
   (WEBCAM_INTERVAL_MS) to avoid excessive CPU and network
   usage. Camera permission denial is handled gracefully with
   a warning badge and no further attempts.

   All monitoring events are logged to POST /sessions/{id}/events
   or POST /sessions/{id}/webcam-check only while the session
   status is "in_progress". Listeners are attached after the
   session is confirmed active and torn down on pause, submit,
   or page unload.
   ===================================================== */

/* -- Monitoring state -------------------------------- */
let monitoringActive = false;
let cameraStream = null;
let cameraRequestPromise = null;
let webcamInterval = null;
let lastInteractionTime = 0;
let pageHidden = false;

/* =====================================================
   CANDIDATE SUSPICIOUS ACTIVITY POPUPS
   ===================================================== */

const suspiciousActivityCounts = {};

const suspiciousActivityMessages = {
    TAB_SWITCH: "Tab Switch Detected!",
    FOCUS_LOST: "Focus Loss Detected!",
    FULLSCREEN_EXIT: "Fullscreen Exit Detected!",
    PAGE_LEAVE: "Exam Page Leave Detected!",
    FACE_ABSENT: "Face Not Detected!"
};

function showSuspiciousPopup(eventType) {
    const message = suspiciousActivityMessages[eventType];

    // Ignore events that are not suspicious activities.
    if (!message) return;

    // Increase the count for this activity.
    suspiciousActivityCounts[eventType] =
        (suspiciousActivityCounts[eventType] || 0) + 1;

    let container = document.getElementById(
        "suspiciousPopupContainer"
    );

    if (!container) {
        container = document.createElement("div");
        container.id = "suspiciousPopupContainer";

        container.style.cssText = `
            position: fixed;
            top: 20px;
            right: 20px;
            z-index: 99999;
            display: flex;
            flex-direction: column;
            gap: 10px;
            width: 300px;
            max-width: calc(100vw - 40px);
            pointer-events: none;
        `;

        document.body.appendChild(container);
    }

    const popup = document.createElement("div");

    popup.style.cssText = `
        background: #fff1f0;
        color: #991b1b;
        border-left: 5px solid #dc2626;
        border-radius: 8px;
        padding: 14px 16px;
        box-shadow: 0 4px 15px rgba(0,0,0,0.18);
        font-family: Arial, sans-serif;
        animation: suspiciousPopupIn 0.25s ease;
    `;

    const heading = document.createElement("div");
    heading.textContent = message;
    heading.style.cssText = `
        font-weight: bold;
        font-size: 15px;
        margin-bottom: 6px;
    `;

    const count = document.createElement("div");
    count.textContent =
        "Count: " + suspiciousActivityCounts[eventType];

    count.style.cssText = `
        font-size: 14px;
        font-weight: 600;
    `;

    popup.appendChild(heading);
    popup.appendChild(count);
    container.appendChild(popup);

    // Remove this notification after 4 seconds.
    setTimeout(() => {
        popup.remove();

        if (container && container.children.length === 0) {
            container.remove();
        }
    }, 4000);
}

// Add popup animation once.
if (!document.getElementById("suspiciousPopupStyle")) {
    const style = document.createElement("style");
    style.id = "suspiciousPopupStyle";

    style.textContent = `
        @keyframes suspiciousPopupIn {
            from {
                opacity: 0;
                transform: translateX(30px);
            }
            to {
                opacity: 1;
                transform: translateX(0);
            }
        }
    `;

    document.head.appendChild(style);
}

/* -- Monitoring configuration ------------------------ */
const WEBCAM_INTERVAL_MS  = 5000;  // capture frame every 20 seconds
const INTERACTION_THROTTLE_MS = 10000; // USER_INTERACTION at most every 10 s

/* -- Hidden video/canvas for webcam capture ---------- */
let _monitorVideo = null;
let _monitorCanvas = null;

async function getCandidateCamera() {
    if (
        cameraStream &&
        cameraStream.getVideoTracks().some(
            track => track.readyState === "live"
        )
    ) {
        return cameraStream;
    }

    if (cameraRequestPromise) {
        return cameraRequestPromise;
    }

    cameraRequestPromise = navigator.mediaDevices.getUserMedia({
        video: {
            width: { ideal: 640 },
            height: { ideal: 480 },
            facingMode: "user"
        },
        audio: false
    });

    try {
        cameraStream = await cameraRequestPromise;
        return cameraStream;
    } finally {
        cameraRequestPromise = null;
    }
}

function _ensureMonitorElements() {
    if (!_monitorVideo) {
        _monitorVideo = document.createElement("video");
        _monitorVideo.setAttribute("autoplay", "");
        _monitorVideo.setAttribute("playsinline", "");
        _monitorVideo.setAttribute("muted", "");
        _monitorVideo.style.cssText = "position:absolute;width:1px;height:1px;opacity:0;pointer-events:none;";
        document.body.appendChild(_monitorVideo);
    }
    if (!_monitorCanvas) {
        _monitorCanvas = document.createElement("canvas");
        _monitorCanvas.style.cssText = "position:absolute;width:1px;height:1px;opacity:0;pointer-events:none;";
        document.body.appendChild(_monitorCanvas);
    }
}

/* =====================================================
   MONITORING – LOG EVENT HELPER
   ===================================================== */

async function logMonitoringEvent(eventType, description) {
    if (!sessionId || status !== "in_progress") return;

    // Show a candidate popup for every suspicious occurrence.
    showSuspiciousPopup(eventType);

    try {
        const data = await call(`/sessions/${sessionId}/events`, "POST", {
            event_type: eventType,
            description: description
        });

        if (data.auto_submitted && data.submission) {
            handleAutomaticSubmission(data.submission);
        }
    } catch (_) {
        // Monitoring errors must never disrupt the exam.
    }
}

/* =====================================================
   MONITORING – BROWSER/PAGE LIFECYCLE LISTENERS
   ===================================================== */

function handleVisibilityChange() {
    if (!monitoringActive) return;

    if (document.hidden) {
        pageHidden = true;
        logMonitoringEvent("PAGE_LEAVE", "Examination page hidden via visibilitychange");
        logMonitoringEvent("TAB_SWITCH", "Browser tab switched or page hidden during examination");
    } else {
        if (pageHidden) {
            pageHidden = false;
            logMonitoringEvent("PAGE_RETURN", "Candidate returned to examination page");
        }
        logMonitoringEvent("FOCUS_GAINED", "Examination window regained visibility");
    }
}

function handleWindowBlur() {
    if (!monitoringActive) return;
    // Only log FOCUS_LOST if the page is still visible (focus moved to another
    // element or browser UI, not another tab – visibilitychange handles that).
    if (!document.hidden) {
        logMonitoringEvent("FOCUS_LOST", "Examination window lost focus");
    }
}

function handleWindowFocus() {
    if (!monitoringActive) return;
    if (!document.hidden && !pageHidden) {
        logMonitoringEvent("FOCUS_GAINED", "Examination window regained focus");
    }
}

function handlePageHide() {
    // pagehide fires for navigation / tab close but is not fully reliable.
    // Log PAGE_LEAVE here as a supplementary signal only if not already hidden.
    if (monitoringActive && !pageHidden) {
        pageHidden = true;
        logMonitoringEvent("PAGE_LEAVE", "Candidate navigated away from examination page (pagehide)");
    }
}

function handleUserInteraction() {
    if (!monitoringActive) return;
    const now = Date.now();
    if (now - lastInteractionTime >= INTERACTION_THROTTLE_MS) {
        lastInteractionTime = now;
        logMonitoringEvent("USER_INTERACTION", "Candidate interaction detected on examination page");
    }
}

function handleFullscreenChange() {
    if (!monitoringActive || status !== "in_progress") return;

    if (!document.fullscreenElement) {
        logMonitoringEvent(
            "FULLSCREEN_EXIT",
            "Candidate exited fullscreen mode during examination"
        );

        say("Warning: You exited fullscreen mode.");
    }
}

function attachMonitoringListeners() {
    document.addEventListener("visibilitychange", handleVisibilityChange);
    window.addEventListener("blur", handleWindowBlur);
    window.addEventListener("focus", handleWindowFocus);
    window.addEventListener("pagehide", handlePageHide);
    document.addEventListener("click", handleUserInteraction, { passive: true });
    document.addEventListener("keydown", handleUserInteraction, { passive: true });
    document.addEventListener("scroll", handleUserInteraction, { passive: true });
    document.addEventListener("fullscreenchange", handleFullscreenChange);
}

function detachMonitoringListeners() {
    document.removeEventListener("visibilitychange", handleVisibilityChange);
    window.removeEventListener("blur", handleWindowBlur);
    window.removeEventListener("focus", handleWindowFocus);
    window.removeEventListener("pagehide", handlePageHide);
    document.removeEventListener("click", handleUserInteraction);
    document.removeEventListener("keydown", handleUserInteraction);
    document.removeEventListener("scroll", handleUserInteraction);
    document.removeEventListener("fullscreenchange", handleFullscreenChange);
}

/* =====================================================
   MONITORING – WEBCAM FACE PRESENCE CAPTURE
   (face presence detection only; not identity verification)
   ===================================================== */

async function sendWebcamFrame() {
    if (!monitoringActive || !cameraStream || !sessionId || status !== "in_progress") return;

    const liveTrack = cameraStream.getVideoTracks().some(
        track => track.readyState === "live"
    );
    if (!liveTrack) {
        await logMonitoringEvent(
            "FACE_ABSENT",
            "Camera feed is unavailable or disconnected during the examination"
        );
        return;
    }

    const video = _monitorVideo;
    if (!video || !video.videoWidth || !video.videoHeight) return;

    try {
        const canvas = _monitorCanvas;
        canvas.width = Math.min(video.videoWidth, 320);
        canvas.height = Math.min(video.videoHeight, 240);
        const ctx = canvas.getContext("2d");
        ctx.drawImage(video, 0, 0, canvas.width, canvas.height);
        const imageData = canvas.toDataURL("image/jpeg", 0.6);

        const data = await call(`/sessions/${sessionId}/webcam-check`, "POST", {
            image_data: imageData
        });

        // Show popup whenever the webcam detects no face.
if (data.event_type === "FACE_ABSENT") {
    showSuspiciousPopup("FACE_ABSENT");
}

        const faceWarning = el("faceWarning");
        const cameraStatus = el("cameraPreviewStatus");

        if (faceWarning) {
            faceWarning.hidden = Boolean(data.face_detected);
        }

        if (cameraStatus) {
            cameraStatus.textContent = data.face_detected
                ? "Face detected · Camera active"
                : "Face not detected · Please stay in camera view";
            cameraStatus.style.color = data.face_detected ? "#16803c" : "#b42318";
        }

        if (data.auto_submitted) {
            handleAutomaticSubmission({
                submission_reason: data.submission_reason
            });
        }
    } catch (error) {
        // Monitoring errors must not crash the exam, but they must be visible.
        console.error("Webcam frame check failed:", error);
        const warning = el("faceWarning");
        const cameraStatus = el("cameraPreviewStatus");
        if (warning) {
            warning.hidden = false;
            warning.textContent = "Camera check failed. Please check that your camera is connected and permitted.";
        }
        if (cameraStatus) {
            cameraStatus.textContent = "Camera check unavailable";
            cameraStatus.style.color = "#b42318";
        }
    }
}


async function startWebcamMonitoring() {
    const preview = el("candidateCameraPreview");

    if (!cameraStream || !cameraStream.getVideoTracks().some(
        track => track.readyState === "live"
    )) {
        throw new Error("Camera stream is not active.");
    }

    if (!preview) {
        throw new Error("Camera preview element was not found.");
    }

    preview.autoplay = true;
    preview.playsInline = true;
    preview.muted = true;
    preview.srcObject = cameraStream;

    cameraStream.getVideoTracks().forEach(track => {
        track.addEventListener("ended", () => {
            const warning = el("faceWarning");
            const cameraStatus = el("cameraPreviewStatus");
            if (warning) {
                warning.hidden = false;
                warning.textContent = "Camera disconnected. Reconnect the camera to continue monitoring.";
            }
            if (cameraStatus) {
                cameraStatus.textContent = "Camera disconnected";
                cameraStatus.style.color = "#b42318";
            }
            logMonitoringEvent(
                "FACE_ABSENT",
                "Camera stream ended during the examination"
            );
        }, { once: true });
    });

    if (preview.readyState < 1) {
        await new Promise((resolve, reject) => {
            preview.onloadedmetadata = resolve;
            preview.onerror = reject;
        });
    }

    await preview.play();

    _monitorVideo = preview;

    if (!_monitorCanvas) {
        _monitorCanvas = document.createElement("canvas");
    }

    if (webcamInterval) {
        clearInterval(webcamInterval);
    }

    el("cameraPreviewStatus").textContent = "Camera active";

    await sendWebcamFrame();

    webcamInterval = setInterval(
        sendWebcamFrame,
        WEBCAM_INTERVAL_MS
    );
}


function stopWebcamMonitoring() {
    if (webcamInterval) {
        clearInterval(webcamInterval);
        webcamInterval = null;
    }
    if (cameraStream) {
        cameraStream.getTracks().forEach(t => t.stop());
        cameraStream = null;
    }
    if (_monitorVideo) {
        _monitorVideo.srcObject = null;
    }
    _updateMonitorBadge("camera", "⬜", "Camera stopped", "#71827d");

    if (el("candidateCameraPreview")) {
    el("candidateCameraPreview").srcObject = null;
}
}

/* =====================================================
   MONITORING – STATUS BADGE HELPER
   ===================================================== */

function _updateMonitorBadge(type, icon, text, color) {
    const badgeId = type === "camera" ? "monitorCameraBadge" : "monitorPageBadge";
    const badge = document.getElementById(badgeId);
    if (badge) {
        badge.textContent = `${icon} ${text}`;
        badge.style.color = color || "#173D40";
    }
}

/* =====================================================
   MONITORING – START / STOP
   ===================================================== */


async function startMonitoring() {
    if (monitoringActive) return;

    monitoringActive = true;
    pageHidden = document.hidden;
    lastInteractionTime = 0;

    attachMonitoringListeners();

    try {
        await startWebcamMonitoring();
    } catch (error) {
        console.error("Webcam monitoring failed:", error);
        el("cameraPreviewStatus").textContent = error.message;
        if (el("faceWarning")) {
            el("faceWarning").hidden = false;
            el("faceWarning").textContent = "Camera monitoring unavailable. Please check camera permission.";
        }
    }

    _updateMonitorBadge(
        "page",
        "🟢",
        "Page monitored",
        "#2a7a4e"
    );
}


function stopMonitoring() {
    if (!monitoringActive) return;
    monitoringActive = false;
    detachMonitoringListeners();
    stopWebcamMonitoring();
    _updateMonitorBadge("page", "⬜", "Monitoring stopped", "#71827d");
}

let answers = {};
let markedQuestions = new Set();

let pendingSave = Promise.resolve(true);

let saving = false;
let navigating = false;
let submitting = false;

function handleAutomaticSubmission(submission) {
    if (status === "submitted") return;

    status = "submitted";

    clearInterval(tick);
    stopMonitoring();

    const reason = submission.submission_reason ||
        "Your examination was automatically submitted due to a monitoring rule.";

    const hasScore = submission.score !== undefined;

    const percentage = hasScore && submission.total_marks > 0
        ? Math.round((submission.score / submission.total_marks) * 100)
        : null;

    el("questionArea").innerHTML = "";
    el("reviewPanel").hidden = true;

    [
        "previousQuestion",
        "nextQuestion",
        "markReview",
        "reviewAll",
        "pauseExam",
        "resumeExam",
        "submitExam"
    ].forEach(id => {
        el(id).hidden = true;
    });

    el("resultSummary").hidden = false;
    el("resultSummary").innerHTML = `
        <h2>Examination Automatically Submitted</h2>
        <p><b>Reason:</b> ${safe(reason)}</p>
        ${hasScore ? `
            <h3>Score: ${submission.score} / ${submission.total_marks}</h3>
            <p>Percentage: ${percentage}%</p>
            <p>Questions answered: ${submission.answered} / ${submission.total_questions}</p>
        ` : `
            <p>Your result is available in the Candidate Dashboard.</p>
        `}
        <button type="button" id="dashboardButton">
            Return to Candidate Dashboard
        </button>
    `;

    say("Your examination has been automatically submitted.");

    el("dashboardButton").addEventListener("click", () => {
        location.href = "candidate-dashboard.html";
    });
}


/* =====================================================
   API REQUEST FUNCTION
   ===================================================== */

async function call(path, method = "GET", body = null) {

    const response = await fetch(API + path, {
        method,
        headers: auth,
        ...(body !== null
            ? { body: JSON.stringify(body) }
            : {})
    });

    let data = {};

    try {
        data = await response.json();
    } catch {
        // Response did not contain JSON.
    }

    if (!response.ok) {

        const detail = Array.isArray(data.detail)
            ? data.detail.map(item => item.msg || JSON.stringify(item)).join("; ")
            : data.detail;

        throw new Error(detail || "Request failed");
    }

    return data;
}


/* =====================================================
   HELPER FUNCTIONS
   ===================================================== */

function say(message) {
    el("examMessage").textContent = message;
}


function safe(value) {

    return String(value ?? "").replace(/[&<>"']/g, char => ({
        "&": "&amp;",
        "<": "&lt;",
        ">": "&gt;",
        '"': "&quot;",
        "'": "&#39;"
    }[char]));
}


function formatTime(value) {

    const minutes = Math.floor(value / 60);
    const remainingSeconds = value % 60;

    return String(minutes).padStart(2, "0")
        + ":"
        + String(remainingSeconds).padStart(2, "0");
}


/* =====================================================
   TIMER
   ===================================================== */

function updateTimer() {

    el("examTimer").textContent = formatTime(seconds);
}


function runTimer() {

    clearInterval(tick);

    updateTimer();

    tick = setInterval(async () => {

        if (status !== "in_progress") return;

        seconds = Math.max(0, seconds - 1);

        updateTimer();

        if (seconds === 0) {

            clearInterval(tick);

            say("Time is up. Submitting your examination...");

            await submitExam(true);
        }

    }, 1000);
}


/* =====================================================
   RESTORE ACTIVE EXAMINATION
   ===================================================== */

function updateInstructionStartButton() {
    const button = el("startExamFromInstructions");
    if (button) {
        button.disabled = !(
            el("instructionsAccepted")?.checked && examCameraReady
        );
    }
}

async function prepareInstructionCamera() {
    const preview = el("instructionCameraPreview");
    const cameraStatus = el("instructionCameraStatus");

    try {
        if (!navigator.mediaDevices?.getUserMedia) {
            throw new Error(
                "Camera is not supported. Use localhost or HTTPS."
            );
        }

        if (!preview || !cameraStatus) {
            throw new Error(
                "Instruction camera preview elements were not found."
            );
        }

        // Get the existing camera stream or request a new one.
        cameraStream = await getCandidateCamera();

        // Attach the camera stream to the instructions preview.
        preview.autoplay = true;
        preview.playsInline = true;
        preview.muted = true;
        preview.srcObject = cameraStream;

        // Start displaying the live camera feed.
        await preview.play();

        // Update camera status.
        cameraStatus.textContent = "Camera connected successfully.";
        examCameraReady = true;
        updateInstructionStartButton();

    } catch (error) {
        console.error("Instruction camera error:", error);

        cameraStatus.textContent =
            error.message || "Unable to connect to the camera.";

        examCameraReady = false;
        updateInstructionStartButton();
    }
}

function showExamInstructions(exam, isExistingSession = false) {
    activeExam = exam;
    existingSession = isExistingSession;

    el("instructionExamName").textContent = exam.title;
    el("instructionQuestionCount").textContent = exam.questions.length;
    el("instructionDuration").textContent =
        exam.duration_minutes + " minutes";
    el("instructionMarks").textContent = exam.total_marks;

    el("instructionsAccepted").checked = false;

    examCameraReady = Boolean(
        cameraStream && cameraStream.getVideoTracks().some(track => track.readyState === "live")
    );
    el("startExamFromInstructions").disabled = true;
    el("startExamFromInstructions").textContent =
        isExistingSession ? "Resume Examination" : "Start Examination";

    el("instructionError").textContent = "";

    // Display instructions first.
    el("examInstructionsModal").style.display = "flex";

    // Connect camera and show its preview.
    prepareInstructionCamera();
}

async function startExamAfterInstructions() {
    const button = el("startExamFromInstructions");
    const errorBox = el("instructionError");

    if (!el("instructionsAccepted").checked) return;
    if (!examCameraReady) {
        errorBox.textContent = "Camera access is required. Please allow camera permission before starting.";
        updateInstructionStartButton();
        return;
    }

    button.disabled = true;
    button.textContent = "Preparing Examination...";
    errorBox.textContent = "";

    let stream = null;

    try {
        // Check camera support.
        if (!navigator.mediaDevices?.getUserMedia) {
            throw new Error(
                "Camera access is not supported. Use localhost or HTTPS."
            );
        }

        // Enter fullscreen mode.
        if (!document.fullscreenElement) {
            await document.documentElement.requestFullscreen();
        }

        // Reuse the camera stream from the instructions modal.
        stream = await getCandidateCamera();

        if (!stream.getVideoTracks().some(
            track => track.readyState === "live"
        )) {
            throw new Error("Camera stream is not active.");
        }

        cameraStream = stream;
        examCameraReady = true;

        // Connect the camera to the main examination preview.
        const examPreview = el("candidateCameraPreview");

        if (!examPreview) {
            throw new Error("Examination camera preview was not found.");
        }

        examPreview.srcObject = cameraStream;
        examPreview.autoplay = true;
        examPreview.playsInline = true;
        examPreview.muted = true;

        await examPreview.play();

        el("cameraPreviewStatus").textContent = "Camera active";

        // Restore a paused session only after the candidate accepts
        // the instructions, enters fullscreen and reconnects the camera.
        if (existingSession && status === "paused") {
            const resumed = await call(
                `/sessions/${sessionId}/resume`,
                "POST"
            );
            status = resumed.status;
        }

        // Create a new examination session only after instructions
        // are accepted and camera access is available.
        if (!existingSession) {
            if (!pendingExamId) {
                throw new Error("No examination ID was selected.");
            }

            const started = await call(
                `/sessions/start?exam_id=${encodeURIComponent(pendingExamId)}`,
                "POST"
            );

            sessionId = started.id;
            status = started.status;
            seconds = activeExam.duration_minutes * 60;
        }

        // Close instructions and display the examination.
        el("examInstructionsModal").style.display = "none";

        el("takingTitle").textContent = activeExam.title;

        el("takingMeta").textContent =
            `${activeExam.questions.length} questions · ${activeExam.total_marks} marks`;

        renderQuestion();

        // Start timer and monitoring.
        if (status === "in_progress") {
            runTimer();
            await startMonitoring();
        }

        say("Examination started. Monitoring is active.");

    } catch (error) {
        console.error("Exam startup error:", error);

        // Keep the camera stream available for retry.
        // Do not stop it here because the instructions preview
        // uses the same stream.

        if (document.fullscreenElement) {
            await document.exitFullscreen().catch(() => {});
        }

        errorBox.textContent =
            error.message || "Unable to start the examination.";

        button.disabled = !(
            el("instructionsAccepted").checked && examCameraReady
        );

        button.textContent =
            existingSession ? "Resume Examination" : "Start Examination";
    }
}

el("instructionsAccepted").addEventListener(
    "change",
    updateInstructionStartButton
);

el("startExamFromInstructions").addEventListener(
    "click",
    startExamAfterInstructions
);



async function restoreExam() {
    if (!token) {
        location.href = "login.html";
        return;
    }

    try {
        // First check whether a new examination was selected.
        const params = new URLSearchParams(window.location.search);

    pendingExamId =
    params.get("exam_id") ||
    sessionStorage.getItem("examguard_pending_exam_id");

        if (pendingExamId) {
            activeExam = await call(
                "/examinations/" + pendingExamId
            );

            if (!activeExam.questions || !activeExam.questions.length) {
                throw new Error("This examination has no questions.");
            }

            existingSession = false;
            showExamInstructions(activeExam, false);
            return;
        }

        // If no new exam was selected, check for an existing session.
        const saved = await call("/sessions/active");

        if (!saved.active) {
            alert("Please select an examination from your dashboard.");
            location.href = "candidate-dashboard.html";
            return;
        }

        activeExam = saved.exam;
        sessionId = saved.session_id;
        status = saved.status;
        existingSession = true;
        answers = saved.answers || {};
        markedQuestions = new Set();

        const firstUnanswered = activeExam.questions.findIndex(
            question => !answers[question.id]
        );

        currentIndex = firstUnanswered === -1
            ? activeExam.questions.length - 1
            : firstUnanswered;

        const duration = activeExam.duration_minutes * 60;

        if (status === "in_progress") {
            const startedAt = new Date(
                saved.started_at.endsWith("Z")
                    ? saved.started_at
                    : saved.started_at.replace(" ", "T") + "Z"
            );

            const elapsed = Math.floor(
                (Date.now() - startedAt.getTime()) / 1000
            );

            seconds = Math.max(0, duration - elapsed);
        } else {
            seconds = duration;
        }

        if (status === "in_progress" && seconds <= 0) {
            await submitExam(true);
            return;
        }

        showExamInstructions(activeExam, true);

    } catch (error) {
        console.error("Examination loading error:", error);
        alert("Unable to load examination: " + error.message);
    }
}


/* =====================================================
   CURRENT QUESTION
   ===================================================== */

function currentQuestion() {

    if (!activeExam) return null;

    return activeExam.questions[currentIndex];
}


/* =====================================================
   SAVE ANSWER
   ===================================================== */

async function saveAnswer(question, selectedOption) {

    if (saving) return false;

    saving = true;

    // Prevent navigation while the answer is being saved.

    el("nextQuestion").disabled = true;

    el("previousQuestion").disabled = true;

    el("markReview").disabled = true;

    // Temporarily disable the MCQ options.

    el("questionArea")
        .querySelectorAll('input[name="currentAnswer"]')
        .forEach(input => {
            input.disabled = true;
        });


    try {

        await call(
            `/examinations/${activeExam.id}/sessions/${sessionId}/answers`,
            "POST",
            {
                question_id: question.id,
                selected_option: selectedOption
            }
        );

        // Update local answer only after successful API response.

        answers[question.id] = selectedOption;

        say("Answer saved successfully.");

        updateProgress();

        renderReviewGrid();

        return true;

    } catch (error) {

        say("Unable to save answer: " + error.message);

        return false;

    } finally {

        saving = false;

        el("nextQuestion").disabled =
            status !== "in_progress" || navigating;

        el("previousQuestion").disabled =
            currentIndex === 0 || navigating;

        el("markReview").disabled =
            status !== "in_progress" || navigating;

        // Re-enable MCQ options if examination is still active.

        if (status === "in_progress") {

            el("questionArea")
                .querySelectorAll('input[name="currentAnswer"]')
                .forEach(input => {
                    input.disabled = false;
                });
        }
    }
}


/* =====================================================
   PROGRESS BAR
   ===================================================== */

function updateProgress() {

    if (!activeExam) return;

    const total = activeExam.questions.length;

    const completed = Object.keys(answers).length;

    const percentage = total
        ? (completed / total) * 100
        : 0;

    el("progressFill").style.width = percentage + "%";
}


/* =====================================================
   RENDER CURRENT QUESTION
   ===================================================== */

function renderQuestion() {

    const question = currentQuestion();

    if (!question) return;

    el("reviewPanel").hidden = true;

    const selected = answers[question.id] || "";

    const optionsHTML = Object.entries(question.options)
        .map(([key, value]) => {

            return `
                <label class="mcq-option">

                    <input
                        type="radio"
                        name="currentAnswer"
                        value="${key}"
                        ${selected === key ? "checked" : ""}
                        ${status !== "in_progress" || saving ? "disabled" : ""}
                    >

                    <span>
                        <b>${key}.</b>
                        ${safe(value)}
                    </span>

                </label>
            `;

        }).join("");


    el("questionArea").innerHTML = `

        <p class="question-count">
            QUESTION ${currentIndex + 1} OF ${activeExam.questions.length}
        </p>

        <article class="exam-question">

            <h3>${safe(question.question_text)}</h3>

            <div class="mcq-options">
                ${optionsHTML}
            </div>

        </article>
    `;


    // Selecting an option ONLY saves the answer.
    // It does not change currentIndex or render another question.

    el("questionArea")
        .querySelectorAll('input[name="currentAnswer"]')
        .forEach(input => {

            input.addEventListener("change", () => {

                if (status !== "in_progress" || saving) return;

                const selectedOption = input.value;

                pendingSave = saveAnswer(
                    question,
                    selectedOption
                );

            });
        });


    // Navigation buttons.

    el("previousQuestion").disabled =
        currentIndex === 0 || saving;

    el("nextQuestion").textContent =
        currentIndex === activeExam.questions.length - 1
            ? "Finish Questions"
            : "Save & Next";

    el("nextQuestion").disabled =
        status !== "in_progress" || saving;

    el("markReview").textContent =
        markedQuestions.has(question.id)
            ? "Remove Review Mark"
            : "Mark for Review";

    el("markReview").disabled =
        status !== "in_progress" || saving;

    el("pauseExam").hidden =
        status !== "in_progress";

    el("resumeExam").hidden =
        status !== "paused";

    el("submitExam").disabled =
        !["in_progress", "paused"].includes(status);

    updateProgress();

    renderReviewGrid();
}


/* =====================================================
   NEXT QUESTION
   ===================================================== */

async function goNext() {

    if (
        status !== "in_progress" ||
        saving ||
        navigating
    ) {
        return;
    }

    navigating = true;

    el("nextQuestion").disabled = true;

    el("previousQuestion").disabled = true;

    try {

        // Wait for the current answer save to complete.

        const saved = await pendingSave;

        if (!saved) {

            say("Your answer could not be saved. Please try again.");

            return;
        }

        if (saving) {

            say("Please wait while your answer is being saved.");

            return;
        }

        const question = currentQuestion();

        if (!question) return;

        // Candidate must answer or mark the question.

        if (
            !answers[question.id] &&
            !markedQuestions.has(question.id)
        ) {

            say(
                "Please answer this question or mark it for review before proceeding."
            );

            return;
        }

        // Do not move beyond the last question.

        if (currentIndex >= activeExam.questions.length - 1) {

            say(
                "You have reached the last question. Review your answers before submitting."
            );

            return;
        }

        // Advance exactly one question.

        currentIndex++;

        renderQuestion();

        say("");

    } finally {

        navigating = false;

        el("nextQuestion").disabled =
            status !== "in_progress" || saving;

        el("previousQuestion").disabled =
            currentIndex === 0 || saving;
    }
}


/* =====================================================
   PREVIOUS QUESTION
   ===================================================== */

async function goPrevious() {

    if (saving || navigating) return;

    navigating = true;

    try {

        const saved = await pendingSave;

        if (!saved || saving) return;

        if (currentIndex > 0) {

            currentIndex--;

            renderQuestion();

            say("");
        }

    } finally {

        navigating = false;

        el("nextQuestion").disabled =
            status !== "in_progress" || saving;

        el("previousQuestion").disabled =
            currentIndex === 0 || saving;
    }
}


/* =====================================================
   MARK FOR REVIEW
   ===================================================== */

function markCurrentForReview() {

    if (saving || status !== "in_progress") return;

    const question = currentQuestion();

    if (!question) return;

    if (markedQuestions.has(question.id)) {

        markedQuestions.delete(question.id);

        say("Review mark removed.");

    } else {

        markedQuestions.add(question.id);

        say("Question marked for review.");
    }

    renderQuestion();
}


/* =====================================================
   REVIEW ALL QUESTIONS
   ===================================================== */

function renderReviewGrid() {

    if (!activeExam) return;

    el("reviewGrid").innerHTML = activeExam.questions.map(
        (question, index) => {

            const classes = [

                "review-number",

                answers[question.id] ? "answered" : "",

                markedQuestions.has(question.id) ? "marked" : "",

                index === currentIndex ? "current" : ""

            ].filter(Boolean).join(" ");


            return `

                <button
                    type="button"
                    class="${classes}"
                    data-question-index="${index}"
                    title="Question ${index + 1}"
                >
                    ${index + 1}
                </button>

            `;

        }
    ).join("");


    el("reviewGrid")
        .querySelectorAll("[data-question-index]")
        .forEach(button => {

            button.addEventListener("click", async () => {

                if (saving || navigating) return;

                const saved = await pendingSave;

                if (!saved || saving) return;

                currentIndex = Number(
                    button.dataset.questionIndex
                );

                renderQuestion();

                say("Question selected from review panel.");
            });
        });
}


function openReview() {

    el("reviewPanel").hidden = false;

    renderReviewGrid();

    say("Review your answers before submitting.");

    el("reviewPanel").scrollIntoView({
        behavior: "smooth",
        block: "nearest"
    });
}


/* =====================================================
   PAUSE EXAM
   ===================================================== */

async function pauseExam() {

    if (saving) {

        say("Please wait for your answer to save.");

        return;
    }

    try {

        const saved = await pendingSave;

        if (!saved) return;

        await call(
            `/sessions/${sessionId}/pause`,
            "POST"
        );

        status = "paused";

        clearInterval(tick);
        stopMonitoring();

        renderQuestion();

        say("Examination paused. Your saved answers are retained.");

    } catch (error) {

        say(error.message);
    }
}


/* =====================================================
   RESUME EXAM
   ===================================================== */

async function resumeExam() {

    try {

        await call(
            `/sessions/${sessionId}/resume`,
            "POST"
        );

        status = "in_progress";

        renderQuestion();

        runTimer();
        await startMonitoring();

        say("Examination resumed.");

    } catch (error) {

        say(error.message);
    }
}


/* =====================================================
   SUBMIT EXAMINATION
   ===================================================== */

async function submitExam(autoSubmit = false) {

    if (submitting || status === "submitted") return;

    if (!autoSubmit) {

        const confirmed = confirm(

            "Are you sure you want to submit your examination?\n\n" +
            "You cannot change your answers afterwards."

        );

        if (!confirmed) return;
    }

    if (saving) {

        say("Please wait while your answer is being saved.");

        return;
    }

    submitting = true;

    try {

        const saved = await pendingSave;

        if (!saved) {

            say("Your answer could not be saved. Please try again.");

            return;
        }

        clearInterval(tick);
        stopMonitoring();

        const result = await call(
            `/sessions/${sessionId}/submit`,
            "POST"
        );

        status = "submitted";

        // Clear examination question area.

        el("questionArea").innerHTML = "";

        el("reviewPanel").hidden = true;

        // Hide examination controls.

        el("previousQuestion").hidden = true;

        el("nextQuestion").hidden = true;

        el("markReview").hidden = true;

        el("reviewAll").hidden = true;

        el("pauseExam").hidden = true;

        el("resumeExam").hidden = true;

        el("submitExam").hidden = true;

        // Display result.

        const percentage = result.total_marks > 0
            ? Math.round(
                (result.score / result.total_marks) * 100
            )
            : 0;

        el("resultSummary").hidden = false;

        el("resultSummary").innerHTML = `

            <h2>Examination Submitted Successfully!</h2>

            <p>Your score</p>

            <h1>${result.score} / ${result.total_marks}</h1>

            <p>Percentage: <b>${percentage}%</b></p>

            <p>
                Questions answered:
                <b>${result.answered} / ${result.total_questions}</b>
            </p>

            <p>
                ${
                    autoSubmit
                        ? "Your examination was submitted automatically because time ran out."
                        : "Your examination has been submitted successfully."
                }
            </p>

            <button
                type="button"
                id="dashboardButton"
            >
                Return to Candidate Dashboard
            </button>

        `;

        say("Your examination is complete.");

        el("dashboardButton").addEventListener("click", () => {

            location.href = "candidate-dashboard.html";

        });

    } catch (error) {

        say("Submission failed: " + error.message);

    } finally {

        submitting = false;
    }
}


/* =====================================================
   BUTTON EVENT LISTENERS
   ===================================================== */

el("previousQuestion").addEventListener(
    "click",
    goPrevious
);

el("nextQuestion").addEventListener(
    "click",
    goNext
);

el("markReview").addEventListener(
    "click",
    markCurrentForReview
);

el("reviewAll").addEventListener(
    "click",
    openReview
);

el("backToQuestion").addEventListener(
    "click",
    () => {

        el("reviewPanel").hidden = true;

        renderQuestion();
    }
);

el("pauseExam").addEventListener(
    "click",
    pauseExam
);

el("resumeExam").addEventListener(
    "click",
    resumeExam
);

el("submitExam").addEventListener(
    "click",
    () => submitExam(false)
);


/* =====================================================
   INITIALIZE EXAMINATION
   ===================================================== */

restoreExam();
