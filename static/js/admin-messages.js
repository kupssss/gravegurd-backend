/* ============================================================
   MANILA SOUTH CEMETERY — Admin Messages
   Live clock, sidebar toggle, thread scroll-to-bottom.
============================================================ */

(function () {
    'use strict';

    // --- Live clock ---
    const dateEl = document.getElementById('topbarDate');
    const timeEl = document.getElementById('topbarTime');
    function updateClock() {
        const now = new Date();
        if (dateEl) dateEl.textContent = now.toLocaleDateString('en-PH', {
            weekday: 'short', month: 'short', day: 'numeric', year: 'numeric',
        });
        if (timeEl) timeEl.textContent = now.toLocaleTimeString('en-PH', {
            hour: '2-digit', minute: '2-digit', hour12: true,
        });
    }
    updateClock();
    setInterval(updateClock, 30000);

    // --- Sidebar toggle ---
    const sidebar = document.getElementById('sidebar');
    const toggle = document.getElementById('sidebarToggle');
    const overlay = document.getElementById('sidebarOverlay');
    function closeSidebar() {
        if (sidebar) sidebar.classList.remove('open');
        if (overlay) overlay.classList.remove('open');
        document.body.style.overflow = '';
    }
    function openSidebar() {
        if (sidebar) sidebar.classList.add('open');
        if (overlay) overlay.classList.add('open');
        document.body.style.overflow = 'hidden';
    }
    if (toggle && sidebar && overlay) {
        toggle.addEventListener('click', () => {
            sidebar.classList.contains('open') ? closeSidebar() : openSidebar();
        });
        overlay.addEventListener('click', closeSidebar);
    }

    // --- Thread view: scroll conversation to bottom ---
    const conversation = document.querySelector('.thread-conversation-inner');
    if (conversation) {
        conversation.scrollTop = conversation.scrollHeight;
    }

    // --- Focus reply textarea when the thread loads ---
    const replyBox = document.querySelector('.reply-input');
    if (replyBox) {
        // Auto-grow textarea
        replyBox.addEventListener('input', function () {
            this.style.height = 'auto';
            this.style.height = Math.min(this.scrollHeight, 260) + 'px';
        });
    }
})();