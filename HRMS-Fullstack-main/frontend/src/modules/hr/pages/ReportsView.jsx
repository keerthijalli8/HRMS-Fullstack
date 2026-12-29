import React, { useState, useMemo, useEffect } from 'react';
import { apiClient, hasBackendSession } from '../../../api/index.js';
import { Icon } from '../components/Icon.jsx';
import { KPITile } from '../components/KPITile.jsx';

import { ReportCategorySelector } from '../components/reports/ReportCategorySelector.jsx';
import { ReportFilterBar } from '../components/reports/ReportFilterBar.jsx';
import { ReportChartsSection } from '../components/reports/ReportChartsSection.jsx';
import { ReportDataTable } from '../components/reports/ReportDataTable.jsx';
import { CustomReportBuilder } from '../components/reports/CustomReportBuilder.jsx';
import {
  fetchReportData,
  getUserRoleLevel,
  REPORT_CATEGORIES
} from '../data/reportsData.js';

const thisMonth = () => {
  const now = new Date();
  const key = (day) => new Date(now.getFullYear(), day === 0 ? now.getMonth() + 1 : now.getMonth(), day).toLocaleDateString('en-CA');
  return { startDate: key(1), endDate: key(0) };
};

export const ReportsView = ({ currentUser, onTriggerToast }) => {
  const userRole = getUserRoleLevel(currentUser);

  // Active Category state
  const [activeCategory, setActiveCategory] = useState("employee");

  // Filter Engine state
  const [filters, setFilters] = useState({
    category: "employee",
    datePreset: "this_month",
    startDate: new Date(new Date().getFullYear(), new Date().getMonth(), 1).toLocaleDateString("en-CA"),
    endDate: new Date().toLocaleDateString("en-CA"),
    dept: "All",
    status: "All",
    search: ""
  });

  const [isGenerating, setIsGenerating] = useState(false);

  // Handle Category selection from selector cards
  const handleSelectCategory = (categoryId) => {
    setActiveCategory(categoryId);
    setFilters(prev => ({ ...prev, category: categoryId }));
  };

  // Handle individual filter changes
  const handleChangeFilter = (key, value) => {
    if (key === "category") {
      setActiveCategory(value);
      setFilters(prev => ({ ...prev, category: value }));
    } else {
      setFilters(prev => ({ ...prev, [key]: value }));
    }
  };

  // Handle "Generate Report" click
  const handleGenerateReport = () => {
    setIsGenerating(true);
    setTimeout(() => {
      setIsGenerating(false);
      if (onTriggerToast) {
        const catObj = REPORT_CATEGORIES.find(c => c.id === activeCategory);
        onTriggerToast(`Generated live ${catObj ? catObj.label : 'report'} successfully.`);
      }
    }, 450);
  };

  // Reset Filters to default
  const handleResetFilters = () => {
    setFilters({
      category: activeCategory,
      datePreset: "this_month",
      ...thisMonth(),
      dept: "All",
      status: "All",
      search: ""
    });
    if (onTriggerToast) onTriggerToast("Filters reset to default.");
  };

  // Fetch report data based on current state & user role
  // Live database reports when signed in to the backend; sample data only in offline demo mode.
  const backend = hasBackendSession();
  const [liveData, setLiveData] = useState(null);
  const [liveError, setLiveError] = useState("");
  useEffect(() => {
    // The custom report builder loads its own rows.
    if (!backend || activeCategory === 'custom') return undefined;
    let active = true;
    const params = new URLSearchParams();
    ["startDate", "endDate", "dept", "status", "search"].forEach((k) => {
      if (filters[k] && filters[k] !== "All") params.set(k, filters[k]);
    });
    setLiveError("");
    apiClient
      .get(`/v1/reports/${encodeURIComponent(activeCategory)}?${params.toString()}`)
      .then((res) => { if (active) setLiveData({ ...(res?.data || { kpis: [], charts: {}, table: [] }), category: activeCategory }); })
      .catch((err) => {
        if (!active) return;
        setLiveData({ kpis: [], charts: {}, table: [], category: activeCategory });
        setLiveError(err?.message || "This report could not be loaded.");
      });
    return () => { active = false; };
  }, [backend, activeCategory, filters]);

  const reportData = useMemo(() => {
    if (backend) {
      // Every chart series defaults to an empty list so a category switch never renders stale shapes.
      const CHART_KEYS = ["department", "gender", "attrition", "monthly", "verificationMode", "typeDistribution",
        "deptBreakdown", "monthlyTrend", "deductions", "ratingDistribution", "deptScores", "quarterlyTrend",
        "pipeline", "exitReasons", "weeklyTrend", "priority"];
      const fresh = liveData && liveData.category === activeCategory ? liveData : null;
      const charts = Object.fromEntries(CHART_KEYS.map((k) => [k, Array.isArray(fresh?.charts?.[k]) ? fresh.charts[k] : []]));
      return { kpis: fresh?.kpis || [], charts, table: Array.isArray(fresh?.table) ? fresh.table : [] };
    }
    return fetchReportData(activeCategory, currentUser, filters);
  }, [backend, liveData, activeCategory, currentUser, filters]);

  // Export Table Data to Excel (CSV)
  const handleExportExcel = () => {
    if (!reportData || !reportData.table || reportData.table.length === 0) {
      if (onTriggerToast) onTriggerToast("No data available to export.");
      return;
    }

    const rows = reportData.table;
    const keys = Object.keys(rows[0]);
    const headers = keys.map(k => `"${k.toUpperCase()}"`).join(",");
    const csvRows = rows.map(r => {
      return keys.map(k => {
        const val = r[k];
        return `"${val != null ? String(val).replace(/"/g, '""') : ''}"`;
      }).join(",");
    });

    const csvContent = "data:text/csv;charset=utf-8," + [headers, ...csvRows].join("\n");
    const encodedUri = encodeURI(csvContent);
    const link = document.createElement("a");
    link.setAttribute("href", encodedUri);
    link.setAttribute("download", `${activeCategory}_report_${new Date().toISOString().slice(0, 10)}.csv`);
    document.body.appendChild(link);
    link.click();
    document.body.removeChild(link);

    if (onTriggerToast) onTriggerToast(`Exported ${activeCategory.toUpperCase()} Report to Excel (CSV)`);
  };

  // Export PDF / Print Report
  const handleExportPDF = () => {
    if (onTriggerToast) onTriggerToast("Opening browser print dialog for PDF export...");
    window.print();
  };

  return (
    <div id="printable-reports-view" className="hr-admin-page flex flex-col gap-3 w-full min-w-0">
      {/* Print Stylesheet */}
      <style>{`
        @media print {
          body * {
            visibility: hidden;
          }
          #printable-reports-view, #printable-reports-view * {
            visibility: visible;
          }
          #printable-reports-view {
            position: absolute;
            left: 0;
            top: 0;
            width: 100%;
            background: #ffffff !important;
            color: #0f172a !important;
          }
          .no-print {
            display: none !important;
          }
          .glass-card {
            box-shadow: none !important;
            border: 1px solid #cbd5e1 !important;
            background: #f8fafc !important;
            color: #0f172a !important;
          }
        }
      `}</style>

      {liveError && (
        <div className="rounded-lg border border-bad/30 bg-bad/10 px-3 py-2 text-xs text-bad">{liveError}</div>
      )}

      {/* 1. SUMMARY KPI CARDS */}
      {reportData?.kpis?.length > 0 &&
        activeCategory !== "custom" && (
          <div className="grid grid-cols-2 md:grid-cols-4 gap-3 w-full min-w-0">
            {reportData.kpis.map((kpi, idx) => (
              <KPITile
                key={idx}
                metric={kpi.value}
                label={kpi.label}
                icon={kpi.icon}
                trend={kpi.trend}
                hideSuffix={true}
              />
            ))}
          </div>
      )}

      {/* 2. REPORT CATEGORIES */}
      <div className="no-print w-full min-w-0">
        <ReportCategorySelector
          activeCategory={activeCategory}
          onSelectCategory={handleSelectCategory}
        />
      </div>

      {/* 3. REPORT FILTERS */}
      <div className="no-print w-full min-w-0">
        <ReportFilterBar
          filters={filters}
          onChangeFilter={handleChangeFilter}
          onGenerateReport={handleGenerateReport}
          onResetFilters={handleResetFilters}
          isGenerating={isGenerating}
        />
      </div>

      {/* 4. REPORT CONTENT */}
      <div className="flex flex-col gap-3 w-full min-w-0">

        {activeCategory !== "custom" && (
          <ReportChartsSection
            category={activeCategory}
            data={reportData}
          />
        )}

        {/* Compact export actions without an extra card */}
        <div className="no-print flex flex-wrap items-center justify-end gap-2 w-full">

          <button
            type="button"
            onClick={handleExportPDF}
            title="Print or Save as PDF"
            className="h-9 px-3 rounded-lg bg-surface2 border border-line text-xs font-semibold text-ink hover:border-accent transition inline-flex items-center justify-center gap-2"
          >
            <Icon
              name="printer"
              className="w-4 h-4 text-accent"
            />
            <span>Print / PDF</span>
          </button>

          <button
            type="button"
            onClick={handleExportExcel}
            className="h-9 px-3 rounded-lg bg-accent text-on-accent text-xs font-semibold inline-flex items-center justify-center gap-2 hover:brightness-105 transition"
          >
            <Icon
              name="file-text"
              className="w-4 h-4"
            />
            <span>Export Excel</span>
          </button>

        </div>

        {activeCategory === "custom" ? (
          <CustomReportBuilder
            currentUser={currentUser}
            onTriggerToast={onTriggerToast}
          />
        ) : (
          <ReportDataTable
            category={activeCategory}
            tableData={reportData?.table || []}
            onTriggerToast={onTriggerToast}
          />
        )}

      </div>
    </div>
  );
};
