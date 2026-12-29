import React from 'react';
import './shared.css';

export function Panel({ title, note, actions, children, level = 2 }) {
  const Heading = `h${level}`;
  return (
    <section className="sh-panel">
      {(title || actions) && (
        <div className="sh-head">
          <div>
            {title && <Heading>{title}</Heading>}
            {note && <p>{note}</p>}
          </div>
          {actions && <div className="sh-row">{actions}</div>}
        </div>
      )}
      {children}
    </section>
  );
}

export function Field({ label, wide, children }) {
  return <label className={`sh-field${wide ? ' sh-wide' : ''}`}>{label}{children}</label>;
}

export function Button({ tone = '', active, className = '', ...props }) {
  const classes = ['sh-btn', tone && `sh-btn-${tone}`, active && 'sh-btn-active', className].filter(Boolean);
  return <button type="button" className={classes.join(' ')} {...props} />;
}

const TONES = {
  good: ['approved', 'done', 'resolved', 'closed', 'completed', 'paid', 'locked', 'present', 'achieved', 'activated', 'active', 'accepted', 'assigned'],
  bad: ['rejected', 'cancelled', 'urgent', 'absent', 'overdue', 'declined', 'lost'],
  warn: ['pending', 'in progress', 'high', 'self-submitted', 'submitted', 'pending approval', 'in repair'],
};

export function Tag({ children }) {
  const value = String(children || '').toLowerCase();
  const tone = Object.keys(TONES).find((name) => TONES[name].includes(value));
  return <span className={`sh-tag${tone ? ` sh-tag-${tone}` : ''}`}>{children || 'Not set'}</span>;
}

export function Message({ error, success }) {
  if (error) return <p role="alert" className="sh-note sh-note-bad">{error}</p>;
  if (success) return <p role="status" className="sh-note sh-note-good">{success}</p>;
  return null;
}

/** columns: [{ key, label, render?, numeric? }] */
export function DataTable({ columns, rows, loading, error, empty }) {
  if (error) return <Message error={error} />;
  if (loading && !rows.length) return <div className="sh-empty">Loading…</div>;
  if (!rows.length) return <div className="sh-empty">{empty}</div>;
  return (
    <div className="sh-scroll">
      <table className="sh-table">
        <thead>
          <tr>{columns.map((c) => <th key={c.key} className={c.numeric ? 'sh-num' : undefined}>{c.label}</th>)}</tr>
        </thead>
        <tbody>
          {rows.map((row) => (
            <tr key={row.id}>
              {columns.map((c) => (
                <td key={c.key} className={c.numeric ? 'sh-num' : undefined}>{c.render ? c.render(row) : (row[c.key] ?? '—')}</td>
              ))}
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}
