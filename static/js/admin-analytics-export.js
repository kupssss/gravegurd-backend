/* ============================================================
   MANILA SOUTH CEMETERY — Analytics Excel Export
   Turns the analytics data into a downloadable .xlsx workbook.
   Uses SheetJS (xlsx.full.min.js loaded via CDN in the template).
============================================================ */

(function () {
    'use strict';

    if (typeof XLSX === 'undefined') {
        console.warn('SheetJS not loaded — Excel export disabled.');
        return;
    }

    const dataEl = document.getElementById('analyticsExportData');
    if (!dataEl) {
        console.warn('No analyticsExportData script found.');
        return;
    }

    let DATA = {};
    try {
        DATA = JSON.parse(dataEl.textContent);
    } catch (err) {
        console.error('Invalid analytics export data:', err);
        return;
    }

    /* --------------------------------------------------------
       Helpers
    -------------------------------------------------------- */
    function aoaToSheet(rows) {
        return XLSX.utils.aoa_to_sheet(rows);
    }

    function autoWidth(ws, min, max) {
        min = min || 12;
        max = max || 48;
        const range = XLSX.utils.decode_range(ws['!ref']);
        const widths = [];
        for (let c = range.s.c; c <= range.e.c; c++) {
            let w = min;
            for (let r = range.s.r; r <= range.e.r; r++) {
                const cell = ws[XLSX.utils.encode_cell({ r: r, c: c })];
                if (cell && cell.v != null) {
                    w = Math.max(w, Math.min(max, String(cell.v).length + 2));
                }
            }
            widths.push({ wch: w });
        }
        ws['!cols'] = widths;
    }

    function addSheet(wb, name, rows) {
        const ws = aoaToSheet(rows);
        autoWidth(ws);
        XLSX.utils.book_append_sheet(wb, ws, name);
    }

    function saveWorkbook(wb, filename) {
        XLSX.writeFile(wb, filename);
    }

    function stamp() {
        const d = new Date();
        const pad = function (n) { return String(n).padStart(2, '0'); };
        return (
            d.getFullYear() +
            pad(d.getMonth() + 1) +
            pad(d.getDate()) +
            '-' +
            pad(d.getHours()) +
            pad(d.getMinutes())
        );
    }

    /* --------------------------------------------------------
       Sheet builders
    -------------------------------------------------------- */
    function sheetOverview() {
        const rows = [
            ['Manila South Cemetery — Analytics Export'],
            ['Generated', DATA.generated_on || new Date().toLocaleString()],
            [],
            ['KEY METRIC', 'VALUE'],
        ];
        (DATA.kpis || []).forEach(function (k) {
            rows.push([k.label, k.value]);
        });
        return rows;
    }

    function sheetForecast() {
        const rows = [['Month', 'Projected / Actual Collections (PHP)']];
        (DATA.forecast || []).forEach(function (p) {
            rows.push([p.month, p.amount]);
        });
        return rows;
    }

    function sheetRenewalScenarios() {
        const rows = [[
            'Period',
            'Leases Ending',
            'Conservative (PHP)',
            'Expected (PHP)',
            'Everyone Pays (PHP)',
        ]];
        (DATA.renewal_scenarios || []).forEach(function (r) {
            rows.push([
                r.period,
                r.leases_ending,
                r.conservative,
                r.expected,
                r.optimistic,
            ]);
        });
        return rows;
    }

    function sheetRiskLeases() {
        const rows = [[
            'Rank', 'Plot', 'Name', 'Lease Term', 'Lease Ends',
            'Amount Due (PHP)', 'Risk Level', 'Risk Score', 'Top Reasons',
        ]];
        (DATA.risk_leases || []).forEach(function (r) {
            rows.push([
                r.rank,
                r.plot_key,
                r.name,
                r.term,
                r.due_date,
                r.amount_due,
                r.risk_level,
                r.risk_score,
                r.top_reasons,
            ]);
        });
        return rows;
    }

    function sheetRecords() {
        const rec = DATA.records || {};
        return [
            ['RECORDS OFFICE', 'VALUE'],
            ['Administrator Accounts', rec.admins],
            ['Active Sessions (15 min)', rec.active_sessions],
            ['Log Entries (all-time)', rec.log_entries],
            ['Verified Records', rec.verified],
            ['Pending Records', rec.pending],
            ['Total Records', rec.total],
        ];
    }

    function sheetClusters() {
        const rows = [['Cluster', 'Graves']];
        (DATA.clusters || []).forEach(function (c) {
            rows.push([c.cluster, c.graves]);
        });
        return rows;
    }

    function sheetMonthlyPayments() {
        const rows = [['Month', 'Collections (PHP)']];
        (DATA.monthly_payments || []).forEach(function (m) {
            rows.push([m.month, m.amount]);
        });
        return rows;
    }

    /* --------------------------------------------------------
       Workbook builders
    -------------------------------------------------------- */
    function buildFullWorkbook() {
        const wb = XLSX.utils.book_new();
        addSheet(wb, 'Overview', sheetOverview());
        addSheet(wb, 'Forecast', sheetForecast());
        addSheet(wb, 'Renewal Scenarios', sheetRenewalScenarios());
        addSheet(wb, 'Risk Leases', sheetRiskLeases());
        addSheet(wb, 'Records', sheetRecords());
        addSheet(wb, 'Clusters', sheetClusters());
        addSheet(wb, 'Monthly Payments', sheetMonthlyPayments());
        return wb;
    }

    function buildPredictiveWorkbook() {
        const wb = XLSX.utils.book_new();
        addSheet(wb, 'Overview', sheetOverview());
        addSheet(wb, 'Forecast', sheetForecast());
        addSheet(wb, 'Renewal Scenarios', sheetRenewalScenarios());
        addSheet(wb, 'Risk Leases', sheetRiskLeases());
        return wb;
    }

    function buildRecordsWorkbook() {
        const wb = XLSX.utils.book_new();
        addSheet(wb, 'Records', sheetRecords());
        addSheet(wb, 'Clusters', sheetClusters());
        addSheet(wb, 'Monthly Payments', sheetMonthlyPayments());
        return wb;
    }

    /* --------------------------------------------------------
       Button wiring
    -------------------------------------------------------- */
    function wireButton(id, builder, prefix) {
        const btn = document.getElementById(id);
        if (!btn) return;
        btn.addEventListener('click', function () {
            const original = btn.innerHTML;
            btn.disabled = true;
            btn.classList.add('is-loading');
            try {
                const wb = builder();
                saveWorkbook(wb, prefix + '-' + stamp() + '.xlsx');
            } catch (err) {
                console.error('Export failed:', err);
                alert('Export failed. Please try again.');
            } finally {
                btn.disabled = false;
                btn.classList.remove('is-loading');
                btn.innerHTML = original;
            }
        });
    }

    wireButton('downloadAllBtn', buildFullWorkbook, 'manila-south-analytics');
    wireButton('downloadPredictiveBtn', buildPredictiveWorkbook, 'manila-south-predictive');
    wireButton('downloadRecordsBtn', buildRecordsWorkbook, 'manila-south-records');
})();