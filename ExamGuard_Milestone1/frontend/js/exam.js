
/* =====================================================
   EXAMGUARD - CANDIDATE EXAMINATION
   ===================================================== */

const API = "http://127.0.0.1:8000";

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
let webcamInterval = null;
let lastInteractionTime = 0;
let pageHidden = false;

/* -- Monitoring configuration ------------------------ */
const WEBCAM_INTERVAL_MS  = 20000;  // capture frame every 20 seconds
const INTERACTION_THROTTLE_MS = 10000; // USER_INTERACTION at most every 10 s

/* -- Hidden video/canvas for webcam capture ---------- */
let _monitorVideo = null;
let _monitorCanvas = null;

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
    try {
        await call(`/sessions/${sessionId}/events`, "POST", {
            event_type: eventType,
            description: description
        });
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

function attachMonitoringListeners() {
    document.addEventListener("visibilitychange", handleVisibilityChange);
    window.addEventListener("blur", handleWindowBlur);
    window.addEventListener("focus", handleWindowFocus);
    window.addEventListener("pagehide", handlePageHide);
    document.addEventListener("click", handleUserInteraction, { passive: true });
    document.addEventListener("keydown", handleUserInteraction, { passive: true });
    document.addEventListener("scroll", handleUserInteraction, { passive: true });
}

function detachMonitoringListeners() {
    document.removeEventListener("visibilitychange", handleVisibilityChange);
    window.removeEventListener("blur", handleWindowBlur);
    window.removeEventListener("focus", handleWindowFocus);
    window.removeEventListener("pagehide", handlePageHide);
    document.removeEventListener("click", handleUserInteraction);
    document.removeEventListener("keydown", handleUserInteraction);
    document.removeEventListener("scroll", handleUserInteraction);
}

/* =====================================================
   MONITORING – WEBCAM FACE PRESENCE CAPTURE
   (face presence detection only; not identity verification)
   ===================================================== */

async function sendWebcamFrame() {
    if (!monitoringActive || !cameraStream || !sessionId || status !== "in_progress") return;

    const video = _monitorVideo;
    if (!video || !video.videoWidth || !video.videoHeight) return;

    try {
        const canvas = _monitorCanvas;
        canvas.width = Math.min(video.videoWidth, 320);
        canvas.height = Math.min(video.videoHeight, 240);
        const ctx = canvas.getContext("2d");
        ctx.drawImage(video, 0, 0, canvas.width, canvas.height);
        const imageData = canvas.toDataURL("image/jpeg", 0.6);

        await call(`/sessions/${sessionId}/webcam-check`, "POST", {
            image_data: imageData
        });
    } catch (_) {
        // Webcam monitoring errors must never disrupt the exam.
    }
}

async function startWebcamMonitoring() {
    _ensureMonitorElements();
    _updateMonitorBadge("camera", "⏳", "Requesting camera...", "#a0763a");

    if (!navigator.mediaDevices || !navigator.mediaDevices.getUserMedia) {
        _updateMonitorBadge("camera", "⚠️", "Camera unavailable", "#a0763a");
        return;
    }

    try {
        cameraStream = await navigator.mediaDevices.getUserMedia({
            video: { width: { ideal: 320 }, height: { ideal: 240 }, facingMode: "user" },
            audio: false
        });

        _monitorVideo.srcObject = cameraStream;
        await new Promise((resolve, reject) => {
            _monitorVideo.onloadedmetadata = resolve;
            _monitorVideo.onerror = reject;
        });
        await _monitorVideo.play();

        _updateMonitorBadge("camera", "🟢", "Camera active", "#2a7a4e");

        // Initial frame capture after a short warm-up delay, then at interval.
        setTimeout(sendWebcamFrame, 2000);
        webcamInterval = setInterval(sendWebcamFrame, WEBCAM_INTERVAL_MS);

    } catch (err) {
        // Camera denied or unavailable – exam continues normally.
        cameraStream = null;
        const isDenied = err && (err.name === "NotAllowedError" || err.name === "PermissionDeniedError");
        const msg = isDenied ? "Camera denied – monitoring disabled" : "Camera unavailable";
        _updateMonitorBadge("camera", "⚠️", msg, "#a0763a");
    }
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

function startMonitoring() {
    if (monitoringActive) return;
    monitoringActive = true;
    pageHidden = document.hidden;
    lastInteractionTime = 0;
    attachMonitoringListeners();
    startWebcamMonitoring();
    _updateMonitorBadge("page", "🟢", "Page monitored", "#2a7a4e");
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

async function restoreExam() {

    if (!token) {

        location.href = "login.html";

        return;
    }

    try {

        const saved = await call("/sessions/active");

        if (!saved.active) {

            alert(
                "No active examination was found. " +
                "Please select an examination from your dashboard."
            );

            location.href = "candidate-dashboard.html";

            return;
        }

        activeExam = saved.exam;

        sessionId = saved.session_id;

        status = saved.status;

        answers = saved.answers || {};

        markedQuestions = new Set();

        // Open the first unanswered question.
        // If all questions are answered, open the last one.

        const firstUnanswered = activeExam.questions.findIndex(
            question => !answers[question.id]
        );

        currentIndex = firstUnanswered === -1
            ? activeExam.questions.length - 1
            : firstUnanswered;


        // Calculate remaining time for an active session.

        const duration = activeExam.duration_minutes * 60;

        if (status === "in_progress") {

            const startedValue = saved.started_at;

            const startedAt = new Date(
                startedValue.endsWith("Z")
                    ? startedValue
                    : startedValue.replace(" ", "T") + "Z"
            );

            const elapsed = Math.floor(
                (Date.now() - startedAt.getTime()) / 1000
            );

            seconds = Math.max(0, duration - elapsed);

        } else {

            seconds = duration;
        }


        el("takingTitle").textContent = activeExam.title;

        el("takingMeta").textContent =
            `${activeExam.questions.length} questions · ` +
            `${activeExam.total_marks} marks`;

        renderQuestion();


        if (status === "in_progress") {

            if (seconds <= 0) {

                await submitExam(true);

            } else {

                runTimer();
                startMonitoring();
            }
        }

        say("Your examination has been restored successfully.");

    } catch (error) {

        console.error("Examination restoration error:", error);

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
        startMonitoring();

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
