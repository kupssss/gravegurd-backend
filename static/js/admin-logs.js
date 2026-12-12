/* Logs page */

(function () {
    'use strict';

    // Live date and time
    const dateEl = document.getElementById('topbarDate');
    const timeEl = document.getElementById('topbarTime');

    function updateClock() {
        const now = new Date();
        if (dateEl) {
            dateEl.textContent = now.toLocaleDateString('en-PH', {
                weekday: 'short', month: 'short', day: 'numeric', year: 'numeric',
            });
        }
        if (timeEl) {
            timeEl.textContent = now.toLocaleTimeString('en-PH', {
                hour: '2-digit', minute: '2-digit', hour12: true,
            });
        }
    }
    updateClock();
    setInterval(updateClock, 30000);
})();