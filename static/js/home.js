/* ============================================================
   MANILA SOUTH CEMETERY — Landing Page JS
   Deliberately minimal. No animation libraries, no scroll
   hijacking. Just enough to feel polished.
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
    const navLinks = document.getElementById('navLinks');

    if (navToggle && navLinks) {
        navToggle.addEventListener('click', () => {
            const open = navLinks.classList.toggle('open');
            navToggle.classList.toggle('open', open);
            document.body.style.overflow = open ? 'hidden' : '';
        });

        // Close on link click
        navLinks.querySelectorAll('a').forEach((link) => {
            link.addEventListener('click', () => {
                navLinks.classList.remove('open');
                navToggle.classList.remove('open');
                document.body.style.overflow = '';
            });
        });
    }

    // ----------------------------------------------------------
    // 3. Active nav link tracking on scroll
    // ----------------------------------------------------------
    const sections = document.querySelectorAll('section[id]');
    const linkMap = new Map();
    document.querySelectorAll('.nav-link[href^="#"]').forEach((link) => {
        const href = link.getAttribute('href');
        if (href && href !== '#') {
            linkMap.set(href.slice(1), link);
        }
    });

    if (sections.length && linkMap.size) {
        const observer = new IntersectionObserver(
            (entries) => {
                entries.forEach((entry) => {
                    if (!entry.isIntersecting) return;
                    const id = entry.target.id;
                    document.querySelectorAll('.nav-link').forEach((l) => {
                        l.classList.remove('active');
                    });
                    const active = linkMap.get(id);
                    if (active) active.classList.add('active');
                });
            },
            {
                rootMargin: '-45% 0px -50% 0px',
                threshold: 0,
            }
        );
        sections.forEach((s) => observer.observe(s));
    }

    // ----------------------------------------------------------
    // 4. Smooth-scroll fallback for older browsers
    // ----------------------------------------------------------
    document.querySelectorAll('a[href^="#"]').forEach((a) => {
        a.addEventListener('click', (e) => {
            const href = a.getAttribute('href');
            if (!href || href === '#') return;
            const target = document.querySelector(href);
            if (!target) return;
            e.preventDefault();
            const offset = 80;
            const top =
                target.getBoundingClientRect().top +
                window.pageYOffset -
                offset;
            window.scrollTo({ top, behavior: 'smooth' });
        });
    });
})();