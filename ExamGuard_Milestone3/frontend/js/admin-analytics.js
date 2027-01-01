(function () {
  "use strict";

  const API_BASE = (window.EXAMGUARD_API_BASE || "http://127.0.0.1:8000");
  const objectUrls = [];

  function getAuthToken() {
    return localStorage.getItem("examguard_access_token");
  }

  function revokeChartUrls() {
    while (objectUrls.length > 0) {
      const url = objectUrls.pop();
      URL.revokeObjectURL(url);
    }
  }

  function setStatus(message, type) {
    const el = document.getElementById("analyticsStatus");
    if (!el) return;
    if (!message) {
      el.style.display = "none";
      el.textContent = "";
      return;
    }
    el.style.display = "block";
    if (type === "error") {
      el.style.background = "#fff0f0";
      el.style.color = "#c0392b";
      el.style.border = "1px solid #f5c6c6";
    } else if (type === "empty") {
      el.style.background = "#fffaf0";
      el.style.color = "#8a5a19";
      el.style.border = "1px solid #f2dfb8";
    } else {
      el.style.background = "#f2f8f6";
      el.style.color = "#173d40";
      el.style.border = "1px solid #cfe2dc";
    }
    el.textContent = message;
  }

  async function fetchJson(path, token) {
    const response = await fetch(API_BASE + path, {
      headers: {
        Authorization: "Bearer " + token,
        Accept: "application/json",
      },
    });
    if (!response.ok) {
      let detail = "Request failed (" + response.status + ")";
      try {
        const body = await response.json();
        if (body && body.detail) detail = body.detail;
      } catch (_) {
        // Ignore JSON parse error on non-JSON error payloads.
      }
      throw new Error(detail);
    }
    return response.json();
  }

  async function loadChartImage(imgId, loadingId, path, token) {
    const imgEl = document.getElementById(imgId);
    const loadingEl = document.getElementById(loadingId);
    if (!imgEl || !loadingEl) return;

    loadingEl.style.display = "block";
    loadingEl.textContent = "Rendering chart...";
    imgEl.style.display = "none";

    try {
      const response = await fetch(API_BASE + path, {
        headers: {
          Authorization: "Bearer " + token,
        },
      });
      if (!response.ok) {
        throw new Error("Chart request failed (" + response.status + ")");
      }
      const blob = await response.blob();
      const blobUrl = URL.createObjectURL(blob);
      objectUrls.push(blobUrl);
      imgEl.src = blobUrl;
      imgEl.style.display = "block";
      loadingEl.style.display = "none";
    } catch (err) {
      loadingEl.style.display = "block";
      loadingEl.textContent = "Unable to render chart: " + err.message;
    }
  }

  function renderKpis(summary) {
    const avgEl = document.getElementById("kpiAvgIntegrity");
    const examsEl = document.getElementById("kpiTotalExams");
    const sessionsEl = document.getElementById("kpiTotalSessions");
    const alertsEl = document.getElementById("kpiTotalSuspicious");
    const eventsEl = document.getElementById("kpiTotalEvents");

    const avg = summary.integrity && summary.integrity.average_score;
    if (avgEl) avgEl.textContent = avg !== null && avg !== undefined ? avg.toFixed(1) + " / 100" : "N/A";
    if (examsEl) examsEl.textContent = String(summary.total_examinations ?? 0);
    if (sessionsEl) sessionsEl.textContent = String(summary.total_sessions ?? 0);
    if (alertsEl) alertsEl.textContent = String(summary.total_suspicious_events ?? 0);
    if (eventsEl) eventsEl.textContent = String(summary.total_session_events ?? 0);

    const formulaEl = document.getElementById("analyticsFormulaNote");
    if (formulaEl && summary.integrity && summary.integrity.formula_info) {
      const info = summary.integrity.formula_info;
      formulaEl.textContent =
        "Provisional integrity formula: " + info.formula + ". " + info.disclaimer;
    }

    const scopeEl = document.getElementById("analyticsScopeNote");
    if (scopeEl) {
      scopeEl.textContent =
        summary.scope === "platform"
          ? "Platform-Wide Analytics – All Historical and Newly Created Examinations"
          : "Scoped Analytics – Examinations Created by Your Account (" + (summary.total_examinations ?? 0) + " examination(s))";
    }
  }

  function renderClusterSummary(clustering) {
    const container = document.getElementById("clusterSummaryBody");
    if (!container) return;
    container.replaceChildren();

    if (!clustering || clustering.status !== "ok" || !clustering.clusters || clustering.clusters.length === 0) {
      const p = document.createElement("p");
      p.className = "muted";
      p.textContent = (clustering && clustering.message) || "No cluster summary available.";
      container.appendChild(p);
      return;
    }

    const table = document.createElement("table");
    table.className = "analytics-table";
    const thead = document.createElement("thead");
    const headRow = document.createElement("tr");
    ["Cluster", "Sessions", "Avg Integrity", "Interpretation"].forEach(function (col) {
      const th = document.createElement("th");
      th.textContent = col;
      headRow.appendChild(th);
    });
    thead.appendChild(headRow);
    table.appendChild(thead);

    const tbody = document.createElement("tbody");
    clustering.clusters.forEach(function (cluster) {
      const tr = document.createElement("tr");

      const tdLabel = document.createElement("td");
      tdLabel.textContent = "C" + cluster.cluster_id + " · " + cluster.cluster_label;
      tr.appendChild(tdLabel);

      const tdCount = document.createElement("td");
      tdCount.textContent = String(cluster.session_count);
      tr.appendChild(tdCount);

      const tdScore = document.createElement("td");
      tdScore.textContent = cluster.avg_integrity_score.toFixed(1);
      tr.appendChild(tdScore);

      const tdInterp = document.createElement("td");
      tdInterp.textContent = cluster.interpretation;
      tr.appendChild(tdInterp);

      tbody.appendChild(tr);
    });
    table.appendChild(tbody);
    container.appendChild(table);
  }

  function renderCohortSummary(cohortData) {
    const container = document.getElementById("cohortSummaryBody");
    if (!container) return;
    container.replaceChildren();

    if (!cohortData || !cohortData.cohorts || cohortData.cohorts.length === 0) {
      const p = document.createElement("p");
      p.className = "muted";
      p.textContent = "No examination cohorts with recorded sessions are available yet.";
      container.appendChild(p);
      return;
    }

    const table = document.createElement("table");
    table.className = "analytics-table";
    const thead = document.createElement("thead");
    const headRow = document.createElement("tr");
    ["Examination Cohort", "Candidates", "Sessions", "Avg Integrity", "Alerts (L / M / H)", "Risk Level"].forEach(function (col) {
      const th = document.createElement("th");
      th.textContent = col;
      headRow.appendChild(th);
    });
    thead.appendChild(headRow);
    table.appendChild(thead);

    const tbody = document.createElement("tbody");
    cohortData.cohorts.forEach(function (cohort) {
      const tr = document.createElement("tr");

      const tdName = document.createElement("td");
      tdName.textContent = cohort.cohort_name;
      tr.appendChild(tdName);

      const tdCand = document.createElement("td");
      tdCand.textContent = String(cohort.candidate_count);
      tr.appendChild(tdCand);

      const tdSess = document.createElement("td");
      tdSess.textContent = String(cohort.session_count);
      tr.appendChild(tdSess);

      const tdScore = document.createElement("td");
      tdScore.textContent = cohort.avg_integrity_score.toFixed(1);
      tr.appendChild(tdScore);

      const tdAlerts = document.createElement("td");
      tdAlerts.textContent =
        cohort.low_severity_alerts + " / " + cohort.medium_severity_alerts + " / " + cohort.high_severity_alerts;
      tr.appendChild(tdAlerts);

      const tdRisk = document.createElement("td");
      const badge = document.createElement("span");
      const riskKey = (cohort.risk_level || "Low risk").toLowerCase().split(" ")[0];
      badge.className = "risk-badge risk-" + riskKey;
      badge.textContent = cohort.risk_level;
      tdRisk.appendChild(badge);
      tr.appendChild(tdRisk);

      tbody.appendChild(tr);
    });
    table.appendChild(tbody);
    container.appendChild(table);
  }

  // Render interactive, data-driven SVG charts locally. No PNG fallback or
  // external chart CDN is used on the invigilator analytics page.
  function showChartError(id, error) {
    const host = document.getElementById(id);
    if (host) host.innerHTML = `<div class="chart-data-error">This chart could not be drawn: ${String(error?.message || error || "Unknown chart error")}</div>`;
    const loading = document.getElementById(id.replace("Plot", "Loading"));
    if (loading) loading.style.display = "none";
  }

  function chartFrame(id, svg, label) {
    const host = document.getElementById(id);
    if (!host) return;
    host.innerHTML = `<div class="chart-svg-wrap" role="group" aria-label="${label}">${svg}</div>`;
    const loading = document.getElementById(id.replace("Plot", "Loading"));
    if (loading) loading.style.display = "none";
    host.querySelectorAll("[data-chart-point]").forEach(node => {
      node.addEventListener("click", () => {
        const wasSelected = node.classList.contains("chart-selected");
        host.querySelectorAll(".chart-selected").forEach(item => item.classList.remove("chart-selected"));
        if (!wasSelected) node.classList.add("chart-selected");
      });
    });
  }

  function chartSvg(content, label) {
    return `<svg width="100%" height="250" viewBox="0 0 720 270" preserveAspectRatio="xMidYMid meet" role="img" aria-label="${label}" xmlns="http://www.w3.org/2000/svg">
      <style>
        .cg-axis{stroke:#dce8e2;stroke-width:1}.cg-label{fill:#647a73;font:11px Arial,sans-serif}
        .cg-bar{cursor:pointer;transition:opacity .15s,stroke-width .15s}
        .cg-cell{stroke:#fff;stroke-width:1;cursor:pointer}
        .cg-dot{stroke:#fff;stroke-width:2;cursor:pointer;transition:r .15s}
        [data-chart-point]:hover{opacity:.72;stroke:#173d40;stroke-width:3}
        .chart-selected{stroke:#173d40!important;stroke-width:4!important;opacity:.9}
      </style>${content}</svg>`;
  }

  async function renderInteractivePlots(token) {
    // Load each chart independently. A failure in clustering must never prevent
    // the integrity, heatmap, or cohort charts from rendering.
    const endpoints = await Promise.allSettled([
      fetchJson("/analytics/integrity-distribution", token),
      fetchJson("/analytics/event-frequency", token),
      fetchJson("/analytics/session-clusters", token),
      fetchJson("/analytics/cohort-risk", token)
    ]);
    const empty = {};
    const data = endpoints.map(result => result.status === "fulfilled" ? result.value : empty);
    const [integrity, events, clusters, cohorts] = data;
    const chartErrors = endpoints.map((result, index) => result.status === "rejected"
      ? ["Integrity distribution", "Event frequency heatmap", "Session clustering", "Cohort risk profiling"][index] + ": " + (result.reason?.message || "Could not load data.")
      : null).filter(Boolean);
    if (chartErrors.length) {
      setStatus("Some analytics data could not be loaded. " + chartErrors.join(" · "), "error");
    }

    // Preferred renderer: Plotly recreates the original analytical chart style
    // while adding hover details, zoom, pan, legend toggles and image export.
    if (window.Plotly) {
      const commonLayout = {
        paper_bgcolor: "#ffffff", plot_bgcolor: "#ffffff",
        font: {family: "Arial, sans-serif", size: 12, color: "#344b48"},
        height: 340, autosize: true,
        margin: {l: 58, r: 24, t: 42, b: 58},
        hoverlabel: {bgcolor: "#173d40", font: {color: "#ffffff", size: 12}},
        showlegend: true
      };
      const config = {
        responsive: true, displaylogo: false, scrollZoom: true,
        modeBarButtonsToRemove: ["lasso2d", "select2d"]
      };
      const renderPlot = async (id, traces, layout, label) => {
        const host = document.getElementById(id);
        if (!host) return;
        const loading = document.getElementById(id.replace("Plot", "Loading"));
        try {
          await Plotly.newPlot(
    host,
    traces,
    {
        ...commonLayout,
        ...layout,
        height: 390,
        autosize: true,
        margin: {
            l: 65,
            r: 35,
            t: 55,
            b: 85,
            ...(layout.margin || {})
        }
    },
    config
);
          
          if (loading) loading.style.display = "none";
          host.setAttribute("aria-label", label);
          host.on("plotly_click", event => {
            if (!event?.points?.length) return;
            const point = event.points[0];
            host.querySelectorAll(".chart-selected-point").forEach(el => el.classList.remove("chart-selected-point"));
            if (point.fullData && point.fullData.marker) {
              Plotly.Fx.hover(host, [{curveNumber: point.curveNumber, pointNumber: point.pointNumber}]);
            }
          });
        } catch (error) {
          showChartError(id, error);
        }
      };

      // 1. Original-style integrity histogram with teal bars and mean indicator.
      const scores = (integrity.histogram_values || []).map(Number).filter(Number.isFinite);
      const avg = Number(integrity.average_score);
      await renderPlot("chartIntegrityPlot", [{
        type: "histogram", x: scores, xbins: {start: 0, end: 100, size: 20},
        marker: {color: "#438f8b", line: {color: "#2f7773", width: 1}},
        opacity: 0.95, name: "Examination sessions",
        hovertemplate: "Integrity score: %{x}<br>Sessions: %{y}<extra></extra>"
      }], {
        title: {text: "Provisional Integrity Score Distribution Across Sessions", font: {size: 12}},
        xaxis: {title: "Provisional Integrity Score (0–100)", range: [0, 100], dtick: 20, gridcolor: "#e4e9e7", zeroline: false},
        yaxis: {title: "Number of Sessions", rangemode: "tozero", gridcolor: "#e4e9e7", zeroline: false},
        bargap: 0.12,
        shapes: Number.isFinite(avg) ? [{type:"line",x0:avg,x1:avg,y0:0,y1:1,yref:"paper",line:{color:"#c54a43",width:2,dash:"dash"}}] : [],
        annotations: Number.isFinite(avg) ? [{x:avg,y:1,yref:"paper",text:`Mean: ${avg.toFixed(1)}`,showarrow:false,xanchor:"left",yanchor:"bottom",font:{size:10,color:"#a33d38"}}] : []
      }, "Interactive integrity score histogram with mean score line.");

      // 2. Frequency heatmap: each cell counts sessions in which an event
      // occurred 0, 1-2, 3-5, or 6+ times. Clock time is intentionally removed.
      const eventTypes = events.heatmap_event_types || [];
      const frequencyBands = events.frequency_bands || ["0", "1-2", "3-5", "6+"];
      const frequencyRows = events.frequency_heatmap_records || [];
      const frequencyZ = eventTypes.map((type, i) =>
        frequencyBands.map(band => Number((frequencyRows[i]?.session_counts || {})[band] || 0))
      );
      const frequencyAnnotations = [];
      frequencyZ.forEach((row, yi) => row.forEach((value, xi) => {
        frequencyAnnotations.push({
          x: frequencyBands[xi], y: eventTypes[yi], text: String(value),
          showarrow: false, font: {size: 10, color: value > 0 ? "#244e48" : "#91a39c"}
        });
      }));
      await renderPlot("chartHeatmapPlot", [{
        type: "heatmap", x: frequencyBands, y: eventTypes, z: frequencyZ,
        colorscale: [[0,"#f7faf8"],[0.25,"#dcece5"],[0.5,"#a9d1c1"],[0.75,"#62a99a"],[1,"#26766f"]],
        xgap: 3, ygap: 3, colorbar: {title: "Sessions", thickness: 10, len: 0.8},
        hovertemplate: "Event: %{y}<br>Occurrences in one session: %{x}<br>Number of sessions: %{z}<extra></extra>"
      }], {
        title: {text: "How Often Each Event Occurs Across Examination Sessions", font: {size: 12}},
        xaxis: {title: "Occurrences per session", type: "category"},
        yaxis: {automargin: true, autorange: "reversed", tickfont: {size: 9}},
        annotations: frequencyAnnotations
      }, "Event frequency heatmap showing number of sessions in each event occurrence band.");

      // 3. Original-style K-Means scatter plot, coloured and grouped by cluster.
      const assignments = clusters.assignments || [];
      const clusterIds = [...new Set(assignments.map(a=>Number(a.cluster_id)||0))].sort((a,b)=>a-b);
      const clusterPalette = ["#438f8b","#d79b2b","#c64e43","#6f83ae","#8a6ba5","#5c9b72"];
      const clusterTraces = clusterIds.map((cid, index) => {
        const rows = assignments.filter(a=>(Number(a.cluster_id)||0)===cid);
        return {
          type:"scatter", mode:"markers+text", name:rows[0]?.cluster_label || `Cluster ${cid}`,
          x:rows.map(a=>Number(a.pc1)||0), y:rows.map(a=>Number(a.pc2)||0),
          text:rows.map(a=>`S${a.session_id}`), textposition:"top center",
          textfont:{size:8,color:"#4d625e"},
          marker:{size:9,color:clusterPalette[index%clusterPalette.length],line:{color:"#ffffff",width:1}},
          customdata:rows.map(a=>[a.session_id,a.examination_title,a.integrity_score,a.total_suspicious_alerts,a.cluster_label]),
          hovertemplate:"Session #%{customdata[0]}<br>Examination: %{customdata[1]}<br>Integrity: %{customdata[2]}/100<br>Alerts: %{customdata[3]}<br>%{customdata[4]}<extra></extra>"
        };
      });
      const pcInfo = clusters.pca_components || [];
      

const axisTitle = (component, fallback) => {
    const variance = Number(component?.explained_variance_pct);

    return Number.isFinite(variance)
        ? `${fallback} (${variance.toFixed(1)}% variance)`
        : fallback;
};


      const pc1Variance = Number(clusters.pca_explained_variance?.[0] || 0);
      const pc2Variance = Number(clusters.pca_explained_variance?.[1] || 0);
      
await renderPlot("chartClusterPlot", clusterTraces, {
    title: {
        text: "Candidate Behaviour Clusters",
        x: 0.5,
        xanchor: "center",
        font: { size: 14, color: "#263F43" }
    },
    xaxis: {
        title: {
            text: "PC1",
            font: { size: 11 }
        },
        gridcolor: "#E9EEF0",
        zerolinecolor: "#D5DEDF",
        tickfont: { size: 10 },
        automargin: true
    },
    yaxis: {
        title: {
            text: "PC2",
            font: { size: 11 }
        },
        gridcolor: "#E9EEF0",
        zerolinecolor: "#D5DEDF",
        tickfont: { size: 10 },
        automargin: true
    },
    legend: {
        orientation: "h",
        x: 0.5,
        xanchor: "center",
        y: -0.22,
        yanchor: "top",
        font: { size: 10 }
    },
    margin: {
        l: 65,
        r: 25,
        t: 55,
        b: 100
    },
    paper_bgcolor: "#FFFFFF",
    plot_bgcolor: "#FFFFFF"
}, "Interactive K-Means scatter plot with session labels and behavioural clusters.");


      // 4. Original two-panel cohort profile: average score and alert severity.
      const cohortsList = cohorts.cohorts || [];
      const cohortNames = cohortsList.map(c=>String(c.cohort_name || "Cohort"));
      const scoreColors = cohortsList.map(c=>String(c.risk_level).toLowerCase().startsWith("high")?"#c64e43":String(c.risk_level).toLowerCase().startsWith("medium")?"#df922d":"#438f8b");
      const cohortTraces = [
        {type:"bar",x:cohortNames,y:cohortsList.map(c=>Number(c.avg_integrity_score)||0),marker:{color:scoreColors},name:"Average integrity",xaxis:"x",yaxis:"y",customdata:cohortsList.map(c=>[c.risk_level,c.session_count,c.candidate_count]),hovertemplate:"%{x}<br>Average integrity: %{y:.1f}/100<br>Risk: %{customdata[0]}<br>Sessions: %{customdata[1]}<br>Candidates: %{customdata[2]}<extra></extra>"},
        {type:"bar",x:cohortNames,y:cohortsList.map(c=>Number(c.low_severity_alerts)||0),marker:{color:"#55a58b"},name:"Low alerts",xaxis:"x2",yaxis:"y2"},
        {type:"bar",x:cohortNames,y:cohortsList.map(c=>Number(c.medium_severity_alerts)||0),marker:{color:"#e39a35"},name:"Medium alerts",xaxis:"x2",yaxis:"y2"},
        {type:"bar",x:cohortNames,y:cohortsList.map(c=>Number(c.high_severity_alerts)||0),marker:{color:"#c64e43"},name:"High alerts",xaxis:"x2",yaxis:"y2"}
      ];
      await renderPlot("chartCohortPlot", cohortTraces, {
        title:{text:"Examination Cohort Risk Profiling",font:{size:12}},
        grid:{rows:1,columns:2,pattern:"independent"},
        
xaxis: {
    domain: [0, 0.46],
    tickangle: -35,
    tickfont: { size: 9 },
    automargin: true
},
yaxis: {
    domain: [0, 1],
    title: "Average Integrity",
    range: [0, 100],
    gridcolor: "#edf1f3"
},
xaxis2: {
    domain: [0.57, 1],
    tickangle: -35,
    tickfont: { size: 9 },
    automargin: true
},
yaxis2: {
    title: "Alert Count",
    gridcolor: "#edf1f3"
},
barmode: "stack",
showlegend: true,
legend: {
    font: { size: 9 },
    orientation: "h",
    y: -0.38,
    x: 0.5,
    xanchor: "center"
},
margin: {
    l: 65,
    r: 25,
    t: 55,
    b: 125
}

      }, "Interactive two-panel cohort risk chart showing average integrity and alert severity breakdown.");

      return;
    }

    // SVG fallback remains available if the Plotly CDN cannot be reached.
    // 1. Integrity score distribution histogram.
    try {
    const values = integrity.histogram_values || [];
    const bins = Array(10).fill(0);
    values.forEach(v => { const index = Math.max(0, Math.min(9, Math.floor(Number(v) / 10))); bins[index]++; });
    const maxBin = Math.max(1, ...bins);
    let hist = `<line class="cg-axis" x1="58" y1="220" x2="690" y2="220"/>`;
    bins.forEach((count, i) => {
      const x = 64 + i * 62, h = count / maxBin * 165, y = 220 - h;
      hist += `<rect class="cg-bar" data-chart-point x="${x}" y="${y}" width="45" height="${h}" rx="4">
        <title>Integrity ${i*10}–${i*10+9}: ${count} session(s). Click to highlight.</title></rect>
        <text class="cg-label" x="${x+22}" y="239" text-anchor="middle">${i*10}</text>
        <text class="cg-label" x="${x+22}" y="${Math.max(13,y-7)}" text-anchor="middle">${count}</text>`;
    });
    hist += `<text class="cg-label" x="370" y="263" text-anchor="middle">Integrity score (0–100)</text>
      <text class="cg-label" transform="translate(18 140) rotate(-90)" text-anchor="middle">Sessions</text>`;
    chartFrame("chartIntegrityPlot", chartSvg(hist, "Interactive integrity score distribution"), "Integrity score distribution. Hover or click a bar for details.");
    } catch (error) { showChartError("chartIntegrityPlot", error); }

    // 2. Event-frequency distribution by occurrences per session (not clock hour).
    try {
    const types = events.heatmap_event_types || [];
    const bands = events.frequency_bands || ["0", "1-2", "3-5", "6+"];
    const rows = events.frequency_heatmap_records || [];
    const maxCell = Math.max(1, ...rows.flatMap(row => bands.map(band => Number((row.session_counts || {})[band] || 0))));
    const cellW = 118, cellH = Math.min(28, 190 / Math.max(1, types.length));
    let heat = "";
    types.forEach((type, ri) => {
      heat += `<text class="cg-label" x="8" y="${32+ri*cellH+cellH*.68}">${String(type).slice(0,18)}</text>`;
      bands.forEach((band, ci) => {
        const count = Number((rows[ri]?.session_counts || {})[band] || 0);
        const intensity = count / maxCell;
        const color = `rgb(${Math.round(245-190*intensity)},${Math.round(250-115*intensity)},${Math.round(247-155*intensity)})`;
        const x = 150 + ci*cellW, y = 20 + ri*cellH;
        heat += `<rect class="cg-cell" data-chart-point x="${x}" y="${y}" width="${cellW-3}" height="${Math.max(1,cellH-1)}" rx="2" fill="${color}">
          <title>${type} · ${band} occurrences per session · ${count} session(s)</title></rect>
          <text class="cg-label" x="${x+cellW/2-2}" y="${y+cellH*.68}" text-anchor="middle">${count}</text>`;
      });
    });
    bands.forEach((band, ci) => { heat += `<text class="cg-label" x="${150+ci*cellW+cellW/2}" y="${24+types.length*cellH}" text-anchor="middle">${band}</text>`; });
    heat += `<text class="cg-label" x="400" y="263" text-anchor="middle">Occurrences per session</text>`;
    chartFrame("chartHeatmapPlot", chartSvg(heat, "Event frequency distribution heatmap"), "Heatmap: how many sessions recorded each event frequency.");
    } catch (error) { showChartError("chartHeatmapPlot", error); }

    // 3. K-Means scatter plot of session assignments.
    try {
    const assignments = clusters.assignments || [];
    const p1 = assignments.map(a => Number(a.pc1) || 0), p2 = assignments.map(a => Number(a.pc2) || 0);
    const minX = Math.min(-1, ...p1), maxX = Math.max(1, ...p1), minY = Math.min(-1, ...p2), maxY = Math.max(1, ...p2);
    const px = v => 65 + ((v-minX)/(maxX-minX || 1))*610;
    const py = v => 220 - ((v-minY)/(maxY-minY || 1))*180;
    const clusterColors = ["#238b83","#d99a22","#c7463d","#526c9a","#8b6bb1","#4f9b70"];
    let scatter = `<line class="cg-axis" x1="55" y1="220" x2="690" y2="220"/><line class="cg-axis" x1="55" y1="25" x2="55" y2="220"/>`;
    assignments.forEach(a => {
      const color = clusterColors[(Number(a.cluster_id)||0)%clusterColors.length];
      scatter += `<circle class="cg-dot" data-chart-point cx="${px(Number(a.pc1)||0)}" cy="${py(Number(a.pc2)||0)}" r="7" fill="${color}">
        <title>Session #${a.session_id} · ${a.examination_title} · ${a.cluster_label} · Integrity ${a.integrity_score}/100 · Click to highlight.</title></circle>`;
    });
    const pcParts = clusters.pca_components || [];
    const pcLabel = (component, name) => name + ": " + ((component?.top_features || []).slice(0,2).map(f=>String(f.feature).replaceAll("_"," ")).join(", ") || "combined monitoring features");
    scatter += `<text class="cg-label" x="370" y="260" text-anchor="middle">${pcLabel(pcParts[0], "PC1")}</text>
      <text class="cg-label" transform="translate(15 135) rotate(-90)" text-anchor="middle">${pcLabel(pcParts[1], "PC2")}</text>`;
    if (!assignments.length) scatter += `<text class="cg-label" x="360" y="130" text-anchor="middle">${clusters.message || "No session data available for clustering."}</text>`;
    chartFrame("chartClusterPlot", chartSvg(scatter, "Interactive K-Means session clustering"), "K-Means session clusters. Hover over a point for session details; click to highlight.");
    } catch (error) { showChartError("chartClusterPlot", error); }

    // 4. Cohort integrity and suspicious-alert comparison.
    try {
    const cohortRows = cohorts.cohorts || [];
    const maxScore = 100, maxAlerts = Math.max(1, ...cohortRows.map(c=>Number(c.total_suspicious_events)||0));
    let cohortSvg = `<line class="cg-axis" x1="150" y1="225" x2="690" y2="225"/>`;
    cohortRows.slice(0,8).forEach((c,i) => {
      const y=22+i*25, score=Math.max(0,Math.min(100,Number(c.avg_integrity_score)||0));
      const alerts=Number(c.total_suspicious_events)||0;
      const color=String(c.risk_level).toLowerCase().startsWith("high")?"#c7463d":String(c.risk_level).toLowerCase().startsWith("medium")?"#d99a22":"#238b83";
      cohortSvg += `<text class="cg-label" x="8" y="${y+13}">${String(c.cohort_name).slice(0,20)}</text>
        <rect class="cg-bar" data-chart-point x="150" y="${y}" width="${score/100*420}" height="15" rx="3" fill="${color}">
          <title>${c.cohort_name} · Average integrity ${score.toFixed(1)}/100 · ${c.risk_level}. Click to highlight.</title></rect>
        <text class="cg-label" x="${158+score/100*420}" y="${y+12}">${score.toFixed(0)}</text>
        <circle class="cg-dot" data-chart-point cx="${625+alerts/maxAlerts*35}" cy="${y+7}" r="5" fill="#526c9a">
          <title>${c.cohort_name} · ${alerts} suspicious alerts</title></circle>`;
    });
    if (!cohortRows.length) cohortSvg += `<text class="cg-label" x="360" y="130" text-anchor="middle">No cohort data available yet.</text>`;
    cohortSvg += `<text class="cg-label" x="370" y="260" text-anchor="middle">Average integrity score (0–100); blue dots indicate alerts</text>`;
    chartFrame("chartCohortPlot", chartSvg(cohortSvg, "Interactive cohort risk profile"), "Cohort risk profile. Hover or click bars and dots for details.");
    } catch (error) { showChartError("chartCohortPlot", error); }

    const plotIds = ["chartIntegrityPlot", "chartHeatmapPlot", "chartClusterPlot", "chartCohortPlot"];
    endpoints.forEach((result, index) => {
      if (result.status === "rejected") {
        const host = document.getElementById(plotIds[index]);
        if (host) host.innerHTML = `<div class="chart-data-error">Unable to load this chart: ${String(result.reason?.message || "Data request failed.")}</div>`;
      }
    });
  }

  async function loadAnalyticsDashboard() {
    const token = getAuthToken();
    if (!token) return;
    const refreshBtn = document.getElementById("refreshAnalyticsBtn");
    if (refreshBtn) refreshBtn.disabled = true;
    revokeChartUrls();
    setStatus("Loading ExamGuard Data Science analytics...", "info");
    try {
      const summary = await fetchJson("/analytics/summary", token);
      renderKpis(summary);
      renderClusterSummary(summary.clustering);
      renderCohortSummary(summary.cohort_risk);
      if (summary.total_sessions === 0) {
        setStatus(summary.scope === "scoped"
          ? "No examination sessions found for examinations you created yet. Charts will populate when sessions are recorded."
          : "No examination sessions found yet. Charts will populate when sessions are recorded.", "empty");
      } else setStatus("", "info");

      await renderInteractivePlots(token);
    } catch (err) {
      setStatus("Failed to load analytics data: " + err.message, "error");
    } finally {
      if (refreshBtn) refreshBtn.disabled = false;
    }
  }
  window.loadAnalyticsDashboard = loadAnalyticsDashboard;

  document.addEventListener("DOMContentLoaded", function () {
    const refreshBtn = document.getElementById("refreshAnalyticsBtn");
    if (refreshBtn) {
      refreshBtn.addEventListener("click", loadAnalyticsDashboard);
    }
    if (getAuthToken()) {
      loadAnalyticsDashboard();
    }
  });

  window.addEventListener("beforeunload", revokeChartUrls);
})();
