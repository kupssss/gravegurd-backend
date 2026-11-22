(function () {
    'use strict';

    // These two must match LEASE_TERM_YEARS and BURIAL_OFFSET_DAYS in models.py
    var LEASE_TERM_YEARS = 5;
    var BURIAL_OFFSET_DAYS = 5;

    var PLACEHOLDER_ID = '987654321';

    // ---------- helpers ----------

    function byId(id) { return document.getElementById(id); }

    function readJSON(id, fallback) {
        var el = byId(id);
        if (!el) return fallback;
        try { return JSON.parse(el.textContent); } catch (e) { return fallback; }
    }

    function esc(value) {
        return String(value === null || value === undefined ? '' : value)
            .replace(/&/g, '&amp;')
            .replace(/</g, '&lt;')
            .replace(/>/g, '&gt;')
            .replace(/"/g, '&quot;')
            .replace(/'/g, '&#39;');
    }

    var records = readJSON('recordsData', {});

    // ---------- modal open / close ----------

    function openModal(el) {
        if (!el) return;
        el.classList.add('open', 'active', 'is-open');
        el.setAttribute('aria-hidden', 'false');
        document.body.classList.add('modal-open');
    }

    function closeModal(el) {
        if (!el) return;
        el.classList.remove('open', 'active', 'is-open');
        el.setAttribute('aria-hidden', 'true');
        if (!document.querySelector('.modal-overlay.is-open')) {
            document.body.classList.remove('modal-open');
        }
    }

    function wireOverlay(el) {
        if (!el) return;
        el.addEventListener('mousedown', function (e) {
            if (e.target === el) closeModal(el);
        });
    }

    document.addEventListener('keydown', function (e) {
        if (e.key !== 'Escape') return;
        var open = document.querySelectorAll('.modal-overlay.is-open');
        if (open.length) closeModal(open[open.length - 1]);
    });

    // ============================================================
    // DETAIL MODAL
    // ============================================================

    var detailModal = byId('detailModal');
    var detailBody = byId('detailBody');
    var detailTitle = byId('detailTitle');
    var detailEyebrow = byId('detailEyebrow');
    var currentDetailId = null;

    function row(label, value, wide) {
        var shown = (value === '' || value === null || value === undefined) ? '—' : value;
        return '<div class="detail-row' + (wide ? ' wide' : '') + '">' +
            '<dt>' + esc(label) + '</dt><dd>' + esc(shown) + '</dd></div>';
    }

    function rowHtml(label, html) {
        return '<div class="detail-row"><dt>' + esc(label) + '</dt><dd>' + html + '</dd></div>';
    }

    function section(title, inner) {
        return '<section class="detail-section">' +
            '<h3 class="detail-section-title">' + esc(title) + '</h3>' +
            '<dl class="detail-grid">' + inner + '</dl></section>';
    }

    function initials(name) {
        var parts = String(name || '').trim().split(/\s+/).filter(Boolean);
        if (!parts.length) return '·';
        var first = parts[0].charAt(0);
        var last = parts.length > 1 ? parts[parts.length - 1].charAt(0) : '';
        return (first + last).toUpperCase();
    }

    function renderDetail(r) {
        var html = '';
        var paymentsUrl = detailBody.getAttribute('data-payments-url') || '#';

        if (r.status === 'vacant') {
            html += section('Plot', row('Plot key', r.plot_key) + row('Position', r.position) + row('Status', r.status_label));
            html += '<p class="detail-note">This plot is vacant. There is no deceased, lease or payment on file.</p>';
            return html;
        }

        // hero: photo + headline
        html += '<div class="detail-hero">';
        if (r.photo) {
            html += '<img class="detail-photo" src="' + esc(r.photo) + '" alt="Photo of ' + esc(r.name) + '" ' +
                'onerror="this.outerHTML=\'<div class=&quot;detail-photo detail-photo-empty&quot;>' + esc(initials(r.name)) + '</div>\'">';
        } else {
            html += '<div class="detail-photo detail-photo-empty">' + esc(initials(r.name)) + '</div>';
        }
        html += '<div class="detail-hero-text">' +
            '<div class="detail-hero-name">' + esc(r.name || 'Unnamed') + '</div>' +
            '<div class="detail-hero-sub">' + esc(r.plot_key) + ' · ' + esc(r.status_label) + '</div>';
        if (r.quote) {
            html += '<div class="detail-hero-quote">“' + esc(r.quote) + '”</div>';
        }
        html += '</div></div>';

        // plot
        html += section('Plot',
            row('Plot key', r.plot_key) +
            row('Position', r.position) +
            row('Status', r.status_label)
        );

        // deceased
        var ageText = r.age === '?' ? 'Cannot be worked out' : (r.age ? r.age + ' years old' : '');
        html += section('The deceased',
            row('Full name', r.name) +
            row('Age', ageText) +
            row('Born', r.birth_label) +
            row('Died', r.death_label)
        );

        // lease
        if (r.lease_end) {
            var tag = '<span class="lease-tag lease-' + esc(r.lease_status) + '">' + esc(r.lease_term_label) + '</span>';
            html += section('Lease (automatic)',
                rowHtml('Current lease', tag) +
                row('Renewals so far', r.renewal_count) +
                row('Lease started', r.lease_start) +
                row('Current term ends', r.lease_end) +
                row('Time left', r.time_left) +
                row('Lease status', r.lease_status_label)
            );
        } else {
            html += section('Lease', row('Lease', 'Cannot be worked out. The death date is missing or unreadable.', true));
        }

        // payment
        var payStatusClass = r.renewal_due ? 'payment-due' : (r.payment_status === 'Paid' ? 'payment-paid' : 'payment-unpaid');
        html += section('Payment',
            rowHtml('Payment status', '<span class="payment-tag ' + payStatusClass + '">' + esc(r.payment_status) + '</span>') +
            row('Last paid on', r.paid_on) +
            row('Fee per term (₱)', r.payment_amount) +
            row('Total paid (₱)', r.total_paid) +
            row('Payments recorded', r.payment_count)
        );

        if (r.renewal_due || !r.is_paid) {
            html += '<p class="detail-note detail-note-warn">' +
                (r.renewal_due ? 'A renewal payment is due for this lease. ' : 'No payment has been recorded yet. ') +
                '<a href="' + esc(paymentsUrl) + '">Go to Payments</a></p>';
        }

        if (r.payments && r.payments.length) {
            html += '<section class="detail-section"><h3 class="detail-section-title">Payment history</h3>' +
                '<div class="detail-table-wrap"><table class="detail-table"><thead><tr>' +
                '<th>Receipt</th><th>Date</th><th>Amount (₱)</th><th>Method</th><th>Reference</th><th>Recorded by</th>' +
                '</tr></thead><tbody>';
            r.payments.forEach(function (p) {
                html += '<tr><td>' + esc(p.receipt_no) + '</td><td>' + esc(p.paid_on) + '</td><td>' +
                    esc(p.amount) + '</td><td>' + esc(p.method) + '</td><td>' + esc(p.reference_no || '—') +
                    '</td><td>' + esc(p.recorded_by || '—') + '</td></tr>';
            });
            html += '</tbody></table></div></section>';
        }

        // verification + notes
        html += section('Verification',
            row('Verified against the ledger', r.verified ? 'Checked' : 'Pending') +
            row('Internal notes', r.notes, true)
        );

        // audit
        html += section('Audit',
            row('Created by', r.created_by) +
            row('Created', r.created_at) +
            row('Last updated by', r.updated_by) +
            row('Last updated', r.updated_at)
        );

        return html;
    }

    function openDetail(id) {
        var r = records[String(id)];
        if (!r || !detailModal) return;
        currentDetailId = r.id;
        detailEyebrow.textContent = 'MEMORIAL RECORD · ' + r.plot_key;
        detailTitle.textContent = r.status === 'vacant' ? 'Vacant plot' : (r.name || 'Unnamed');
        detailBody.innerHTML = renderDetail(r);
        detailBody.scrollTop = 0;
        openModal(detailModal);
    }

    wireOverlay(detailModal);
    if (byId('closeDetailModal')) byId('closeDetailModal').addEventListener('click', function () { closeModal(detailModal); });
    if (byId('detailClose')) byId('detailClose').addEventListener('click', function () { closeModal(detailModal); });
    if (byId('detailEdit')) {
        byId('detailEdit').addEventListener('click', function () {
            var id = currentDetailId;
            closeModal(detailModal);
            if (id !== null) openEdit(id);
        });
    }

    // click a row, or press Enter on it
    document.querySelectorAll('tr.row-clickable').forEach(function (tr) {
        tr.addEventListener('click', function (e) {
            if (e.target.closest('.col-actions')) return;
            openDetail(tr.getAttribute('data-record-id'));
        });
        tr.addEventListener('keydown', function (e) {
            if (e.target !== tr) return;
            if (e.key === 'Enter' || e.key === ' ') {
                e.preventDefault();
                openDetail(tr.getAttribute('data-record-id'));
            }
        });
    });

    // ============================================================
    // ADD / UPDATE MODAL
    // ============================================================

    var formModal = byId('graveModal');
    var form = byId('graveForm');

    // the rest of the file only matters if the person is allowed to edit
    if (formModal && form) {

        var mode = 'add';
        var originalStatus = 'occupied';
        var addUrl = form.getAttribute('data-add-url');
        var updateUrl = form.getAttribute('data-update-url');

        var statusSelect = form.elements['status'];
        var birthEl = form.elements['birth_date'];
        var deathEl = form.elements['death_date'];
        var sections = form.querySelectorAll('[data-section]');
        var paymentFields = byId('paymentFields');
        var paymentNote = byId('paymentNote');
        var leasePreview = byId('leasePreview');
        var todayIso = deathEl.getAttribute('max');

        var FORM_NAMES = [
            'cluster', 'column_no', 'row_no', 'status', 'name',
            'birth_date', 'death_date', 'quote', 'notes', 'photo_url',
            'payment_amount', 'paid_on'
        ];

        function setFormValues(v) {
            FORM_NAMES.forEach(function (n) {
                var el = form.elements[n];
                if (el && v[n] !== undefined && v[n] !== null) el.value = v[n];
            });
            if (v.is_paid !== undefined) {
                form.elements['is_paid'].checked = (v.is_paid === 'on' || v.is_paid === true);
            }
            if (v.verified !== undefined) {
                form.elements['verified'].checked = (v.verified === 'on' || v.verified === true);
            }
        }

        function resetHints() {
            ['birthHint', 'deathHint'].forEach(function (id) {
                var el = byId(id);
                el.textContent = el.getAttribute('data-default');
                el.classList.remove('text-warning');
            });
            byId('photoHint').textContent = '';
        }

        function setModalText(eyebrow, title, submit) {
            byId('formEyebrow').textContent = eyebrow;
            byId('graveModalTitle').textContent = title;
            byId('formSubmit').textContent = submit;
        }

        function removeServerError() {
            var err = form.querySelector('.modal-error');
            if (err) err.parentNode.removeChild(err);
        }

        // ---- calendar limits: birth <= death <= today ----

        function updateDateLimits() {
            deathEl.min = birthEl.value || '';
            birthEl.max = deathEl.value || todayIso || '';
        }

        // ---- show / hide sections for Vacant ----

        function updateVisibility() {
            var isVacant = statusSelect.value === 'vacant';
            sections.forEach(function (s) { s.style.display = isVacant ? 'none' : ''; });
        }

        // ---- live lease preview (mirrors models.py) ----

        function parseIso(iso) {
            if (!iso) return null;
            var p = iso.split('-');
            if (p.length !== 3) return null;
            return new Date(+p[0], +p[1] - 1, +p[2]);
        }

        function addYears(d, years) {
            var r = new Date(d.getFullYear() + years, d.getMonth(), d.getDate());
            if (r.getMonth() !== d.getMonth()) {
                r = new Date(d.getFullYear() + years, d.getMonth(), 28);
            }
            return r;
        }

        function diffYMD(s, e) {
            if (e <= s) return [0, 0, 0];
            var y = e.getFullYear() - s.getFullYear();
            var m = e.getMonth() - s.getMonth();
            var d = e.getDate() - s.getDate();
            if (d < 0) {
                m -= 1;
                d += new Date(e.getFullYear(), e.getMonth(), 0).getDate();
            }
            if (m < 0) { y -= 1; m += 12; }
            return [y, m, d];
        }

        function ordinal(n) {
            var s = 'th';
            if (!(n % 100 >= 10 && n % 100 <= 20)) {
                s = { 1: 'st', 2: 'nd', 3: 'rd' }[n % 10] || 'th';
            }
            return n + s;
        }

        function plural(n, word) { return n + ' ' + word + (n === 1 ? '' : 's'); }

        function fmtDate(d) {
            return d.toLocaleDateString('en-US', { month: 'short', day: 'numeric', year: 'numeric' });
        }

        function updateLeasePreview() {
            var death = parseIso(deathEl.value);
            if (!death) {
                leasePreview.textContent = 'Pick a death date to see the lease term and the time left.';
                return;
            }
            var start = new Date(death.getFullYear(), death.getMonth(), death.getDate() + BURIAL_OFFSET_DAYS);
            var now = new Date();
            var today = new Date(now.getFullYear(), now.getMonth(), now.getDate());
            var n = 1;
            while (addYears(start, LEASE_TERM_YEARS * n) <= today) { n += 1; }
            var end = addYears(start, LEASE_TERM_YEARS * n);
            var t = diffYMD(today, end);

            var parts = [];
            if (t[0]) parts.push(plural(t[0], 'year'));
            if (t[1]) parts.push(plural(t[1], 'month'));
            if (t[2] || !parts.length) parts.push(plural(t[2], 'day'));

            leasePreview.innerHTML =
                '<strong>' + esc(ordinal(n)) + ' lease</strong> · ' +
                'started ' + esc(fmtDate(start)) + ' · ' +
                'ends ' + esc(fmtDate(end)) + ' · ' +
                '<strong>' + esc(parts.join(', ')) + ' left</strong>' +
                (n > 1 ? '<br><span class="lease-auto-sub">This is renewal number ' + (n - 1) + '.</span>' : '');
        }

        function updateAll() {
            updateVisibility();
            updateDateLimits();
            updateLeasePreview();
        }

        statusSelect.addEventListener('change', updateAll);
        birthEl.addEventListener('change', updateAll);
        deathEl.addEventListener('change', updateAll);

        // ---- open as Add ----

        function openAdd() {
            mode = 'add';
            originalStatus = 'occupied';
            removeServerError();
            form.reset();
            resetHints();
            form.action = addUrl;
            setModalText('NEW MEMORIAL RECORD', 'Add to the ledger', 'Save Record');
            paymentFields.style.display = '';
            paymentNote.style.display = 'none';
            updateAll();
            openModal(formModal);
        }

        // ---- open as Update ----

        function openEdit(id) {
            var r = records[String(id)];
            if (!r) return;

            mode = 'edit';
            originalStatus = r.status;
            removeServerError();
            form.reset();
            resetHints();
            form.action = updateUrl.replace(PLACEHOLDER_ID, r.id);
            setModalText('UPDATE MEMORIAL RECORD · ' + r.plot_key, 'Update record', 'Save Changes');

            setFormValues({
                cluster: r.cluster,
                column_no: r.column_no,
                row_no: r.row_no,
                status: r.status,
                name: r.name,
                birth_date: r.birth_iso,
                death_date: r.death_iso,
                quote: r.quote,
                notes: r.notes,
                photo_url: r.photo_url,
                verified: r.verified
            });

            if (r.birth_text && !r.birth_iso) {
                var bh = byId('birthHint');
                bh.textContent = 'The saved entry "' + r.birth_text + '" cannot be read. Pick the date again.';
                bh.classList.add('text-warning');
            }
            if (r.death_text && !r.death_iso) {
                var dh = byId('deathHint');
                dh.textContent = 'The saved entry "' + r.death_text + '" cannot be read. Pick the date again.';
                dh.classList.add('text-warning');
            }
            if (r.photo) {
                byId('photoHint').textContent = 'A photo is already saved. Upload a new one only to replace it.';
            }

            // once a payment exists, further payments go through the Payments page
            if (r.is_paid) {
                paymentFields.style.display = 'none';
                paymentNote.style.display = '';
            } else {
                paymentFields.style.display = '';
                paymentNote.style.display = 'none';
            }

            updateAll();
            openModal(formModal);
        }

        // expose for the detail modal's "Edit record" button
        window.__openEditRecord = openEdit;

        // ---- buttons ----

        ['openGraveModal', 'openGraveModalFromEmpty'].forEach(function (id) {
            var b = byId(id);
            if (b) b.addEventListener('click', openAdd);
        });

        document.querySelectorAll('[data-edit-id]').forEach(function (b) {
            b.addEventListener('click', function (e) {
                e.stopPropagation();
                openEdit(b.getAttribute('data-edit-id'));
            });
        });

        ['closeGraveModal', 'cancelGraveModal'].forEach(function (id) {
            var b = byId(id);
            if (b) b.addEventListener('click', function () { closeModal(formModal); });
        });
        wireOverlay(formModal);

        // ---- submit checks ----

        form.addEventListener('submit', function (e) {
            if (mode === 'edit' && statusSelect.value === 'vacant' && originalStatus !== 'vacant') {
                var ok = window.confirm(
                    'Changing this record to Vacant will erase the name, dates, photo and lease details. Continue?'
                );
                if (!ok) { e.preventDefault(); return; }
            }
            if (statusSelect.value !== 'vacant' && birthEl.value && deathEl.value && birthEl.value > deathEl.value) {
                e.preventDefault();
                window.alert('The death date cannot be before the birth date.');
            }
        });

        // ---- reopen after a server-side error, with the typed values restored ----

        var ui = readJSON('uiState', {});
        var posted = readJSON('formData', {});

        if (ui.open === 'add') {
            // openAdd removes the server error box, so keep its text and put it back
            var errBoxAdd = form.querySelector('.modal-error');
            var errCloneAdd = errBoxAdd ? errBoxAdd.cloneNode(true) : null;
            openAdd();
            setFormValues(posted);
            updateAll();
            if (errCloneAdd) form.insertBefore(errCloneAdd, form.firstChild.nextSibling);
        } else if (ui.open === 'edit' && ui.edit_id !== null && records[String(ui.edit_id)]) {
            // openEdit removes the server error box, so keep its text and put it back
            var errBox = form.querySelector('.modal-error');
            var errClone = errBox ? errBox.cloneNode(true) : null;
            openEdit(ui.edit_id);
            setFormValues(posted);
            updateAll();
            if (errClone) form.insertBefore(errClone, form.firstChild.nextSibling);
        }
    }

    // the detail modal's Edit button calls openEdit before it is defined in scope,
    // so route it through window when the form exists
    function openEdit(id) {
        if (typeof window.__openEditRecord === 'function') window.__openEditRecord(id);
    }

})();