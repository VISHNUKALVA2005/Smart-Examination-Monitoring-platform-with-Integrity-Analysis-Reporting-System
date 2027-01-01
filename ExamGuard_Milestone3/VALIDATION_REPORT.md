# ExamGuard Milestone 3 – Validation Report

## Verified in the build workspace
- ZIP archive CRC/integrity check: passed.
- Python source compilation: all 43 backend Python files compiled successfully.
- JavaScript syntax: candidate-exam.js and admin-analytics.js passed Node syntax checks.
- Inline JavaScript: invigilator, examination, and administrator dashboard scripts passed Node syntax checks.
- Automated backend tests excluding the LangChain agent suite: 24 passed.
- Frontend refinements included: candidate history grouped by examination; styled automatic-submission return action; redesigned exam instructions; invigilator section navigation; cleaner severity alert cards; candidate → attempt → details history flow; interactive Plotly analytics; administrator text encoding cleanup.
- Face-absence webcam frames are now stored as timestamped JPEG evidence and exposed through an authenticated session evidence endpoint.

## Environment-dependent checks
- LangChain report-agent tests and application startup could not be completed in this build workspace because `langchain_core` is not installed in the current Python runtime. The dependency is declared in `backend/requirements.txt`; run `SETUP_ONCE.bat` on the target machine before starting the app.
- Interactive Plotly charts load Plotly from its public CDN and therefore require an internet connection.
- Camera capture behavior requires a real browser session with webcam permission. The evidence feature records frames from new face-absence samples after this build; old historical events cannot be converted into images retrospectively.
- Full browser end-to-end testing on the user's Windows machine remains necessary.

## Important
Integrity scores, clusters, and alerts are review indicators, not proof of misconduct. Final decisions remain with the invigilator.


## Follow-up invigilator dashboard repair
- Removed the duplicate `id` on the Create Examination card that caused a null-element JavaScript exception and stopped subsequent dashboard initialization.
- Published examinations now load on initial page load, whenever the user opens that navigation section, and refresh in the background while the section is visible. A retry state is shown on request failure.
- Suspicious Activity Review and Home data reload when their sections are opened.
- Replaced the invigilator analytics PNG fallback with four client-rendered, data-driven SVG charts. Hover tooltips and click-to-highlight are built into bars, heatmap cells, and scatter points; no chart CDN is required.
- Removed visible legacy image elements and reduced chart card/plot sizing to eliminate the large blank image areas.
- One existing backend analytics unit test remains failing in this workspace: `test_event_frequency_aggregation_and_heatmap_matrix` expects a fixed UTC-hour bucket, but the current seeded test data lands one event in the adjacent bucket (3 vs expected 2). The analytics aggregation implementation was not changed in this follow-up.


## Analytics chart rendering repair
- Fixed chart loading so the four analytics endpoints are requested independently with `Promise.allSettled`; a failing clustering endpoint no longer prevents the other charts from rendering.
- Added isolated drawing error handling for each chart, with a visible in-card explanation instead of a blank white panel.
- Added explicit SVG width/height attributes to prevent browser-dependent zero-height rendering.
- The four charts remain data-driven SVG visualizations with hover tooltips and click-to-highlight interactions; no static PNG fallback or external chart CDN is used.
- JavaScript syntax check passed after the repair.


## Original-style interactive analytics presentation
- Reworked the four charts to use Plotly when the CDN is available, retaining the original chart families and visual language: teal integrity histogram with mean line, annotated green heatmap, multi-cluster scatter with labels/legend, and a two-panel cohort risk profile.
- Added hover details, zoom/pan, scroll zoom, legend toggling, and chart export controls through Plotly.
- Kept the existing interactive SVG implementation as a fallback if Plotly cannot load.
- Restored the three-column chart layout on desktop to match the earlier dashboard; it responsively changes to two columns and then one column.
- Increased plot height and retained compact chart cards to avoid oversized blank chart areas.
- JavaScript syntax validation passed. The known backend analytics test status remains 23 passed / 1 failing in the previous validation run; this visual update does not modify backend analytics calculations.


## Last-minute analytics presentation layout fix
- Corrected the analytics layout selector to target the actual `analyticsDashboardSection` element.
- Forced a readable two-column desktop chart grid and a single-column layout on narrower presentation screens.
- Increased chart plot height, margins, and typography to prevent clipped titles, overlapping axis labels, and tiny plot areas.
- Put cluster/cohort summary tables into a matching responsive two-column layout with readable cell padding and wrapping.
- Kept Plotly hover, zoom, pan, legend toggles, and export interactions.
- JavaScript syntax checks passed. This is a front-end presentation/layout change; no backend behavior was changed.


## Startup and port-conflict repair (rebuild)
- Replaced the two fixed-port `start` commands with a single Python launcher that selects free API and frontend ports independently (API range 8000–8010; frontend range 5500–5510).
- The launcher writes the selected API URL to `frontend/js/config.js`, starts Uvicorn and the static frontend server, waits for `/health` and `/register.html` to return HTTP 200, and only then opens the browser.
- All frontend API clients now read `window.EXAMGUARD_API_BASE`, allowing the API to move to another port when 8000 is occupied.
- The registration page was served successfully over the static HTTP server (HTTP 200); the generated config file was also served successfully (HTTP 200).
- Python source compilation: passed for all backend Python files and the new launcher.
- JavaScript syntax validation: passed for all frontend JavaScript files.
- Automated tests run in the available build runtime: 24 passed across detection engine (7), exam management (3), session monitoring (5), and analytics (9).
- The report-agent test suite and complete application import/startup could not be verified in this Linux build runtime because its Python environment does not have `langchain-core` installed and outbound package installation is unavailable. `langchain-core`, `langchain`, and `langdetect` remain declared in `backend/requirements.txt`; run `SETUP_ONCE.bat` on Windows to install the declared dependencies. Full webcam and browser end-to-end testing still requires the target Windows machine and camera permissions.
