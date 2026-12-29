import React, { useState, useEffect } from 'react';
import { Icon } from '../components/Icon.jsx';
import { LopOverview } from '../components/lop/LopOverview.jsx';
import { MarkLopForm } from '../components/lop/MarkLopForm.jsx';
import { LopRecordsTable } from '../components/lop/LopRecordsTable.jsx';
import { PendingApprovalsList } from '../components/lop/PendingApprovalsList.jsx';
import { LopHistoryTable } from '../components/lop/LopHistoryTable.jsx';
import { LopReports } from '../components/lop/LopReports.jsx';
import {
  getPendingLopCount,
  getLastLopSyncError,
  subscribeLop,
  syncLopFromApi,
  syncSalaryStructuresForLop,
} from '../services/lopService.js';
import { syncEmployeesFromApi } from '../services/employeeStore.js';

export const LopView = ({ currentUser, onTriggerToast, setCurrentRoute }) => {
  // Read initial tab from URL query params or default to 'overview'
  const [activeTab, setActiveTab] = useState(() => {
    try {
      const params = new URLSearchParams(window.location.search);
      const tab = params.get("tab");
      if (["overview", "mark", "records", "pending", "history", "reports"].includes(tab)) {
        return tab;
      }
    } catch (e) {}
    return "overview";
  });

  const [selectedMonth, setSelectedMonth] = useState("All");
  const [pendingCount, setPendingCount] = useState(() => getPendingLopCount());
  const [syncWarning, setSyncWarning] = useState(() => getLastLopSyncError());

  // Listen to LOP updates in real time and hydrate from PostgreSQL
  useEffect(() => {
    const unsub = subscribeLop(() => {
      setPendingCount(getPendingLopCount());
      setSyncWarning(getLastLopSyncError());
    });
    Promise.all([
      syncEmployeesFromApi().catch(() => {}),
      syncSalaryStructuresForLop().catch(() => {}),
    ]).then(() => syncLopFromApi().catch(() => {}));
    return () => unsub();
  }, []);

  // Sync tab with URL
  const handleTabChange = (tab) => {
    setActiveTab(tab);
    try {
      const url = new URL(window.location.href);
      url.searchParams.set("tab", tab);
      window.history.pushState({}, "", url.toString());
    } catch (e) {}
  };

  const tabs = [
    { id: "overview", label: "LOP Overview", icon: "layout-dashboard" },
    { id: "mark", label: "Mark LOP", icon: "user-plus" },
    { id: "records", label: "LOP Records", icon: "file-text" },
    { id: "pending", label: "Pending Approvals", icon: "clock", badge: pendingCount > 0 ? pendingCount : null },
    { id: "history", label: "LOP History", icon: "clock" },
    { id: "reports", label: "LOP Reports", icon: "bar-chart-2" }
  ];

  return (
    <div className="hr-lop-v3">
      <style>{`
        .hr-lop-v3 {
          --lop-surface: var(--card-bg, #ffffff);
          --lop-surface-alt: var(--surface2, #f1f5f9);
          --lop-input: var(--input-bg, #ffffff);
          --lop-border: color-mix(in srgb, var(--line, #e2e8f0) 65%, transparent);
          --lop-text: var(--ink, #0f172a);
          --lop-muted: var(--muted, #64748b);
          --lop-accent: var(--accent, #0f766e);
          --lop-warning: var(--warn, #d97706);
          --lop-danger: var(--bad, #dc2626);
          --lop-good: var(--good, #059669);

          display: flex;
          flex-direction: column;
          gap: 14px;
          width: 100%;
          min-width: 0;
          font-family: var(--font-primary, 'Inter', sans-serif);
          color: var(--lop-text);
          font-size: 13px;
          line-height: 1.5;
        }

        :is(:root[data-theme="dark"], html.dark, [data-theme="dark"]) .hr-lop-v3 {
          color-scheme: dark;
          --lop-surface: var(--card-bg, #1e293b);
          --lop-surface-alt: var(--surface2, #162032);
          --lop-input: var(--input-bg, #0f172a);
          --lop-border: rgba(51, 65, 85, 0.45);
          --lop-text: var(--ink, #f8fafc);
          --lop-muted: var(--muted, #cbd5e1);
          --lop-accent: var(--accent, #14b8a6);
          --lop-warning: var(--warn, #fbbf24);
          --lop-danger: var(--bad, #f87171);
          --lop-good: var(--good, #34d399);
        }

        .hr-lop-v3 *,
        .hr-lop-v3 *::before,
        .hr-lop-v3 *::after {
          box-sizing: border-box;
        }

        .hr-lop-v3 .lop-header {
          display: flex;
          align-items: center;
          justify-content: space-between;
          flex-wrap: wrap;
          gap: 10px;
          min-height: 54px;
          padding: 12px 16px;
          border: var(--card-border);
          border-radius: 14px;
          background: var(--lop-surface);
          box-shadow: var(--card-shadow);
        }

        .hr-lop-v3 .lop-header-left {
          display: flex;
          align-items: center;
          gap: 10px;
          min-width: 0;
        }

        .hr-lop-v3 .lop-policy {
          display: inline-flex;
          align-items: center;
          gap: 8px;
          font-size: 13px;
          font-weight: 600;
          color: var(--lop-text);
        }

        .hr-lop-v3 .lop-policy-dot {
          width: 8px;
          height: 8px;
          border-radius: 50%;
          background: var(--lop-accent);
          flex-shrink: 0;
        }

        .hr-lop-v3 .lop-hr-mode {
          display: flex;
          align-items: center;
          gap: 7px;
          padding: 6px 12px;
          border: 0;
          border-radius: 10px;
          background: var(--lop-surface-alt);
          white-space: nowrap;
          font-size: 12px;
          color: var(--lop-text);
        }

        .hr-lop-v3 .lop-navigation {
          display: flex;
          align-items: center;
          flex-wrap: nowrap;
          gap: 4px;
          width: 100%;
          min-width: 0;
          padding: 5px;
          overflow-x: auto;
          border: var(--card-border);
          border-radius: 14px;
          background: var(--lop-surface);
          box-shadow: var(--card-shadow);
          scrollbar-width: thin;
        }

        .hr-lop-v3 .lop-tab {
          display: inline-flex;
          align-items: center;
          justify-content: center;
          flex: 1 0 auto;
          gap: 7px;
          min-height: 36px;
          padding: 7px 14px;
          border: 0;
          border-radius: 10px;
          background: transparent;
          color: var(--lop-muted);
          font-size: 12px;
          font-weight: 600;
          white-space: nowrap;
          cursor: pointer;
          transition: background-color 0.15s ease, color 0.15s ease;
        }

        .hr-lop-v3 .lop-tab:hover {
          background: var(--lop-surface-alt);
          color: var(--lop-text);
        }

        .hr-lop-v3 .lop-tab[aria-pressed="true"] {
          background: color-mix(in srgb, var(--lop-accent) 13%, transparent);
          color: var(--lop-accent);
        }

        .hr-lop-v3 .lop-pending-count {
          display: inline-flex;
          align-items: center;
          justify-content: center;
          min-width: 20px;
          height: 20px;
          padding: 0 6px;
          border-radius: 9999px;
          border: 0;
          background: color-mix(in srgb, var(--lop-warning) 16%, transparent);
          color: var(--lop-warning);
          font-size: 11px;
          font-weight: 700;
        }

        .hr-lop-v3 .lop-content {
          width: 100%;
          min-width: 0;
        }

        .hr-lop-v3 .glass-card {
          min-width: 0;
          border: var(--card-border);
          border-radius: 14px;
          background: var(--lop-surface) !important;
          background-image: none !important;
          box-shadow: var(--card-shadow) !important;
          color: var(--lop-text);
        }

        .hr-lop-v3 [class*="bg-gradient-"],
        .hr-lop-v3 [class*="bg-linear-"] {
          background-image: none !important;
          background-color: var(--lop-surface) !important;
        }

        .hr-lop-v3 [class*="bg-purple-"],
        .hr-lop-v3 [class*="bg-violet-"],
        .hr-lop-v3 [class*="bg-indigo-"] {
          background-color: var(--lop-surface-alt) !important;
        }

        .hr-lop-v3 [class*="text-purple-"],
        .hr-lop-v3 [class*="text-violet-"],
        .hr-lop-v3 [class*="text-indigo-"] {
          color: var(--lop-accent) !important;
        }

        .hr-lop-v3 [class*="border-purple-"],
        .hr-lop-v3 [class*="border-violet-"],
        .hr-lop-v3 [class*="border-indigo-"] {
          border-color: var(--lop-border) !important;
        }

        .hr-lop-v3 h1 {
          font-family: var(--font-display, var(--font-primary));
          font-size: 18px !important;
          font-weight: 700;
          line-height: 1.3;
          color: var(--lop-text);
        }

        .hr-lop-v3 h2,
        .hr-lop-v3 h3,
        .hr-lop-v3 h4 {
          font-family: var(--font-display, var(--font-primary));
          font-size: 14px !important;
          font-weight: 600;
          line-height: 1.35;
          color: var(--lop-text);
        }

        .hr-lop-v3 button {
          font-family: inherit;
          white-space: nowrap;
          line-height: 1.4;
        }

        .hr-lop-v3 button:not(.lop-tab) {
          max-width: 100%;
          border-radius: 10px;
        }

        .hr-lop-v3 button:disabled {
          opacity: 0.45;
          cursor: not-allowed;
        }

        .hr-lop-v3 button:focus-visible,
        .hr-lop-v3 input:focus-visible,
        .hr-lop-v3 select:focus-visible,
        .hr-lop-v3 textarea:focus-visible {
          outline: 2px solid var(--lop-accent);
          outline-offset: 2px;
        }

        .hr-lop-v3 input:not([type="checkbox"]):not([type="radio"]):not([type="range"]),
        .hr-lop-v3 select {
          height: 38px;
          min-height: 38px;
          min-width: 0;
          font-family: inherit;
          font-size: 12px;
          border-radius: 10px;
          color: var(--lop-text);
          background-color: var(--lop-input);
          border: 1px solid var(--lop-border);
        }

        .hr-lop-v3 input::placeholder,
        .hr-lop-v3 textarea::placeholder {
          color: var(--lop-muted);
          opacity: 0.72;
        }

        .hr-lop-v3 textarea {
          min-height: 84px;
          font-family: inherit;
          font-size: 12px;
          border-radius: 10px;
          background: var(--lop-input);
          color: var(--lop-text);
          border: 1px solid var(--lop-border);
          resize: vertical;
        }

        .hr-lop-v3 select option,
        .hr-lop-v3 select optgroup {
          background-color: var(--lop-surface);
          color: var(--lop-text);
        }

        :is(:root[data-theme="dark"], html.dark, [data-theme="dark"]) .hr-lop-v3 input[type="date"]::-webkit-calendar-picker-indicator {
          filter: invert(0.85) opacity(0.78);
        }

        .hr-lop-v3 label {
          font-size: 12px;
          font-weight: 500;
          color: var(--lop-text);
        }

        .hr-lop-v3 table {
          width: 100%;
          border-collapse: separate;
          border-spacing: 0;
          font-size: 12px;
        }

        .hr-lop-v3 table thead {
          background: var(--lop-surface-alt);
        }

        .hr-lop-v3 table th {
          padding: 11px 14px !important;
          font-size: 11px !important;
          font-weight: 600;
          color: var(--lop-muted);
          white-space: nowrap;
          text-transform: uppercase;
          letter-spacing: 0.04em;
          vertical-align: middle;
          border-bottom: 1px solid var(--lop-border);
        }

        .hr-lop-v3 table td {
          padding: 12px 14px;
          vertical-align: middle;
          color: var(--lop-text);
          border-bottom: 1px solid color-mix(in srgb, var(--lop-border) 65%, transparent);
        }

        .hr-lop-v3 table tbody tr:last-child td {
          border-bottom: none;
        }

        .hr-lop-v3 table tbody tr:hover {
          background-color: color-mix(in srgb, var(--lop-accent) 6%, transparent);
        }

        .hr-lop-v3 .fixed.inset-0 > .glass-card,
        .hr-lop-v3 .fixed.inset-0 > div[class*="rounded"] {
          background: var(--lop-surface) !important;
          color: var(--lop-text) !important;
          border: var(--card-border);
          border-radius: 16px;
          box-shadow: 0 24px 48px -12px rgba(2, 6, 23, 0.45) !important;
        }

        .hr-lop-v3 .lop-overview-panel .lop-toolbar,
        .hr-lop-v3 .lop-records-panel .lop-toolbar,
        .hr-lop-v3 .lop-history-panel .lop-toolbar,
        .hr-lop-v3 .lop-reports-panel .lop-toolbar {
          display: flex;
          align-items: center;
          justify-content: space-between;
          flex-wrap: wrap;
          gap: 10px;
          padding: 14px 16px;
          background: var(--lop-surface);
          border: var(--card-border);
          box-shadow: var(--card-shadow);
          border-radius: 14px;
        }
      `}</style>

      <header className="lop-header">
        <div className="lop-header-left">
          <span className="lop-policy">
            <span className="lop-policy-dot" />
            Manual Policy Active
          </span>
        </div>

        <div className="lop-hr-mode">
          <Icon name="shield" className="w-4 h-4 text-accent" />
          <span className="text-muted">HR Mode:</span>
          <strong className="text-ink">
            {currentUser?.name || "HR Lead"}
          </strong>
        </div>
      </header>

      <nav
        className="lop-navigation"
        aria-label="LOP Management Navigation"
      >
        {tabs.map(tab => {
          const isActive = activeTab === tab.id;

          return (
            <button
              key={tab.id}
              type="button"
              aria-pressed={isActive}
              className="lop-tab"
              onClick={() => handleTabChange(tab.id)}
            >
              <Icon
                name={tab.icon}
                className="w-4 h-4"
              />

              <span>{tab.label}</span>

              {tab.badge ? (
                <span className="lop-pending-count">
                  {tab.badge}
                </span>
              ) : null}
            </button>
          );
        })}
      </nav>

      {/* Soft sync warning if API returned 401/403/404 without blanking cached data */}
      {syncWarning && (
        <div
          role="status"
          className="flex items-center justify-between gap-3 px-4 py-2.5 rounded-xl bg-warn/10 border border-warn/30 text-xs text-ink"
        >
          <span className="flex items-center gap-2">
            <Icon name="alert-triangle" className="w-4 h-4 text-warn shrink-0" />
            {syncWarning}
          </span>
          <button
            type="button"
            onClick={() => syncLopFromApi().catch(() => {})}
            className="text-accent font-semibold hover:underline cursor-pointer shrink-0"
          >
            Retry
          </button>
        </div>
      )}

      {/* Tab Content Panels */}
      <div className="lop-content">
        {activeTab === "overview" && (
          <LopOverview
            currentUser={currentUser}
            onNavigateTab={handleTabChange}
            onTriggerToast={onTriggerToast}
            selectedMonth={selectedMonth}
            onChangeMonth={setSelectedMonth}
          />
        )}

        {activeTab === "mark" && (
          <MarkLopForm
            currentUser={currentUser}
            onTriggerToast={onTriggerToast}
            onSuccess={() => handleTabChange("records")}
            onCancel={() => handleTabChange("overview")}
          />
        )}

        {activeTab === "records" && (
          <LopRecordsTable
            currentUser={currentUser}
            onTriggerToast={onTriggerToast}
          />
        )}

        {activeTab === "pending" && (
          <PendingApprovalsList
            currentUser={currentUser}
            onTriggerToast={onTriggerToast}
          />
        )}

        {activeTab === "history" && (
          <LopHistoryTable
            onTriggerToast={onTriggerToast}
          />
        )}

        {activeTab === "reports" && (
          <LopReports
            onTriggerToast={onTriggerToast}
          />
        )}
      </div>
    </div>
  );
};