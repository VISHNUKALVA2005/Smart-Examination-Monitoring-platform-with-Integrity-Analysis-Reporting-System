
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
