/* ============================================================
   MANILA SOUTH CEMETERY — Admin Analytics JS
   Live clock, sidebar toggle, uptime counter, range switcher.
   No chart libraries. The charts are SVG — no JS needed.
============================================================ */

(function () {
    'use strict';

    // ----------------------------------------------------------
    // 1. Live date + time in topbar
    // ----------------------------------------------------------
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

    // ----------------------------------------------------------
    // 2. Mobile sidebar toggle
    // ----------------------------------------------------------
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

    // ----------------------------------------------------------
    // 3. Uptime counter — real seconds since page load
    // ----------------------------------------------------------
    const uptimeEl = document.getElementById('uptimeValue');
    if (uptimeEl) {
        const start = Date.now();

        function formatUptime(ms) {
            const totalSeconds = Math.floor(ms / 1000);
            const hours = Math.floor(totalSeconds / 3600);
            const minutes = Math.floor((totalSeconds % 3600) / 60);
            const seconds = totalSeconds % 60;

            if (hours > 0) {
                return `${hours}h ${String(minutes).padStart(2, '0')}m`;
            }
            if (minutes > 0) {
                return `${minutes}m ${String(seconds).padStart(2, '0')}s`;
            }
            return `${seconds}s`;
        }

        function tick() {
            uptimeEl.textContent = formatUptime(Date.now() - start);
        }
        tick();
        setInterval(tick, 1000);
    }

    // ----------------------------------------------------------
    // 4. Range switcher — visual active state only
    // ----------------------------------------------------------
    const rangeButtons = document.querySelectorAll('.range-btn');
    rangeButtons.forEach((btn) => {
        btn.addEventListener('click', () => {
            rangeButtons.forEach((b) => b.classList.remove('active'));
            btn.classList.add('active');
            // No data to load. When charts have real data,
            // this is where you'd fetch / re-render.
        });
    });
})();