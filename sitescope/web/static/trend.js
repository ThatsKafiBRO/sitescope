// Draws the trend charts of a site from the data the page carries.
// One line per view; the same scores stand in the tables under the charts.
(() => {
  "use strict";

  // Told apart without colour too: the desktop line is dashed.
  const LINES = {
    mobile: { borderColor: "#1d4ed8", backgroundColor: "#1d4ed8" },
    desktop: { borderColor: "#b45309", backgroundColor: "#b45309", borderDash: [6, 4] },
  };
  const charts = JSON.parse(document.getElementById("trend-verisi").textContent);

  document.querySelectorAll("canvas[data-chart]").forEach((canvas) => {
    const chart = charts[Number(canvas.dataset.chart)];
    const points = chart.series.flatMap((series) => series.points);
    // The views are audited separately, so the axis counts each view's own audits.
    const longest = Math.max(...chart.series.map((series) => series.points.length));
    new Chart(canvas, {
      type: "line",
      data: {
        labels: Array.from({ length: longest }, (_, index) => `${index + 1}. denetim`),
        datasets: chart.series.map((series) => ({
          label: series.label,
          data: series.points.map((point) => point.score),
          // A triangle: the AI rules were scored by another model than before.
          pointStyle: series.points.map((p) => (p.model_changed ? "triangle" : "circle")),
          pointRadius: series.points.map((p) => (p.model_changed ? 9 : 4)),
          ...LINES[series.viewport],
        })),
      },
      options: {
        maintainAspectRatio: false,
        scales: {
          y: {
            beginAtZero: true,
            suggestedMax: Math.max(...points.map((point) => point.max_score)),
            title: { display: true, text: "Puan" },
          },
        },
      },
    });
  });
})();
