import React, { useState } from "react";
import { apiClient } from "../../../../api/index.js";
import { useLiveData } from "../../../../hooks/useLiveData.js";
import { Button, DataTable, Message, Panel, Tag } from "../../../../shared/ui.jsx";
import { appConfirm } from "../../../../components/AppDialog.jsx";

const load = async () => ((await apiClient.get("/v1/platform/subscription-requests")).data || []).map((row) => ({ ...row, id: row.requestId }));
const FILTERS = ["Pending", "Approved", "Active", "Rejected", "All"];
const money = (amount) => `₹${Number(amount || 0).toLocaleString("en-IN")}`;

const ACTIONS = {
  Pending: [["Approve", "Approved"], ["Reject", "Rejected"]],
  Approved: [["Payment received, activate", "Active"], ["Reject", "Rejected"]],
};
const CONFIRM = {
  Active: (row) => `Confirm that ${money(row.amount)} was received from ${row.company}. Their ${row.plan} plan starts today.`,
  Rejected: (row) => `Reject the request from ${row.company}?`,
};

/** Subscription requests sent by company admins from Organization, Subscription plans. */
export default function SubscriptionRequests() {
  const { data, loading, error, reload } = useLiveData(load, ["platform", "billing", "tenants"]);
  const [filter, setFilter] = useState("Pending");
  const [message, setMessage] = useState({});
  const [busyId, setBusyId] = useState("");
  const rows = data.filter((row) => filter === "All" || row.status === filter);

  const setStatus = async (row, status) => {
    if (CONFIRM[status] && !(await appConfirm(CONFIRM[status](row), { title: `${status} Request`, confirmLabel: status === "Rejected" ? "Reject" : "Confirm", destructive: status === "Rejected" }))) return;
    setBusyId(row.requestId);
    setMessage({});
    try {
      await apiClient.patch(`/v1/platform/subscriptions/${encodeURIComponent(row.requestId)}`, { status, paymentConfirmed: status === "Active" });
      setMessage({ success: `${row.company}: ${status.toLowerCase()}. Their admins were notified.` });
      await reload();
    } catch (err) {
      setMessage({ error: err.message });
    } finally {
      setBusyId("");
    }
  };

  const columns = [
    { key: "company", label: "Company", render: (r) => <>{r.company}<span className="sh-sub">{r.contactPerson} · {r.email} · {r.phone}</span></> },
    { key: "plan", label: "Plan", render: (r) => <>{r.plan}<span className="sh-sub">{r.billing}, {r.employees} employees</span></> },
    { key: "amount", label: "Amount", render: (r) => money(r.amount) },
    { key: "submittedAt", label: "Requested", render: (r) => String(r.submittedAt || "").slice(0, 10) },
    { key: "status", label: "Status", render: (r) => <Tag>{r.status}</Tag> },
    {
      key: "actions", label: "", render: (r) => (
        <div className="sh-row">
          {(ACTIONS[r.status] || []).map(([label, status]) => (
            <Button key={status} disabled={busyId === r.requestId} onClick={() => setStatus(r, status)}>{label}</Button>
          ))}
        </div>
      ),
    },
  ];

  return (
    <Panel
      title="Subscription requests"
      actions={FILTERS.map((name) => <Button key={name} active={name === filter} onClick={() => setFilter(name)}>{name}</Button>)}
    >
      <Message error={message.error || error} success={message.success} />
      <DataTable columns={columns} rows={rows} loading={loading} empty="No requests here." />
    </Panel>
  );
}
