/* ============================================================
   MANILA SOUTH CEMETERY — Admin Homepage
   Sidebar toggle, clock, and Chart.js visualizations.
============================================================ */

(function () {
    "use strict";

    /* --------------------------------------------------------
       Sidebar toggle (mobile)
    -------------------------------------------------------- */
    const sidebar = document.getElementById("sidebar");
    const toggle = document.getElementById("sidebarToggle");
    const overlay = document.getElementById("sidebarOverlay");

    function closeSidebar() {
        if (sidebar) sidebar.classList.remove("open");
        if (overlay) overlay.classList.remove("open");
    }

    if (toggle && sidebar && overlay) {
        toggle.addEventListener("click", function () {
            sidebar.classList.toggle("open");
            overlay.classList.toggle("open");
        });
        overlay.addEventListener("click", closeSidebar);
    }

    /* --------------------------------------------------------
       Topbar clock
    -------------------------------------------------------- */
    const dateEl = document.getElementById("topbarDate");
    const timeEl = document.getElementById("topbarTime");

    function tick() {
        const now = new Date();
        if (dateEl) {
            dateEl.textContent = now.toLocaleDateString("en-PH", {
                weekday: "short",
                year: "numeric",
                month: "short",
                day: "numeric",
            });
        }
        if (timeEl) {
            timeEl.textContent = now.toLocaleTimeString("en-PH", {
                hour: "2-digit",
                minute: "2-digit",
            });
        }
    }
    tick();
    setInterval(tick, 30000);

    /* --------------------------------------------------------
       Charts
    -------------------------------------------------------- */
    if (typeof Chart === "undefined") return;

    Chart.defaults.font.family = "'Inter', -apple-system, sans-serif";
    Chart.defaults.font.size = 12;
    Chart.defaults.color = "#6b6f76";

    const NAVY  = "#1a2742";
    const RED   = "#b83a2e";
    const GREEN = "#2e6b4a";
    const AMBER = "#b8832e";
    const GRID  = "rgba(26, 39, 66, 0.08)";

    const data = window.DASHBOARD_DATA || {};

    /* ---- Monthly payments (bar) ---- */
    const paymentsEl = document.getElementById("paymentsChart");
    if (paymentsEl && Array.isArray(data.monthlyPayments)) {
        new Chart(paymentsEl, {
            type: "bar",
            data: {
                labels: data.months,
                datasets: [{
                    label: "Collections (₱)",
                    data: data.monthlyPayments,
                    backgroundColor: "rgba(184, 58, 46, 0.75)",
                    borderColor: RED,
                    borderWidth: 1,
                    borderRadius: 4,
                }],
            },
            options: {
                responsive: true,
                maintainAspectRatio: false,
                plugins: {
                    legend: { display: false },
                    tooltip: {
                        callbacks: {
                            label: function (ctx) {
                                return "₱" + Number(ctx.parsed.y).toLocaleString("en-PH", {
                                    minimumFractionDigits: 2,
                                });
                            },
                        },
                    },
                },
                scales: {
                    y: {
                        beginAtZero: true,
                        grid: { color: GRID },
                        ticks: {
                            callback: function (v) {
                                return "₱" + Number(v).toLocaleString("en-PH");
                            },
                        },
                    },
                    x: { grid: { display: false } },
                },
            },
        });
    }

    /* ---- Status breakdown (doughnut) ---- */
    const statusEl = document.getElementById("statusChart");
    if (statusEl && Array.isArray(data.statusValues)) {
        new Chart(statusEl, {
            type: "doughnut",
            data: {
                labels: data.statusLabels,
                datasets: [{
                    data: data.statusValues,
                    backgroundColor: [NAVY, AMBER, GREEN],
                    borderColor: "#ffffff",
                    borderWidth: 2,
                }],
            },
            options: {
                responsive: true,
                maintainAspectRatio: false,
                cutout: "62%",
                plugins: {
                    legend: {
                        position: "bottom",
                        labels: { padding: 16, usePointStyle: true, pointStyle: "circle" },
                    },
                    tooltip: {
                        callbacks: {
                            label: function (ctx) {
                                const total = ctx.dataset.data.reduce(function (a, b) { return a + b; }, 0);
                                const pct = total ? Math.round((ctx.parsed / total) * 100) : 0;
                                return ctx.label + ": " + ctx.parsed + " (" + pct + "%)";
                            },
                        },
                    },
                },
            },
        });
    }

    /* ---- Cluster comparison (stacked bar) ---- */
    const clusterEl = document.getElementById("clusterChart");
    if (clusterEl && Array.isArray(data.clusterLabels)) {
        new Chart(clusterEl, {
            type: "bar",
            data: {
                labels: data.clusterLabels,
                datasets: [
                    {
                        label: "Occupied",
                        data: data.clusterOccupied,
                        backgroundColor: "rgba(184, 58, 46, 0.8)",
                        borderRadius: 4,
                    },
                    {
                        label: "Available",
                        data: data.clusterAvailable,
                        backgroundColor: "rgba(46, 107, 74, 0.7)",
                        borderRadius: 4,
                    },
                ],
            },
            options: {
                responsive: true,
                maintainAspectRatio: false,
                plugins: {
                    legend: {
                        position: "bottom",
                        labels: { usePointStyle: true, pointStyle: "circle" },
                    },
                },
                scales: {
                    x: { stacked: true, grid: { display: false } },
                    y: { stacked: true, beginAtZero: true, grid: { color: GRID } },
                },
            },
        });
    }

    /* ---- Monthly new records (line) ---- */
    const recordsEl = document.getElementById("recordsChart");
    if (recordsEl && Array.isArray(data.monthlyRecords)) {
        new Chart(recordsEl, {
            type: "line",
            data: {
                labels: data.months,
                datasets: [{
                    label: "New records",
                    data: data.monthlyRecords,
                    borderColor: NAVY,
                    backgroundColor: "rgba(26, 39, 66, 0.10)",
                    fill: true,
                    tension: 0.35,
                    pointBackgroundColor: NAVY,
                    pointRadius: 4,
                    pointHoverRadius: 6,
                }],
            },
            options: {
                responsive: true,
                maintainAspectRatio: false,
                plugins: {
                    legend: { display: false },
                },
                scales: {
                    y: {
                        beginAtZero: true,
                        ticks: { precision: 0 },
                        grid: { color: GRID },
                    },
                    x: { grid: { display: false } },
                },
            },
        });
    }
})();