/* ============================================================
   MANILA SOUTH CEMETERY — Admin Vacancy JS
   Live clock. Sidebar toggle. Plot hover. Filter chips.
   No data loading yet. Everything else is CSS + SVG.
============================================================ */

(function () {
    'use strict';

    // 1. Live date + time in topbar
    const dateEl = document.getElementById('topbarDate');
    const timeEl = document.getElementById('topbarTime');

    function updateClock() {
        const now = new Date();
        if (dateEl) {
            dateEl.textContent = now.toLocaleDateString('en-PH', {
                weekday: 'short',
                month: 'short',
                day: 'numeric',
                year: 'numeric',
            });
        }
        if (timeEl) {
            timeEl.textContent = now.toLocaleTimeString('en-PH', {
                hour: '2-digit',
                minute: '2-digit',
                hour12: true,
            });
        }
    }
    updateClock();
    setInterval(updateClock, 30000);

    // 2. Mobile sidebar toggle
    const sidebar = document.getElementById('sidebar');
    const sidebarToggle = document.getElementById('sidebarToggle');
    const sidebarOverlay = document.getElementById('sidebarOverlay');

    function closeSidebar() {
        sidebar.classList.remove('open');
        sidebarOverlay.classList.remove('open');
        document.body.style.overflow = '';
    }
    function openSidebar() {
        sidebar.classList.add('open');
        sidebarOverlay.classList.add('open');
        document.body.style.overflow = 'hidden';
    }

    if (sidebarToggle && sidebar && sidebarOverlay) {
        sidebarToggle.addEventListener('click', () => {
            if (sidebar.classList.contains('open')) {
                closeSidebar();
            } else {
                openSidebar();
            }
        });
        sidebarOverlay.addEventListener('click', closeSidebar);

        sidebar.querySelectorAll('.sidebar-link').forEach((link) => {
            link.addEventListener('click', () => {
                if (window.matchMedia('(max-width: 900px)').matches) {
                    closeSidebar();
                }
            });
        });
    }

    // 3. Filter chips — visual active state only
    const chips = document.querySelectorAll('.filter-chip');
    chips.forEach((chip) => {
        chip.addEventListener('click', () => {
            chips.forEach((c) => c.classList.remove('active'));
            chip.classList.add('active');
            // No data to filter yet. When the ledger has entries,
            // this is where you'd filter the cluster rows.
        });
    });

    // 4. Plot click — reserved for future detail panel
    const plots = document.querySelectorAll('.plot');
    plots.forEach((plot) => {
        plot.addEventListener('click', () => {
            const row = plot.dataset.row;
            const col = plot.dataset.col;
            // In the future, this opens a detail panel for this plot.
            // For now, we just log the coordinates so it's clear the
            // grid is interactive.
            console.log(`Plot ${row}-${col} clicked`);
        });
    });
})();