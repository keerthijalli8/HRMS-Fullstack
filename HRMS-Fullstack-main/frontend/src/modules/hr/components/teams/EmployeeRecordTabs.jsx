import React from 'react';
import { apiClient } from '../../../../api/index.js';
import { useLiveData } from '../../../../hooks/useLiveData.js';
import { formatDate } from '../../utils/format.js';

const CARD = 'glass-card !p-5 border border-line rounded-2xl flex flex-col gap-4 shadow-md animate-fadeIn';
const TITLE = 'font-display font-bold text-sm text-ink border-b border-line pb-3';

function Figure({ label, value, note }) {
  return (
    <div className="p-3 rounded-xl bg-surface2/30 border border-line">
      <span className="text-[11px] text-muted block">{label}</span>
      <span className="font-num font-extrabold text-lg text-ink block">{value}</span>
      {note && <span className="text-[10px] text-muted">{note}</span>}
    </div>
  );
}

function Section({ title, error, loading, children }) {
  return (
    <div className={CARD}>
      <h3 className={TITLE}>{title}</h3>
      {error && <p className="text-xs text-bad" role="alert">{error}</p>}
      {!error && (loading ? <p className="text-xs text-muted">Loading...</p> : children)}
    </div>
  );
}

const minutes = (time) => {
  const [hour, minute] = String(time).split(':').map(Number);
  return hour * 60 + minute;
};

export function AttendanceTab({ employeeId }) {
  const month = new Date().toLocaleDateString('en-CA', { timeZone: 'Asia/Kolkata' }).slice(0, 7);
  const { data: days, loading, error } = useLiveData(
    async () => (await apiClient.get(`/v1/attendance?employeeId=${encodeURIComponent(employeeId)}&fromDate=${month}-01`)).data || [],
    ['attendance'],
  );
  const closed = days.filter((day) => day.checkIn && day.checkOut);
  const worked = closed.reduce((sum, day) => sum + Math.max(0, minutes(day.checkOut) - minutes(day.checkIn) - (day.breakMinutes || 0)), 0);
  const average = closed.length ? Math.round(worked / closed.length) : 0;
  return (
    <Section title={`Attendance in ${new Date().toLocaleDateString('en-GB', { month: 'long', year: 'numeric' })}`} loading={loading} error={error}>
      <div className="grid grid-cols-2 sm:grid-cols-4 gap-3 text-center">
        <Figure label="Present days" value={days.filter((day) => day.checkIn).length} />
        <Figure label="Work from home days" value={days.filter((day) => /home|wfh|remote/i.test(day.workMode || '')).length} />
        <Figure label="Late check-ins" value={days.filter((day) => /late/i.test(day.status || '')).length} />
        <Figure label="Average working hours" value={closed.length ? `${Math.floor(average / 60)}h ${average % 60}m` : '—'} />
      </div>
    </Section>
  );
}

export function LeaveTab({ employeeId }) {
  const { data: balances, loading, error } = useLiveData(
    async () => (await apiClient.get(`/v1/leaves/balances?employeeId=${encodeURIComponent(employeeId)}`)).data,
    ['leaves', 'state'],
    null,
  );
  const cards = [['casual', 'Casual leave'], ['sick', 'Sick leave'], ['earned', 'Earned leave'], ['compoff', 'Comp off']]
    .filter(([bucket]) => balances?.[bucket]?.total);
  return (
    <Section title="Leave balance this year" loading={loading} error={error}>
      <div className="grid grid-cols-2 sm:grid-cols-4 gap-3">
        {cards.map(([bucket, label]) => (
          <Figure key={bucket} label={label} value={`${balances[bucket].available} days`} note={`left of ${balances[bucket].total}`} />
        ))}
      </div>
    </Section>
  );
}

export function DocumentsTab({ employeeId }) {
  const { data: documents, loading, error } = useLiveData(
    async () => (await apiClient.get(`/v1/documents?employeeId=${encodeURIComponent(employeeId)}`)).data || [],
    ['documents'],
  );
  return (
    <Section title="Employee documents" loading={loading} error={error}>
      {documents.length === 0 ? (
        <p className="text-xs text-muted">No documents uploaded for this person yet.</p>
      ) : (
        <ul className="grid grid-cols-1 sm:grid-cols-3 gap-3">
          {documents.map((doc) => (
            <li key={doc.id} className="p-3.5 rounded-xl bg-surface2/30 border border-line">
              <span className="text-xs font-bold text-ink block truncate" title={doc.name}>{doc.name}</span>
              <span className="text-[10px] text-muted">{doc.category} · {doc.status} · {formatDate(doc.createdAt)}</span>
            </li>
          ))}
        </ul>
      )}
    </Section>
  );
}
