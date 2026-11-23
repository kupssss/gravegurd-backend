/* admin-graves.js */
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
        try {
            var parsed = JSON.parse(el.textContent);
            return parsed === null || parsed === '' ? fallback : parsed;
        } catch (e) { return fallback; }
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
    var inspections = readJSON('inspectionData', {});
    var inspectionRestore = readJSON('inspectionForm', {});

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

        html += section('Plot',
            row('Plot key', r.plot_key) +
            row('Position', r.position) +
            row('Status', r.status_label)
        );

        var ageText = r.age === '?' ? 'Cannot be worked out' : (r.age ? r.age + ' years old' : '');
        html += section('The deceased',
            row('Full name', r.name) +
            row('Age', ageText) +
            row('Born', r.birth_label) +
            row('Died', r.death_label)
        );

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

        html += section('Verification',
            row('Verified against the ledger', r.verified ? 'Checked' : 'Pending') +
            row('Internal notes', r.notes, true)
        );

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

        var inspectionButton = byId('detailInspection');
        if (inspectionButton) {
            inspectionButton.style.display = r.status === 'vacant' ? 'none' : '';
        }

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
    // PLOT INSPECTION MODAL
    // ============================================================

    var inspModal = byId('inspectionModal');
    var inspView = byId('inspView');
    var inspViewActions = byId('inspViewActions');
    var inspEditBtn = byId('inspEdit');
    var inspForm = byId('inspForm');
    var inspError = byId('inspError');
    var inspErrorText = byId('inspErrorText');
    var currentInspectionId = null;

    var RATING_WORDS = { 1: 'Very poor', 2: 'Poor', 3: 'Fair', 4: 'Good', 5: 'Very good' };

    function ratingText(value) {
        return value + ' of 5, ' + (RATING_WORDS[value] || '');
    }

    function engagementWord(score) {
        if (score < 35) return 'Poor';
        if (score < 65) return 'Fair';
        return 'Good';
    }

    function hideInspectionError() {
        if (inspError) inspError.style.display = 'none';
    }

    function showInspectionView() {
        var rec = inspections[String(currentInspectionId)];
        if (!rec || !inspModal) return;

        byId('inspTitle').textContent = rec.plot_key + (rec.name ? ' · ' + rec.name : '');

        var item = rec.latest;
        if (!item) {
            inspView.innerHTML = '<p class="detail-note">No inspection has been recorded for this plot yet.</p>';
            if (inspEditBtn) inspEditBtn.textContent = 'Add details';
        } else {
            inspView.innerHTML = section('Latest inspection',
                row('Inspected on', item.inspected_on_label) +
                row('Inspected by', item.by) +
                row('Inspections on file', rec.count) +
                row('Cleanliness', ratingText(item.cleanliness)) +
                row('Flowers or candles', ratingText(item.offerings)) +
                row('Plaque condition', ratingText(item.plaque_condition)) +
                row('Engagement score', item.engagement + ' out of 100, ' + engagementWord(item.engagement)) +
                row('Notes', item.notes, true)
            );
            if (inspEditBtn) inspEditBtn.textContent = 'Update';
        }

        inspView.style.display = '';
        inspViewActions.style.display = '';
        if (inspForm) inspForm.style.display = 'none';
        hideInspectionError();
    }

    function showInspectionError(message) {
        if (!inspError) return;
        if (inspErrorText) {
            inspErrorText.textContent = message;
        } else {
            inspError.textContent = message;
        }
        inspError.style.display = '';
    }

    function showInspectionForm() {
        if (!inspForm) return;
        var rec = inspections[String(currentInspectionId)];
        var item = rec ? rec.latest : null;

        hideInspectionError();
        byId('inspDate').value = item ? item.inspected_on : '';
        byId('inspCleanliness').value = item ? String(item.cleanliness) : '';
        byId('inspOfferings').value = item ? String(item.offerings) : '';
        byId('inspPlaque').value = item ? String(item.plaque_condition) : '';
        byId('inspNotes').value = item ? item.notes : '';

        inspView.style.display = 'none';
        inspViewActions.style.display = 'none';
        inspForm.style.display = '';
    }

    function openInspection(id) {
        if (!inspModal) return;
        if (!inspections[String(id)]) {
            window.alert('No inspection data is available for this record. Reload the page and try again.');
            return;
        }
        currentInspectionId = id;
        showInspectionView();
        openModal(inspModal);
    }

    wireOverlay(inspModal);
    if (byId('inspClose')) byId('inspClose').addEventListener('click', function () { closeModal(inspModal); });
    if (byId('inspDone')) byId('inspDone').addEventListener('click', function () { closeModal(inspModal); });
    if (byId('detailInspection')) {
        byId('detailInspection').addEventListener('click', function () {
            if (currentDetailId !== null) openInspection(currentDetailId);
        });
    }
    if (inspEditBtn) inspEditBtn.addEventListener('click', showInspectionForm);

    if (inspForm) {
        byId('inspCancel').addEventListener('click', showInspectionView);

        inspForm.addEventListener('submit', function (e) {
            e.preventDefault();
            var saveBtn = byId('inspSave');
            var url = inspForm.getAttribute('data-url').replace(PLACEHOLDER_ID, currentInspectionId);
            saveBtn.disabled = true;
            hideInspectionError();

            fetch(url, {
                method: 'POST',
                body: new FormData(inspForm),
                credentials: 'same-origin',
                headers: { 'X-Requested-With': 'XMLHttpRequest' }
            })
                .then(function (response) { return response.json(); })
                .then(function (result) {
                    if (result.ok) {
                        inspections[String(currentInspectionId)].latest = result.inspection;
                        inspections[String(currentInspectionId)].count = result.count;
                        showInspectionView();
                    } else {
                        showInspectionError(result.error || 'The inspection could not be saved.');
                    }
                })
                .catch(function () {
                    showInspectionError('The inspection could not be saved. Reload the page and try again.');
                })
                .then(function () {
                    saveBtn.disabled = false;
                });
        });
    }

    // ============================================================
    // ADD / UPDATE MODAL
    // ============================================================

    var formModal = byId('graveModal');
    var form = byId('graveForm');

    if (formModal && form) {

        var mode = 'add';
        var originalStatus = 'occupied';
        var addUrl = form.getAttribute('data-add-url');
        var updateUrl = form.getAttribute('data-update-url');

        var statusSelect = form.elements['status'];
        // birthEl / deathEl are the HIDDEN inputs that hold the real YYYY-MM-DD value
        var birthEl = form.elements['birth_date'];
        var deathEl = form.elements['death_date'];
        var sections = form.querySelectorAll('[data-section]');
        var paymentFields = byId('paymentFields');
        var paymentNote = byId('paymentNote');
        var leasePreview = byId('leasePreview');
        var todayIso = byId('death_date_picker').getAttribute('max');

        var FORM_NAMES = [
            'cluster', 'column_no', 'row_no', 'status', 'name',
            'birth_date', 'death_date', 'quote', 'notes', 'photo_url',
            'payment_amount', 'paid_on'
        ];

        var INSPECTION_NAMES = [
            'insp_cleanliness', 'insp_offerings', 'insp_plaque_condition',
            'insp_inspected_on', 'insp_notes'
        ];

        // ----------------------------------------------------------
        // Date fields: typed / pasted text + calendar
        // The visible text box is for people. The hidden input (birth_date /
        // death_date) always holds YYYY-MM-DD, which is what the server reads.
        // ----------------------------------------------------------

        var MONTH_FULL = ['january', 'february', 'march', 'april', 'may', 'june',
            'july', 'august', 'september', 'october', 'november', 'december'];
        var MONTH_SHORT = ['Jan', 'Feb', 'Mar', 'Apr', 'May', 'Jun',
            'Jul', 'Aug', 'Sep', 'Oct', 'Nov', 'Dec'];

        function pad2(n) { return (n < 10 ? '0' : '') + n; }

        function monthIndex(word) {
            for (var i = 0; i < 12; i++) {
                if (MONTH_FULL[i] === word ||
                    MONTH_FULL[i].slice(0, 3) === word ||
                    (i === 8 && word === 'sept')) {
                    return i + 1;
                }
            }
            return 0;
        }

        function toIso(y, m, d) {
            if (y < 1000) return null;
            var dt = new Date(y, m - 1, d);
            if (dt.getFullYear() !== y || dt.getMonth() !== m - 1 || dt.getDate() !== d) return null;
            return y + '-' + pad2(m) + '-' + pad2(d);
        }

        // '' = empty box, ISO string = readable, null = cannot be read
        function parseTypedDate(raw) {
            var s = String(raw || '').trim().toLowerCase()
                .replace(/\u00a0/g, ' ')
                .replace(/[\u2013\u2014]/g, '-')
                .replace(/\s+/g, ' ');
            if (!s) return '';
            var m, mi;

            // 1955-12-05
            if ((m = s.match(/^(\d{4})-(\d{1,2})-(\d{1,2})$/))) {
                return toIso(+m[1], +m[2], +m[3]);
            }
            // 12/05/1955 or 12-05-1955  (month first, same as the server)
            if ((m = s.match(/^(\d{1,2})[\/-](\d{1,2})[\/-](\d{4})$/))) {
                return toIso(+m[3], +m[1], +m[2]);
            }
            // Dec 5, 1955 | Dec. 05,1955 | December 5th 1955
            if ((m = s.match(/^([a-z]+)\.?\s*(\d{1,2})(?:st|nd|rd|th)?,?\s*(\d{4})$/))) {
                mi = monthIndex(m[1]);
                return mi ? toIso(+m[3], mi, +m[2]) : null;
            }
            // 5 Dec 1955 | 5th of December, 1955
            if ((m = s.match(/^(\d{1,2})(?:st|nd|rd|th)?(?:\s+of)?\s+([a-z]+)\.?,?\s*(\d{4})$/))) {
                mi = monthIndex(m[2]);
                return mi ? toIso(+m[3], mi, +m[1]) : null;
            }
            return null;
        }

        function formatIso(iso) {
            var p = String(iso).split('-');
            return MONTH_SHORT[+p[1] - 1] + ' ' + (+p[2]) + ', ' + p[0];
        }

        var dateCombos = [
            {
                text: byId('birth_date_text'), hidden: birthEl,
                picker: byId('birth_date_picker'), button: byId('birth_date_btn'),
                hint: byId('birthHint')
            },
            {
                text: byId('death_date_text'), hidden: deathEl,
                picker: byId('death_date_picker'), button: byId('death_date_btn'),
                hint: byId('deathHint')
            }
        ];

        function setDate(c, iso) {
            c.hidden.value = iso || '';
            c.picker.value = iso || '';
            c.text.value = iso ? formatIso(iso) : '';
        }

        function clearDates() {
            // form.reset() does not clear hidden inputs, so do it here
            dateCombos.forEach(function (c) { setDate(c, ''); });
        }

        function showDateHint(c, message) {
            if (message) {
                c.hint.textContent = message;
                c.hint.classList.add('text-warning');
            } else {
                c.hint.textContent = c.hint.getAttribute('data-default');
                c.hint.classList.remove('text-warning');
            }
        }

        // Read what is in the text box. Returns true when it is empty or readable.
        function commitDate(c) {
            var raw = c.text.value.trim();
            if (!raw) {
                setDate(c, '');
                showDateHint(c, '');
                return true;
            }
            var iso = parseTypedDate(raw);
            if (!iso) {
                c.hidden.value = '';
                c.picker.value = '';
                showDateHint(c, 'Cannot read "' + raw + '". Try Dec 5, 1955 or 1955-12-05, or use the calendar.');
                return false;
            }
            if (todayIso && iso > todayIso) {
                c.hidden.value = '';
                c.picker.value = '';
                showDateHint(c, 'This date is in the future.');
                return false;
            }
            setDate(c, iso);
            showDateHint(c, '');
            return true;
        }

        // After code sets the hidden value (edit / restore after an error),
        // show it in the text box.
        function syncDateTexts() {
            dateCombos.forEach(function (c) {
                if (c.hidden.value) {
                    c.text.value = formatIso(c.hidden.value);
                    c.picker.value = c.hidden.value;
                }
            });
        }

        dateCombos.forEach(function (c) {
            c.text.addEventListener('change', function () { commitDate(c); updateAll(); });
            c.text.addEventListener('paste', function () {
                setTimeout(function () { commitDate(c); updateAll(); }, 0);
            });
            c.text.addEventListener('keydown', function (e) {
                if (e.key === 'Enter') {
                    e.preventDefault();      // Enter should read the date, not submit the form
                    commitDate(c);
                    updateAll();
                }
            });
            c.picker.addEventListener('change', function () {
                setDate(c, c.picker.value);
                showDateHint(c, '');
                updateAll();
            });
            c.button.addEventListener('click', function () {
                if (typeof c.picker.showPicker === 'function') {
                    try { c.picker.showPicker(); } catch (err) { c.picker.focus(); }
                } else {
                    c.picker.focus();
                    c.picker.click();
                }
            });
        });

        // ----------------------------------------------------------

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

        function setInspectionFields(v) {
            INSPECTION_NAMES.forEach(function (n) {
                var el = form.elements[n];
                if (el && v[n] !== undefined && v[n] !== null) el.value = v[n];
            });
        }

        function fillInspectionFromRecord(id) {
            var rec = inspections[String(id)];
            var item = rec ? rec.latest : null;
            setInspectionFields({
                insp_cleanliness: item ? String(item.cleanliness) : '',
                insp_offerings: item ? String(item.offerings) : '',
                insp_plaque_condition: item ? String(item.plaque_condition) : '',
                insp_inspected_on: item ? item.inspected_on : '',
                insp_notes: item ? item.notes : ''
            });
        }

        function hasInspectionRestore() {
            return INSPECTION_NAMES.some(function (n) { return inspectionRestore[n]; });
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

        function updateDateLimits() {
            // the calendars cannot pick a death date before the birth date, and the reverse
            byId('death_date_picker').min = birthEl.value || '';
            byId('birth_date_picker').max = deathEl.value || todayIso || '';
        }

        function updateVisibility() {
            var isVacant = statusSelect.value === 'vacant';
            sections.forEach(function (s) { s.style.display = isVacant ? 'none' : ''; });
        }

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
            syncDateTexts();
            updateVisibility();
            updateDateLimits();
            updateLeasePreview();
        }

        statusSelect.addEventListener('change', updateAll);

        function openAdd() {
            mode = 'add';
            originalStatus = 'occupied';
            removeServerError();
            form.reset();
            clearDates();
            resetHints();
            form.action = addUrl;
            setModalText('NEW MEMORIAL RECORD', 'Add to the ledger', 'Save Record');
            paymentFields.style.display = '';
            paymentNote.style.display = 'none';
            updateAll();
            openModal(formModal);
        }

        function openEditForm(id) {
            var r = records[String(id)];
            if (!r) return;

            mode = 'edit';
            originalStatus = r.status;
            removeServerError();
            form.reset();
            clearDates();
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

            fillInspectionFromRecord(r.id);

            if (r.birth_text && !r.birth_iso) {
                var bh = byId('birthHint');
                bh.textContent = 'The saved entry "' + r.birth_text + '" cannot be read. Type or pick the date again.';
                bh.classList.add('text-warning');
            }
            if (r.death_text && !r.death_iso) {
                var dh = byId('deathHint');
                dh.textContent = 'The saved entry "' + r.death_text + '" cannot be read. Type or pick the date again.';
                dh.classList.add('text-warning');
            }
            if (r.photo) {
                byId('photoHint').textContent = 'A photo is already saved. Upload a new one only to replace it.';
            }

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

        window.__openEditRecord = openEditForm;

        ['openGraveModal', 'openGraveModalFromEmpty'].forEach(function (id) {
            var b = byId(id);
            if (b) b.addEventListener('click', openAdd);
        });

        document.querySelectorAll('[data-edit-id]').forEach(function (b) {
            b.addEventListener('click', function (e) {
                e.stopPropagation();
                openEditForm(b.getAttribute('data-edit-id'));
            });
        });

        ['closeGraveModal', 'cancelGraveModal'].forEach(function (id) {
            var b = byId(id);
            if (b) b.addEventListener('click', function () { closeModal(formModal); });
        });
        wireOverlay(formModal);

        form.addEventListener('submit', function (e) {
            // 1) read anything still sitting in the date text boxes
            if (statusSelect.value !== 'vacant') {
                var datesOk = true;
                dateCombos.forEach(function (c) {
                    if (!commitDate(c)) datesOk = false;
                });
                if (!datesOk) {
                    e.preventDefault();
                    window.alert('One of the dates cannot be read. Type it like Dec 5, 1955, or pick it from the calendar.');
                    return;
                }
            }

            // 2) confirm before erasing a record by making it vacant
            if (mode === 'edit' && statusSelect.value === 'vacant' && originalStatus !== 'vacant') {
                var ok = window.confirm(
                    'Changing this record to Vacant will erase the name, dates, photo and lease details. Continue?'
                );
                if (!ok) { e.preventDefault(); return; }
            }

            // 3) death cannot be before birth
            if (statusSelect.value !== 'vacant' && birthEl.value && deathEl.value && birthEl.value > deathEl.value) {
                e.preventDefault();
                window.alert('The death date cannot be before the birth date.');
            }
        });

        var ui = readJSON('uiState', {});
        var posted = readJSON('formData', {});

        if (ui.open === 'add') {
            var errBoxAdd = form.querySelector('.modal-error');
            var errCloneAdd = errBoxAdd ? errBoxAdd.cloneNode(true) : null;
            openAdd();
            setFormValues(posted);
            if (hasInspectionRestore()) setInspectionFields(inspectionRestore);
            updateAll();
            if (errCloneAdd) form.insertBefore(errCloneAdd, form.firstChild.nextSibling);
        } else if (ui.open === 'edit' && ui.edit_id !== null && records[String(ui.edit_id)]) {
            var errBox = form.querySelector('.modal-error');
            var errClone = errBox ? errBox.cloneNode(true) : null;
            openEditForm(ui.edit_id);
            setFormValues(posted);
            if (hasInspectionRestore()) setInspectionFields(inspectionRestore);
            updateAll();
            if (errClone) form.insertBefore(errClone, form.firstChild.nextSibling);
        }
    }

    // Used by the detail modal's "Edit record" button.
    function openEdit(id) {
        if (typeof window.__openEditRecord === 'function') window.__openEditRecord(id);
    }

})();