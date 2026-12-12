/* ============================================================
   MANILA SOUTH CEMETERY — Admin Users
   Clock, sidebar, create-user modal, user detail modal,
   decision modal (approve/reject/cancel reason popup).
============================================================ */

(function () {
    'use strict';

    /* --- Clock --- */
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

    /* --- Sidebar --- */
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

    /* --- Modal helpers --- */
    function openModal(el) {
        if (!el) return;
        el.classList.add('is-open');
        el.setAttribute('aria-hidden', 'false');
        document.body.classList.add('modal-open');
    }
    function closeModal(el) {
        if (!el) return;
        el.classList.remove('is-open');
        el.setAttribute('aria-hidden', 'true');
        if (!document.querySelector('.modal-overlay.is-open')) {
            document.body.classList.remove('modal-open');
        }
    }

    /* --- Create modal --- */
    const createModal = document.getElementById('createModal');
    const openCreateBtn = document.getElementById('openCreateBtn');
    const closeCreateBtn = document.getElementById('closeCreateBtn');
    const cancelCreateBtn = document.getElementById('cancelCreateBtn');

    function syncPurposeSections() {
        if (!createModal) return;
        const checked = createModal.querySelector('input[name="purpose"]:checked');
        const purpose = checked ? checked.value : 'visitor';
        createModal.querySelectorAll('[data-requires]').forEach(sec => {
            const requires = sec.getAttribute('data-requires').split(/\s+/);
            sec.classList.toggle('show', requires.indexOf(purpose) !== -1);
        });
    }

    if (openCreateBtn) {
        openCreateBtn.addEventListener('click', () => {
            openModal(createModal);
            syncPurposeSections();
            const firstInput = createModal.querySelector('input[type="text"]');
            if (firstInput) setTimeout(() => firstInput.focus(), 120);
        });
    }
    if (closeCreateBtn) closeCreateBtn.addEventListener('click', () => closeModal(createModal));
    if (cancelCreateBtn) cancelCreateBtn.addEventListener('click', () => closeModal(createModal));
    if (createModal) {
        createModal.addEventListener('click', e => { if (e.target === createModal) closeModal(createModal); });
        createModal.querySelectorAll('input[name="purpose"]').forEach(r => {
            r.addEventListener('change', syncPurposeSections);
        });
    }

    /* --- Detail data --- */
    let USER_DATA = {};
    const dataScript = document.getElementById('users-detail-data');
    if (dataScript) {
        try { USER_DATA = JSON.parse(dataScript.textContent); }
        catch (e) { console.error('Bad user data:', e); }
    }

    function esc(v) {
        if (v === null || v === undefined) return '';
        return String(v).replace(/&/g, '&amp;').replace(/</g, '&lt;')
            .replace(/>/g, '&gt;').replace(/"/g, '&quot;');
    }
    function field(label, value, mono) {
        const v = value ? esc(value) : '—';
        return '<div class="detail-field">'
            + '<span class="detail-field-label">' + esc(label) + '</span>'
            + '<span class="detail-field-value' + (mono ? ' mono' : '') + '">' + v + '</span>'
            + '</div>';
    }
    function section(title, inner) {
        return '<div class="detail-section">'
            + '<div class="detail-section-title">' + esc(title) + '</div>'
            + inner + '</div>';
    }
    function docCard(label, url) {
        return '<div class="doc-card">'
            + '<span class="doc-card-label">' + esc(label) + '</span>'
            + (url
                ? '<a href="' + esc(url) + '" target="_blank" rel="noopener"><img class="doc-thumb" src="' + esc(url) + '" alt="' + esc(label) + '"></a>'
                : '<div class="doc-empty">Not uploaded</div>')
            + '</div>';
    }

    function buildDeceasedBlock(d) {
        if (!d) return '';
        const initial = (d.name || '?').charAt(0).toUpperCase();
        const photo = d.photo
            ? '<img class="deceased-photo" src="' + esc(d.photo) + '" alt="' + esc(d.name) + '">'
            : '<div class="deceased-photo-empty">' + esc(initial) + '</div>';

        let meta = '<div class="deceased-meta">'
            + '<div class="deceased-meta-item"><span class="deceased-meta-label">Birth</span><span class="deceased-meta-value">' + (esc(d.birth_date) || '—') + '</span></div>'
            + '<div class="deceased-meta-item"><span class="deceased-meta-label">Death</span><span class="deceased-meta-value">' + (esc(d.death_date) || '—') + '</span></div>'
            + '<div class="deceased-meta-item"><span class="deceased-meta-label">Cluster</span><span class="deceased-meta-value">' + (esc(d.cluster) || '—') + '</span></div>'
            + '<div class="deceased-meta-item"><span class="deceased-meta-label">Column</span><span class="deceased-meta-value">' + (esc(d.column_no) || '—') + '</span></div>'
            + '<div class="deceased-meta-item"><span class="deceased-meta-label">Row</span><span class="deceased-meta-value">' + (esc(d.row_no) || '—') + '</span></div>'
            + '</div>';

        let quote = d.quote ? '<div class="deceased-quote">"' + esc(d.quote) + '"</div>' : '';
        let lease = '';
        if (d.lease_status_label) {
            lease = '<span class="deceased-lease lease-' + esc(d.lease_status) + '">'
                + esc(d.lease_status_label) + '</span>';
        }

        return '<div class="deceased-block">'
            + '<div class="deceased-photo-wrap">' + photo + '</div>'
            + '<div class="deceased-info">'
            + '<div class="deceased-name">' + (esc(d.name) || 'Unknown') + '</div>'
            + '<span class="deceased-plot">' + esc(d.plot_key) + '</span>'
            + meta + quote + lease
            + '</div></div>';
    }

    function buildDetail(d) {
        let html = '';

        html += '<div class="detail-status-banner detail-status-' + esc(d.status) + '">'
            + '<strong>' + esc(d.status_label) + '</strong>'
            + (d.reviewed_at
                ? '<span>Reviewed ' + esc(d.reviewed_at) + (d.reviewed_by ? ' · ' + esc(d.reviewed_by) : '') + '</span>'
                : '<span>Awaiting review</span>')
            + '</div>';

        html += '<div class="detail-hero">'
            + '<div class="detail-avatar purpose-avatar-' + esc(d.purpose_key) + '">'
            + esc((d.first_name || 'G').charAt(0) + (d.last_name || 'U').charAt(0)).toUpperCase()
            + '</div>'
            + '<div class="detail-hero-body">'
            + '<div class="detail-name">' + esc(d.full_name) + '</div>'
            + '<div class="detail-meta">'
            + '<span class="detail-ref">' + esc(d.reference_no) + '</span>'
            + '<span class="purpose-chip purpose-chip-' + esc(d.purpose_key) + '">' + esc(d.purpose) + '</span>'
            + '</div></div></div>';

        // DECEASED (for reserve) — shown FIRST with photo
        if (d.deceased) {
            html += section('DECEASED · RESERVATION TARGET', buildDeceasedBlock(d.deceased));
        }

        // GRAVE (for manage) — shown FIRST with photo
        if (d.grave) {
            html += section('DECEASED · LINKED GRAVE', buildDeceasedBlock(d.grave));
        }

        // Personal
        html += section('PERSONAL DETAILS',
            '<div class="detail-grid">'
            + field('First name', d.first_name)
            + field('Middle name', d.middle_name)
            + field('Last name', d.last_name)
            + field('Suffix', d.suffix)
            + field('Birth date', d.birth_date)
            + field('Sex', d.sex)
            + field('Civil status', d.civil_status)
            + field('Nationality', d.nationality)
            + '</div>'
        );

        // Contact
        html += section('CONTACT & ADDRESS',
            '<div class="detail-grid">'
            + field('Email', d.email)
            + field('Mobile', d.mobile)
            + field('Street', d.street)
            + field('Barangay', d.barangay)
            + field('City', d.city)
            + field('Province', d.province)
            + field('Zip code', d.zip_code)
            + '</div>'
        );

        // ID (KYC)
        if (d.requires_kyc) {
            html += section('IDENTITY VERIFICATION',
                '<div class="detail-grid">'
                + field('ID type', d.id_type)
                + field('ID number', d.id_number, true)
                + field('Registered on', d.created_at)
                + '</div>'
                + '<div class="doc-grid" style="margin-top:14px;">'
                + docCard('ID (front)', d.id_front_image)
                + docCard('Selfie with ID', d.selfie_image)
                + '</div>'
            );
        }

        // Reserve specific
        if (d.purpose_key === 'reserve') {
            let body = '<div class="detail-grid">'
                + field('Reservation for', d.reserve_for)
                + field('Preferred cluster', d.preferred_cluster)
                + field('Number of plots', d.num_plots)
                + field('Payment method', d.payment_method)
                + field('Relationship', d.relationship)
                + '</div>';
            if (d.reservation_notes) {
                body += '<div class="detail-note"><span class="detail-note-label">RESERVATION NOTES</span><p>' + esc(d.reservation_notes) + '</p></div>';
            }
            html += section('RESERVATION DETAILS', body);
        }

        // Manage specific
        if (d.purpose_key === 'manage') {
            html += section('PROOF OF RELATIONSHIP',
                '<div class="detail-grid">'
                + field('Document type', d.proof_doc_type)
                + field('Name on document', d.proof_name_on_doc)
                + field('Relationship', d.relationship)
                + '</div>'
                + '<div class="doc-grid" style="margin-top:14px;">'
                + docCard('Proof of relationship', d.proof_document)
                + '</div>'
            );
        }

        // Review note
        if (d.review_note) {
            html += section('REVIEW NOTE',
                '<div class="detail-note"><p>' + esc(d.review_note) + '</p></div>'
            );
        }

        return html;
    }

    function buildActions(d) {
        const close = '<button type="button" class="decision-btn decision-btn-close" id="detailCloseInline">Close</button>';
        if (d.status === 'pending') {
            return close
                + '<button type="button" class="decision-btn decision-btn-reject" data-decide="reject" data-id="' + d.id + '">Reject</button>'
                + '<button type="button" class="decision-btn decision-btn-approve" data-decide="approve" data-id="' + d.id + '">Approve</button>';
        }
        if (d.status === 'approved') {
            return close
                + '<button type="button" class="decision-btn decision-btn-cancel" data-decide="cancel" data-id="' + d.id + '">Cancel account</button>';
        }
        return close;
    }

    /* --- Detail modal --- */
    const detailModal = document.getElementById('detailModal');
    const closeDetailBtn = document.getElementById('closeDetailBtn');
    const detailTitle = document.getElementById('detailTitle');
    const detailEyebrow = document.getElementById('detailEyebrow');
    const detailBody = document.getElementById('detailBody');
    const detailActions = document.getElementById('detailActions');

    function openDetail(userId) {
        const d = USER_DATA[userId];
        if (!d || !detailModal) return;
        detailTitle.textContent = d.full_name;
        detailEyebrow.textContent = d.reference_no + ' · ' + d.purpose;
        detailBody.innerHTML = buildDetail(d);
        detailActions.innerHTML = buildActions(d);

        const inlineClose = document.getElementById('detailCloseInline');
        if (inlineClose) inlineClose.addEventListener('click', () => closeModal(detailModal));

        // Wire decision buttons inside detail modal
        detailActions.querySelectorAll('[data-decide]').forEach(btn => {
            btn.addEventListener('click', () => {
                openDecision(btn.getAttribute('data-decide'), btn.getAttribute('data-id'), d.full_name);
            });
        });

        openModal(detailModal);
    }

    document.querySelectorAll('[data-user-id]').forEach(card => {
        card.addEventListener('click', e => {
            if (e.target.closest('.user-actions')) return;
            openDetail(card.getAttribute('data-user-id'));
        });
        card.addEventListener('keydown', e => {
            if (e.key === 'Enter' || e.key === ' ') {
                e.preventDefault();
                openDetail(card.getAttribute('data-user-id'));
            }
        });
    });

    if (closeDetailBtn) closeDetailBtn.addEventListener('click', () => closeModal(detailModal));
    if (detailModal) {
        detailModal.addEventListener('click', e => { if (e.target === detailModal) closeModal(detailModal); });
    }

    /* --- Decision modal (confirm reason popup) --- */
    const decisionModal = document.getElementById('decisionModal');
    const closeDecisionBtn = document.getElementById('closeDecisionBtn');
    const cancelDecisionBtn = document.getElementById('cancelDecisionBtn');
    const decisionForm = document.getElementById('decisionForm');
    const decisionTitle = document.getElementById('decisionTitle');
    const decisionEyebrow = document.getElementById('decisionEyebrow');
    const decisionMessage = document.getElementById('decisionMessage');
    const decisionAction = document.getElementById('decisionAction');
    const decisionRegId = document.getElementById('decisionRegId');
    const decisionNote = document.getElementById('decisionNote');
    const decisionNoteLabel = document.getElementById('decisionNoteLabel');
    const decisionSubmitBtn = document.getElementById('decisionSubmitBtn');

    function openDecision(action, id, name) {
        if (!decisionModal) return;
        decisionAction.value = action;
        decisionRegId.value = id;
        decisionNote.value = '';

        if (action === 'approve') {
            decisionEyebrow.textContent = 'CONFIRM APPROVAL';
            decisionTitle.textContent = 'Approve this registration?';
            decisionMessage.textContent = 'You are about to approve ' + name + '. They will be able to log in immediately.';
            decisionNoteLabel.textContent = 'Approval note (optional)';
            decisionNote.placeholder = 'Add an internal note…';
            decisionSubmitBtn.textContent = 'Approve';
            decisionSubmitBtn.className = 'decision-btn decision-btn-approve';
        } else if (action === 'reject') {
            decisionEyebrow.textContent = 'CONFIRM REJECTION';
            decisionTitle.textContent = 'Reject this registration?';
            decisionMessage.textContent = 'You are about to reject ' + name + '. Please give a clear reason — it will be shown to the applicant.';
            decisionNoteLabel.textContent = 'Reason for rejection *';
            decisionNote.placeholder = 'e.g. ID photo unreadable, relationship not proven…';
            decisionNote.required = true;
            decisionSubmitBtn.textContent = 'Reject';
            decisionSubmitBtn.className = 'decision-btn decision-btn-reject';
        } else if (action === 'cancel') {
            decisionEyebrow.textContent = 'CONFIRM CANCELLATION';
            decisionTitle.textContent = 'Cancel this account?';
            decisionMessage.textContent = 'You are about to cancel ' + name + '\'s account. They will not be able to log in. This is recorded in the audit log.';
            decisionNoteLabel.textContent = 'Reason for cancellation *';
            decisionNote.placeholder = 'e.g. Duplicate account, requested by owner…';
            decisionNote.required = true;
            decisionSubmitBtn.textContent = 'Cancel account';
            decisionSubmitBtn.className = 'decision-btn decision-btn-cancel';
        }

        if (action === 'approve') decisionNote.required = false;

        // Close detail modal, open decision modal
        closeModal(detailModal);
        openModal(decisionModal);
        setTimeout(() => decisionNote.focus(), 150);
    }

    if (closeDecisionBtn) closeDecisionBtn.addEventListener('click', () => closeModal(decisionModal));
    if (cancelDecisionBtn) cancelDecisionBtn.addEventListener('click', () => closeModal(decisionModal));
    if (decisionModal) {
        decisionModal.addEventListener('click', e => { if (e.target === decisionModal) closeModal(decisionModal); });
    }

    /* --- ESC --- */
    document.addEventListener('keydown', e => {
        if (e.key === 'Escape') {
            [createModal, detailModal, decisionModal].forEach(m => {
                if (m && m.classList.contains('is-open')) closeModal(m);
            });
        }
    });
})();