/* admin-analytics-predictive.js
   Loads after admin-analytics.js. Handles:
   1. count-up numbers
   2. hover tooltips on the forecast charts
   3. the lease risk details modal                                  */
(function () {
    'use strict';

    function $(sel, root) { return (root || document).querySelector(sel); }
    function $all(sel, root) { return Array.prototype.slice.call((root || document).querySelectorAll(sel)); }

    function esc(value) {
        return String(value === null || value === undefined ? '' : value)
            .replace(/&/g, '&amp;')
            .replace(/</g, '&lt;')
            .replace(/>/g, '&gt;')
            .replace(/"/g, '&quot;')
            .replace(/'/g, '&#39;');
    }

    function money(n) {
        return '₱' + Math.round(Number(n) || 0).toLocaleString('en-US');
    }

    var reduceMotion = window.matchMedia && window.matchMedia('(prefers-reduced-motion: reduce)').matches;

    // ============================================================
    // 1. COUNT-UP NUMBERS
    // ============================================================

    function countUp(el) {
        var target = parseFloat(el.getAttribute('data-count'));
        if (isNaN(target)) return;
        var prefix = el.getAttribute('data-prefix') || '';
        var suffix = el.getAttribute('data-suffix') || '';
        if (reduceMotion || target === 0) return;

        var duration = 1100;
        var start = null;
        function frame(ts) {
            if (start === null) start = ts;
            var t = Math.min((ts - start) / duration, 1);
            var eased = 1 - Math.pow(1 - t, 3);
            el.textContent = prefix + Math.round(target * eased).toLocaleString('en-US') + suffix;
            if (t < 1) requestAnimationFrame(frame);
        }
        requestAnimationFrame(frame);
    }

    var counters = $all('[data-count]');
    if ('IntersectionObserver' in window) {
        var seen = new IntersectionObserver(function (entries) {
            entries.forEach(function (entry) {
                if (entry.isIntersecting) {
                    countUp(entry.target);
                    seen.unobserve(entry.target);
                }
            });
        }, { threshold: 0.4 });
        counters.forEach(function (el) { seen.observe(el); });
    } else {
        counters.forEach(countUp);
    }

    // ============================================================
    // 2. HOVER TOOLTIPS ON THE FORECAST CHARTS
    // ============================================================

    function showTip(stage, col) {
        var tip = $('.chart-tip', stage);
        if (!tip) return;

        $all('.hover-col.is-active', stage).forEach(function (c) { c.classList.remove('is-active'); });
        col.classList.add('is-active');

        var rows = [];
        try { rows = JSON.parse(col.getAttribute('data-rows') || '[]'); } catch (e) { rows = []; }

        var html = '<div class="tip-head">' +
            '<span class="tip-title">' + esc(col.getAttribute('data-title')) + '</span>' +
            '<span class="tip-badge ' + esc(col.getAttribute('data-badge-class')) + '">' +
            esc(col.getAttribute('data-badge')) + '</span></div>';
        rows.forEach(function (r) {
            html += '<div class="tip-row"><span>' + esc(r[0]) + '</span><span>' + esc(r[1]) + '</span></div>';
        });
        var note = col.getAttribute('data-note');
        if (note) html += '<p class="tip-note">' + esc(note) + '</p>';

        tip.innerHTML = html;
        tip.classList.add('is-visible');

        var stageRect = stage.getBoundingClientRect();
        var colRect = col.getBoundingClientRect();
        var cx = colRect.left - stageRect.left + colRect.width / 2;
        var ypct = parseFloat(col.getAttribute('data-ypct'));
        var cy = isNaN(ypct) ? stageRect.height * 0.3 : (ypct / 100) * stageRect.height;
        var tw = tip.offsetWidth;
        var th = tip.offsetHeight;

        var left = Math.min(Math.max(cx - tw / 2, 4), Math.max(stageRect.width - tw - 4, 4));
        var top = cy - th - 16;
        if (top < 4) top = Math.min(cy + 18, Math.max(stageRect.height - th - 4, 4));

        tip.style.left = left + 'px';
        tip.style.top = top + 'px';
    }

    function hideTip(stage) {
        var tip = $('.chart-tip', stage);
        if (tip) tip.classList.remove('is-visible');
        $all('.hover-col.is-active', stage).forEach(function (c) { c.classList.remove('is-active'); });
    }

    $all('[data-tip-stage]').forEach(function (stage) {
        function colFrom(target) {
            return target && target.closest ? target.closest('.hover-col') : null;
        }
        stage.addEventListener('pointermove', function (e) {
            var col = colFrom(e.target);
            if (col) showTip(stage, col);
        });
        stage.addEventListener('pointerdown', function (e) {
            var col = colFrom(e.target);
            if (col) showTip(stage, col);
        });
        stage.addEventListener('pointerleave', function () { hideTip(stage); });
        stage.addEventListener('focusin', function (e) {
            var col = colFrom(e.target);
            if (col) showTip(stage, col);
        });
        stage.addEventListener('focusout', function () { hideTip(stage); });
    });

    // ============================================================
    // 3. LEASE RISK DETAILS MODAL
    // ============================================================

    var modal = $('#rkModal');
    var body = $('#rkBody');
    var titleEl = $('#rkTitle');
    var eyebrowEl = $('#rkEyebrow');
    var openRecord = $('#rkOpenRecord');

    var detailData = {};
    var dataEl = $('#riskDetailData');
    if (dataEl) {
        try { detailData = JSON.parse(dataEl.textContent) || {}; } catch (e) { detailData = {}; }
    }

    var RATING_WORDS = {
        cleanliness: ['', 'Very poor', 'Poor', 'Fair', 'Good', 'Very good'],
        offerings: ['', 'None', 'Few', 'Some', 'Many', 'Fresh and plentiful'],
        plaque: ['', 'Damaged', 'Worn', 'Fair', 'Good', 'Clean and intact']
    };

    var lastTrigger = null;

    function initials(name) {
        var parts = String(name || '').trim().split(/\s+/).filter(Boolean);
        if (!parts.length) return '·';
        var first = parts[0].charAt(0);
        var last = parts.length > 1 ? parts[parts.length - 1].charAt(0) : '';
        return (first + last).toUpperCase();
    }

    function dots(value) {
        var out = '<span class="rk-dots" aria-hidden="true">';
        for (var i = 1; i <= 5; i++) out += '<i class="' + (i <= value ? 'on' : '') + '"></i>';
        return out + '</span>';
    }

    function inspRow(label, value, words) {
        return '<div class="rk-insp-row"><span>' + esc(label) + '</span>' + dots(value) +
            '<span class="rk-insp-word">' + esc(value + ' of 5 · ' + (words[value] || '')) + '</span></div>';
    }

    function daysText(days) {
        if (days === null || days === undefined) return '—';
        if (days < 0) return Math.abs(days) + ' day' + (Math.abs(days) === 1 ? '' : 's') + ' overdue';
        if (days === 0) return 'Ends today';
        if (days < 60) return days + ' day' + (days === 1 ? '' : 's') + ' left';
        var months = Math.round(days / 30.4);
        return 'about ' + months + ' months left';
    }

    function renderRisk(d) {
        var h = '';

        // 1. the warning comes first
        h += '<div class="rk-warning" role="note"><strong>This is a prediction only.</strong> ' +
            'The score shows a pattern in the office records. It does <strong>not</strong> judge ' +
            'the ability, capability, or willingness of the family to pay, and it says nothing about ' +
            'the family. It should only be used to decide who gets an early, kind reminder. ' +
            'People make every decision.</div>';

        // 2. the deceased
        h += '<div class="rk-person">';
        if (d.photo) {
            h += '<img class="rk-photo" src="' + esc(d.photo) + '" alt="Photo of ' + esc(d.name) + '" ' +
                'onerror="this.outerHTML=\'<div class=&quot;rk-photo-empty&quot;>' + esc(initials(d.name)) + '</div>\'">';
        } else {
            h += '<div class="rk-photo-empty">' + esc(initials(d.name)) + '</div>';
        }
        h += '<div><div class="rk-person-name">' + esc(d.name) + '</div>' +
            '<div class="rk-person-sub">Plot ' + esc(d.plot_key) + (d.status_label ? ' · ' + esc(d.status_label) : '') + '</div>' +
            '<dl class="rk-facts">' +
            '<dt>Born</dt><dd>' + esc(d.birth || '—') + '</dd>' +
            '<dt>Died</dt><dd>' + esc(d.death || '—') + '</dd>' +
            '<dt>Age</dt><dd>' + esc(d.age !== null && d.age !== undefined ? d.age + ' years old' : '—') + '</dd>' +
            '</dl></div></div>';

        // 3. score
        var score = Math.max(0, Math.min(100, Number(d.score) || 0));
        h += '<div class="rk-section"><h3>Risk score</h3>' +
            '<div class="rk-score"><span class="rk-score-num">' + esc(score) + '</span>' +
            '<span class="rk-score-of">out of 100</span>' +
            '<span class="rk-level is-' + esc(d.level) + '">' + esc(d.level_label) + '</span></div>' +
            '<div class="rk-gauge" role="img" aria-label="Score ' + esc(score) + ' out of 100">' +
            '<span class="z-low"></span><span class="z-med"></span><span class="z-high"></span>' +
            '<span class="rk-gauge-marker" id="rkMarker" style="left:0%"></span></div>' +
            '<div class="rk-gauge-scale"><span>0 · Low</span><span>30 · Medium</span><span>60 · High</span><span>100</span></div>' +
            '<p style="margin-top:10px">' + esc(d.level_text) + '</p></div>';

        // 4. why this lease was chosen
        h += '<div class="rk-section"><h3>Why the system chose this lease</h3>';
        if (d.reasons && d.reasons.length) {
            h += '<p>The score is the sum of the signs below. Each one is a pattern in the records, not a fact about the family.</p>';
            h += '<ul class="rk-reasons">';
            d.reasons.forEach(function (r) {
                h += '<li class="rk-reason"><div class="rk-reason-top"><span>' + esc(r.text) + '</span>' +
                    (r.points !== null && r.points !== undefined ? '<span class="rk-pts">+' + esc(r.points) + ' pts</span>' : '') +
                    '</div>' + (r.plain ? '<p>' + esc(r.plain) + '</p>' : '') + '</li>';
            });
            h += '</ul>';
        } else {
            h += '<p>No single sign stands out. This lease appears on the list because the list always shows the ten highest scores.</p>';
        }
        h += '</div>';

        // 5. the lease itself
        h += '<div class="rk-section"><h3>The lease</h3><div class="rk-grid">' +
            '<div><span>Current lease</span><span>' + esc(d.term_label || '—') + '</span></div>' +
            '<div><span>Lease ends</span><span>' + esc(d.due_date || '—') + '</span></div>' +
            '<div><span>Time</span><span>' + esc(daysText(d.days_to_end)) + '</span></div>' +
            '<div><span>Renewal fee</span><span>' + esc(money(d.amount_due)) + '</span></div>' +
            '<div><span>Payment on file</span><span>' + (d.unpaid ? 'Not yet recorded' : 'Recorded') + '</span></div>' +
            '<div><span>Office note</span><span>' + esc(d.due_text || '—') + '</span></div>' +
            '</div></div>';

        // 6. plot upkeep from the inspection
        h += '<div class="rk-section"><h3>Plot upkeep (latest inspection)</h3>';
        if (d.inspection) {
            var i = d.inspection;
            h += inspRow('Cleanliness', i.cleanliness, RATING_WORDS.cleanliness) +
                inspRow('Flowers or candles', i.offerings, RATING_WORDS.offerings) +
                inspRow('Plaque condition', i.plaque_condition, RATING_WORDS.plaque) +
                '<p style="margin-top:8px">Inspected on ' + esc(i.inspected_on_label) +
                (i.by ? ' by ' + esc(i.by) : '') + '. Engagement score: <strong>' + esc(i.engagement) + ' out of 100</strong>.</p>';
        } else {
            h += '<div class="rk-note-soft">No plot inspection is on file, so the system could not see how the plot is looked after. ' +
                'A small penalty is added for the unknown. Recording an inspection will make this score more accurate.</div>';
        }
        h += '<p style="margin-top:8px;font-size:12.5px;opacity:.8">Upkeep signs show how engaged a family is. ' +
            'A tidy plot does not prove a family can pay, and a bare plot does not mean they cannot. ' +
            'Many families live far away or visit only on certain days.</p></div>';

        // 7. suggested follow-up
        if (d.actions && d.actions.length) {
            h += '<div class="rk-section"><h3>What staff can do</h3><ul class="rk-actions-list">';
            d.actions.forEach(function (a) { h += '<li>' + esc(a) + '</li>'; });
            h += '</ul></div>';
        }

        h += '<div class="rk-final"><strong>Remember:</strong> this score is a prediction made from the records. ' +
            'It is not a verdict on the family, and it is never a reason to remove a record or treat anyone differently.</div>';

        return h;
    }

    function openRisk(plot, trigger) {
        var d = detailData[plot];
        if (!d || !modal) return;
        lastTrigger = trigger || null;

        eyebrowEl.textContent = 'LEASE RENEWAL RISK · ' + d.plot_key;
        titleEl.textContent = d.name;
        body.innerHTML = renderRisk(d);
        body.scrollTop = 0;
        if (openRecord) openRecord.setAttribute('href', d.record_url || '#');

        modal.classList.add('is-open');
        modal.setAttribute('aria-hidden', 'false');
        document.body.classList.add('rk-open');

        // animate the gauge marker
        var marker = $('#rkMarker');
        if (marker) {
            var pct = Math.max(0, Math.min(100, Number(d.score) || 0));
            requestAnimationFrame(function () {
                requestAnimationFrame(function () { marker.style.left = pct + '%'; });
            });
        }
        var closeBtn = $('#rkClose');
        if (closeBtn) closeBtn.focus();
    }

    function closeRisk() {
        if (!modal) return;
        modal.classList.remove('is-open');
        modal.setAttribute('aria-hidden', 'true');
        document.body.classList.remove('rk-open');
        if (lastTrigger && lastTrigger.focus) lastTrigger.focus();
    }

    if (modal) {
        document.addEventListener('click', function (e) {
            var btn = e.target.closest ? e.target.closest('.js-risk-open') : null;
            if (btn) {
                e.preventDefault();
                openRisk(btn.getAttribute('data-plot'), btn);
            }
        });
        $('#rkClose').addEventListener('click', closeRisk);
        $('#rkDone').addEventListener('click', closeRisk);
        modal.addEventListener('mousedown', function (e) {
            if (e.target === modal) closeRisk();
        });
        document.addEventListener('keydown', function (e) {
            if (e.key === 'Escape' && modal.classList.contains('is-open')) closeRisk();
        });
    }

})();