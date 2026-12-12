/* ============================================================
   MANILA SOUTH CEMETERY — Download Page JS
   Navbar shadow · mobile nav · FAQ accordion · live QR code
============================================================ */

(function () {
    'use strict';

    // ----------------------------------------------------------
    // 1. Navbar shadow on scroll
    // ----------------------------------------------------------
    const navbar = document.getElementById('navbar');
    if (navbar) {
        const onScroll = () => {
            navbar.classList.toggle('scrolled', window.scrollY > 8);
        };
        window.addEventListener('scroll', onScroll, { passive: true });
        onScroll();
    }

    // ----------------------------------------------------------
    // 2. Mobile nav toggle
    // ----------------------------------------------------------
    const navToggle = document.getElementById('navToggle');
    const navLinks  = document.getElementById('navLinks');

    if (navToggle && navLinks) {
        navToggle.addEventListener('click', () => {
            const open = navLinks.classList.toggle('open');
            navToggle.classList.toggle('open', open);
            document.body.style.overflow = open ? 'hidden' : '';
        });

        navLinks.querySelectorAll('a').forEach((link) => {
            link.addEventListener('click', () => {
                navLinks.classList.remove('open');
                navToggle.classList.remove('open');
                document.body.style.overflow = '';
            });
        });
    }

    // ----------------------------------------------------------
    // 3. FAQ accordion
    // ----------------------------------------------------------
    document.querySelectorAll('.faq-q').forEach((btn) => {
        btn.addEventListener('click', () => {
            const item   = btn.closest('.faq-item');
            const isOpen = item.classList.contains('open');

            document.querySelectorAll('.faq-item').forEach((el) => {
                el.classList.remove('open');
            });

            if (!isOpen) item.classList.add('open');
        });
    });

    // ----------------------------------------------------------
    // 4. Live QR code — points to the APK download URL
    // ----------------------------------------------------------
    const qrFrame = document.getElementById('qrFrame');

    if (qrFrame) {
        // Prefer the download button's href; fall back to current page.
        const apkLink = document.querySelector('a.btn-apk');
        let apkUrl = window.location.href; // safe default

        if (apkLink) {
            const href = apkLink.getAttribute('href');
            if (href) {
                // Build absolute URL so the phone can reach it.
                try {
                    apkUrl = new URL(href, window.location.origin).href;
                } catch (err) {
                    apkUrl = href;
                }
            }
        }

        // Wait for the QRCode library (loaded from CDN) to be ready.
        const renderQR = () => {
            if (typeof QRCode === 'undefined') {
                // Library failed to load (offline / blocked CDN).
                qrFrame.innerHTML =
                    '<div class="qr-fallback">' +
                    '<span>QR code unavailable</span>' +
                    '<small>Check your internet connection</small>' +
                    '</div>';
                return;
            }

            // Clear any placeholder content.
            qrFrame.innerHTML = '';

            new QRCode(qrFrame, {
                text: apkUrl,
                width: 168,
                height: 168,
                colorDark: '#1a2742',   // navy
                colorLight: '#ffffff',  // white
                correctLevel: QRCode.CorrectLevel.H
            });
        };

        // If the library has already parsed, render now; otherwise wait.
        if (document.readyState === 'complete') {
            renderQR();
        } else {
            window.addEventListener('load', renderQR);
        }
    }
})();