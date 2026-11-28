
const API = "http://127.0.0.1:8000";
const token = localStorage.getItem("examguard_access_token");

const auth = {
    "Authorization": "Bearer " + token,
    "Content-Type": "application/json"
};

const el = id => document.getElementById(id);

let activeExam = null;
let sessionId = null;
let status = "not_started";
let currentIndex = 0;
let seconds = 0;
let tick = null;
let answers = {};
let markedQuestions = new Set();
let saving = false;
let showingReview = false;

function say(message) {
    el("examMessage").textContent = message;
}

async function call(path, method = "GET", body = null) {
    const response = await fetch(API + path, {
        method,
        headers: auth,
        ...(body !== null ? { body: JSON.stringify(body) } : {})
    });

    let data = {};
    try {
        data = await response.json();
    } catch {}

    if (!response.ok) {
        const detail = Array.isArray(data.detail)
            ? data.detail.map(x => x.msg || JSON.stringify(x)).join("; ")
            : data.detail;

        throw new Error(detail || "Request failed");
    }

    return data;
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
    return String(Math.floor(value / 60)).padStart(2, "0")
        + ":"
        + String(value % 60).padStart(2, "0");
}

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


async function restoreActiveSession() {
    const saved = await call("/sessions/active");

    if (!saved.active) {
        return;
    }

    activeExam = saved.exam;
    sessionId = saved.session_id;
    status = saved.status;
    answers = saved.answers || {};
    markedQuestions = new Set();
    currentIndex = 0;
    showingReview = false;

    const duration = activeExam.duration_minutes * 60;

    if (saved.status === "in_progress") {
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

    el("takingPanel").hidden = false;
    el("resultSummary").hidden = true;
    el("reviewPanel").hidden = true;

    el("takingTitle").textContent = activeExam.title;
    el("takingMeta").textContent =
        `${activeExam.questions.length} questions · ${activeExam.total_marks} marks`;

    renderQuestion();

    if (status === "in_progress") {
        if (seconds === 0) {
            await submitExam(true);
        } else {
            runTimer();
        }
    }

    say("Your unfinished examination has been restored.");
    el("takingPanel").scrollIntoView({
        behavior: "smooth",
        block: "start"
    });
}


async function loadDashboard() {
    if (!token) {
        location.href = "login.html";
        return;
    }

    try {
        const me = await call("/auth/me");

        el("candidateName").textContent = me.full_name;
        el("welcomeTitle").textContent = "Welcome to ExamGuard";
        el("candidateAvatar").textContent =
            (me.full_name || "C").charAt(0).toUpperCase();

      await loadExams();
      await loadResults();

    } catch (error) {
        console.error(error);
        alert(error.message);

        if (
            error.message.toLowerCase().includes("token")
            || error.message.toLowerCase().includes("credential")
        ) {
            logout();
        }
    }
}

async function loadExams() {
    try {
        const exams = await call("/examinations");

        if (!exams.length) {
            el("examList").innerHTML = `
                <div class="exam-empty-state" style="grid-column:1/-1">
                    <div class="exam-icon">▤</div>
                    <h3>No examinations available</h3>
                    <p>
                        Your available examinations will appear here
                        once they are published.
                    </p>
                </div>
            `;
            return;
        }

        el("examList").innerHTML = exams.map(exam => `
            <article class="exam-item">
                <h3>${safe(exam.title)}</h3>
                <p>${safe(exam.description || "Examination")}</p>
                <p>
                    ${exam.questions.length} questions ·
                    ${exam.duration_minutes} minutes ·
                    ${exam.total_marks} marks
                </p>
                <button type="button" data-exam="${exam.id}">
                    View / Start Exam
                </button>
            </article>
        `).join("");

        el("examList").querySelectorAll("[data-exam]").forEach(button => {
            button.addEventListener("click", () => {
                beginExam(Number(button.dataset.exam));
            });
        });

    } catch (error) {
        el("examList").textContent = error.message;
    }
}


async function beginExam(id) {
    try {
        const exam = await call("/examinations/" + id);

        if (!exam.questions.length) {
            throw new Error("This examination has no questions.");
        }

        const confirmed = confirm(
            `Start ${exam.title}?\n` +
            `Duration: ${exam.duration_minutes} minutes.\n\n` +
            "Once started, your examination timer will begin."
        );

        if (!confirmed) return;

        // Check whether an unfinished session already exists.
        const active = await call("/sessions/active");

        if (active.active) {
            if (active.exam.id === id) {
                location.href = "exam.html";
                return;
            }

            alert(
                "You already have another unfinished examination. " +
                "Please complete it before starting a new one."
            );
            return;
        }

        // Create a new session only if none exists.
        const session = await call(
            "/sessions/start?exam_id=" + id,
            "POST"
        );

        if (!session.id) {
            throw new Error("Unable to create examination session.");
        }

        // Open the separate examination page.
        location.href = "exam.html";

    } catch (error) {
        alert(error.message);
    }
}


function currentQuestion() {
    return activeExam.questions[currentIndex];
}

async function saveAnswer(question, selectedOption) {
    saving = true;
    el("nextQuestion").disabled = true;

    try {
        await call(
            `/examinations/${activeExam.id}/sessions/${sessionId}/answers`,
            "POST",
            {
                question_id: question.id,
                selected_option: selectedOption
            }
        );

        answers[question.id] = selectedOption;
        say("Answer saved successfully.");
        return true;

    } catch (error) {
        say("Unable to save answer: " + error.message);
        return false;

    } finally {
        saving = false;
        el("nextQuestion").disabled = false;
        updateProgress();
    }
}

function updateProgress() {
    const total = activeExam.questions.length;
    const completed = Object.keys(answers).length;

    el("progressFill").style.width =
        `${(completed / total) * 100}%`;
}

function renderQuestion() {
    const question = currentQuestion();

    if (!question) return;

    showingReview = false;
    el("reviewPanel").hidden = true;

    const selected = answers[question.id] || "";

    el("questionArea").innerHTML = `
        <p class="question-count">
            QUESTION ${currentIndex + 1} OF ${activeExam.questions.length}
        </p>

        <article class="exam-question">
            <h3>${safe(question.question_text)}</h3>

            ${Object.entries(question.options).map(([key, value]) => `
                <label>
                    <input
                        type="radio"
                        name="currentAnswer"
                        value="${key}"
                        ${selected === key ? "checked" : ""}
                        ${status !== "in_progress" ? "disabled" : ""}
                    >
                    <span><b>${key}.</b> ${safe(value)}</span>
                </label>
            `).join("")}
        </article>
    `;

    el("questionArea").querySelectorAll(
        'input[name="currentAnswer"]'
    ).forEach(input => {
        input.addEventListener("change", async () => {
            if (status !== "in_progress") return;

            await saveAnswer(question, input.value);
        });
    });

    el("previousQuestion").disabled = currentIndex === 0;
    el("nextQuestion").textContent =
        currentIndex === activeExam.questions.length - 1
            ? "Finish Questions"
            : "Save & Next";

    el("markReview").textContent =
        markedQuestions.has(question.id)
            ? "Remove Review Mark"
            : "Mark for Review";

    el("pauseExam").hidden = status !== "in_progress";
    el("resumeExam").hidden = status !== "paused";

    el("nextQuestion").disabled = status !== "in_progress";
    el("markReview").disabled = status !== "in_progress";

    el("submitExam").disabled =
        !["in_progress", "paused"].includes(status);

    updateProgress();
    renderReviewGrid();
}

async function goNext() {
    if (status !== "in_progress" || saving) return;

    const question = currentQuestion();

    if (
        !answers[question.id]
        && !markedQuestions.has(question.id)
    ) {
        say("Please answer this question or mark it for review before proceeding.");
        return;
    }

    if (currentIndex < activeExam.questions.length - 1) {
        currentIndex++;
        renderQuestion();
        say("");
    } else {
        say("You have reached the last question. Review your answers before submitting.");
    }
}

function markCurrentForReview() {
    const question = currentQuestion();

    if (markedQuestions.has(question.id)) {
        markedQuestions.delete(question.id);
        say("Review mark removed.");
    } else {
        markedQuestions.add(question.id);
        say("Question marked for review. You can proceed.");
    }

    renderQuestion();
}

function renderReviewGrid() {
    if (!activeExam) return;

    el("reviewGrid").innerHTML = activeExam.questions.map((question, index) => {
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
                ${status === "submitted" ? "disabled" : ""}
                title="Question ${index + 1}"
            >
                ${index + 1}
            </button>
        `;
    }).join("");

    el("reviewGrid").querySelectorAll("[data-question-index]").forEach(button => {
        button.addEventListener("click", () => {
            currentIndex = Number(button.dataset.questionIndex);
            el("reviewPanel").hidden = true;
            renderQuestion();
        });
    });
}

function openReview() {
    showingReview = true;
    el("reviewPanel").hidden = false;
    renderReviewGrid();

    say("Review your answers and marked questions before submitting.");
    el("reviewPanel").scrollIntoView({
        behavior: "smooth",
        block: "nearest"
    });
}

async function pauseExam() {
    try {
        await call(`/sessions/${sessionId}/pause`, "POST");

        status = "paused";
        clearInterval(tick);
        renderQuestion();
        say("Examination paused. Your saved answers are retained.");

    } catch (error) {
        say(error.message);
    }
}

async function resumeExam() {
    try {
        await call(`/sessions/${sessionId}/resume`, "POST");

        status = "in_progress";
        renderQuestion();
        runTimer();
        say("Examination resumed.");

    } catch (error) {
        say(error.message);
    }
}

async function submitExam(autoSubmit = false) {
    if (!autoSubmit) {
        const confirmed = confirm(
            "Are you sure you want to submit your examination?\n" +
            "You cannot change your answers afterwards."
        );

        if (!confirmed) return;
    }

    if (saving) {
        say("Please wait while your answer is being saved.");
        return;
    }

    try {
        clearInterval(tick);

        const result = await call(
            `/sessions/${sessionId}/submit`,
            "POST"
        );

        status = "submitted";
        sessionId = null;

        el("questionArea").innerHTML = "";
        el("reviewPanel").hidden = true;

        el("previousQuestion").disabled = true;
        el("nextQuestion").disabled = true;
        el("markReview").disabled = true;
        el("pauseExam").hidden = true;
        el("resumeExam").hidden = true;
        el("submitExam").disabled = true;

        el("resultSummary").hidden = false;
        el("resultSummary").innerHTML = `
            <h3>Examination Submitted Successfully!</h3>
            <p>Your score: <b>${result.score} / ${result.total_marks}</b></p>
            <p>Questions answered: ${result.answered} / ${result.total_questions}</p>
            <p>${autoSubmit
                ? "Your examination was submitted automatically because time ran out."
                : "Your examination has been submitted."}
            </p>
        `;

        say("Your examination is complete.");

        await loadResults();

    } catch (error) {
        say("Submission failed: " + error.message);
    }
}


async function loadResults() {

    try {

        const sessions = await call("/sessions/mine");

        const completed = sessions.filter(
            session => session.status === "submitted"
        );

        const validResults = completed.filter(
            session => Number(session.total_marks) > 0
        );

        if (!completed.length) {

            el("resultsList").innerHTML = `
                <div class="results-empty">
                    <h3>No examination results yet</h3>
                    <p>
                        Complete your first examination to see
                        your scores and performance here.
                    </p>
                </div>
            `;

            return;
        }

        // Calculate performance statistics.

        const percentages = validResults.map(session => {

            return (
                Number(session.score || 0) /
                Number(session.total_marks)
            ) * 100;

        });

        const average = percentages.length
            ? Math.round(
                percentages.reduce((sum, value) => sum + value, 0)
                / percentages.length
            )
            : null;

        const best = percentages.length
            ? Math.round(Math.max(...percentages))
            : null;

        const totalAttempts = completed.length;

        // Create overview cards.

        const overviewHTML = `

            <div class="results-overview">

                <div class="results-stat">

                    <p class="results-stat-label">
                        Completed Examinations
                    </p>

                    <div class="results-stat-value">
                        ${totalAttempts}
                    </div>

                    <p class="results-stat-note">
                        Total submitted attempts
                    </p>

                </div>

                <div class="results-stat">

                    <p class="results-stat-label">
                        Average Performance
                    </p>

                    <div class="results-stat-value">
                        ${average === null ? "—" : average + "%"}
                    </div>

                    <p class="results-stat-note">
                        Across examinations with available scores
                    </p>

                </div>

                <div class="results-stat">

                    <p class="results-stat-label">
                        Best Performance
                    </p>

                    <div class="results-stat-value">
                        ${best === null ? "—" : best + "%"}
                    </div>

                    <p class="results-stat-note">
                        Highest recorded percentage
                    </p>

                </div>

            </div>

            <div class="results-history-heading">
                <h3>Examination History</h3>
                <span>${totalAttempts} attempts</span>
            </div>

        `;

        // Create individual examination result cards.

        const historyHTML = completed.map(session => {

            const totalMarks = Number(session.total_marks || 0);

            const score = Number(session.score || 0);

            const answered = Number(session.answered || 0);

            const totalQuestions = Number(
                session.total_questions || 0
            );

            const hasScore = totalMarks > 0;

            const percentage = hasScore
                ? Math.round((score / totalMarks) * 100)
                : null;

            const progress = percentage === null
                ? 0
                : Math.max(0, Math.min(100, percentage));

            const submittedDate = session.submitted_at
                ? new Date(
                    session.submitted_at.endsWith("Z")
                        ? session.submitted_at
                        : session.submitted_at.replace(" ", "T") + "Z"
                ).toLocaleString()
                : "Date unavailable";

            return `

                <article class="result-row">

                    <div class="result-card-top">

                        <div>

                            <h4 class="result-exam-title">
                                ${safe(session.exam_title || "Examination")}
                            </h4>

                            <p class="result-date">
                                Submitted: ${safe(submittedDate)}
                            </p>

                        </div>

                        <span class="result-status">
                            Completed
                        </span>

                    </div>

                    <div class="result-score-area">

                        <div>

                            <p class="results-stat-label">
                                Your Score
                            </p>

                            <div class="result-score">
                                ${
                                    hasScore
                                        ? `${score} / ${totalMarks}`
                                        : "Unavailable"
                                }
                            </div>

                        </div>

                        <div class="result-percentage">
                            ${
                                percentage === null
                                    ? "—"
                                    : percentage + "%"
                            }
                        </div>

                    </div>

                    <div class="result-progress">

                        <div
                            class="result-progress-fill"
                            style="width: ${progress}%"
                        ></div>

                    </div>

                    <div class="result-details">

                        <div class="result-detail">
                            Questions answered:
                            <strong>
                                ${answered} / ${totalQuestions}
                            </strong>
                        </div>

                        <div class="result-detail">
                            Status:
                            <strong>Submitted</strong>
                        </div>

                    </div>

                </article>

            `;

        }).join("");

        el("resultsList").innerHTML =
            overviewHTML + historyHTML;

    } catch (error) {

        console.error("Results loading error:", error);

        el("resultsList").innerHTML = `
            <div class="results-empty">
                <h3>Unable to load results</h3>
                <p>${safe(error.message)}</p>
            </div>
        `;
    }
}


function logout() {
    localStorage.removeItem("examguard_access_token");
    localStorage.removeItem("examguard_user");
    location.href = "login.html";
}

el("previousQuestion").addEventListener("click", () => {
    if (currentIndex > 0) {
        currentIndex--;
        renderQuestion();
        say("");
    }
});

el("nextQuestion").addEventListener("click", goNext);
el("markReview").addEventListener("click", markCurrentForReview);
el("reviewAll").addEventListener("click", openReview);

el("backToQuestion").addEventListener("click", () => {
    el("reviewPanel").hidden = true;
    renderQuestion();
});

el("pauseExam").addEventListener("click", pauseExam);
el("resumeExam").addEventListener("click", resumeExam);
el("submitExam").addEventListener("click", () => submitExam(false));
el("logoutBtn").addEventListener("click", logout);

loadDashboard();
