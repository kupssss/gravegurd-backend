/* Graves page: modal open/close, clock, mobile sidebar */

(function () {
    'use strict';

    // Modal
    const modal = document.getElementById('graveModal');
    const openBtn = document.getElementById('openGraveModal');
    const openBtnEmpty = document.getElementById('openGraveModalFromEmpty');
    const closeBtn = document.getElementById('closeGraveModal');
    const cancelBtn = document.getElementById('cancelGraveModal');

    function openModal() {
        if (!modal) return;
        modal.classList.add('open');
        modal.setAttribute('aria-hidden', 'false');
        document.body.style.overflow = 'hidden';
        const first = modal.querySelector('input[name="cluster"]');
        if (first) first.focus();
    }
    function closeModal() {
        if (!modal) return;
        modal.classList.remove('open');
        modal.setAttribute('aria-hidden', 'true');
        document.body.style.overflow = '';
    }

    if (openBtn) openBtn.addEventListener('click', openModal);
    if (openBtnEmpty) openBtnEmpty.addEventListener('click', openModal);
    if (closeBtn) closeBtn.addEventListener('click', closeModal);
    if (cancelBtn) cancelBtn.addEventListener('click', closeModal);

    if (modal) {
        modal.addEventListener('click', (e) => {
            if (e.target === modal) closeModal();
        });
        document.addEventListener('keydown', (e) => {
            if (e.key === 'Escape' && modal.classList.contains('open')) closeModal();
        });
    }

    // Live clock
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

    // If the URL contains ?open=1, auto open the modal (used after a save error)
    const params = new URLSearchParams(window.location.search);
    if (params.get('open') === '1') openModal();
})();