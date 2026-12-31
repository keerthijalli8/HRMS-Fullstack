import React, { useMemo, useState } from 'react';
import { apiClient } from '../api/index.js';
import { useLiveData } from '../hooks/useLiveData.js';
import { currentReviewCycle, recentReviewCycles } from '../utils/reviewCycle.js';
import { Button, DataTable, Field, Message, Panel, Tag } from './ui.jsx';
import { appConfirm } from '../components/AppDialog.jsx';

const TABS = [['reviews', 'Reviews'], ['goals', 'Goals'], ['kpis', 'KPIs'], ['feedback', 'Feedback'], ['history', 'History'], ['mine', 'My review']];
const FEEDBACK_TYPES = ['Appreciation', 'Constructive', 'Coaching'];
const READINESS = ['Not yet', 'In 6 months', 'Ready'];
const COMPETENCIES = [
  ['delivery', 'Delivery', 25],
  ['quality', 'Quality of work', 20],
  ['ownership', 'Ownership', 20],
  ['collaboration', 'Teamwork', 15],
  ['communication', 'Communication', 10],
  ['learning', 'Learning', 10],
];
const DEFAULT_RATINGS = Object.fromEntries(COMPETENCIES.map(([id]) => [id, 3]));

const loadPerformance = async () => {
  const [reviews, kpis, employees] = await Promise.all([
    apiClient.get('/v1/performance'),
    apiClient.get('/v1/performance/kpis'),
    apiClient.get('/v1/employees?taskAssignees=true'),
  ]);
  return { reviews: reviews.data || [], kpis: kpis.data || [], employees: employees.data || [] };
};
const EMPTY_DATA = { reviews: [], kpis: [], employees: [] };

const starsFrom = (ratings) =>
  COMPETENCIES.reduce((sum, [id, , weight]) => sum + Number(ratings[id] || 0) * weight, 0) / 100;
const ratingLabel = (stars) => {
  if (stars >= 4.5) return 'Outstanding';
  if (stars >= 4) return 'Exceeds Expectations';
  if (stars >= 3) return 'Meets Expectations';
  return 'Needs Improvement';
};
const showStars = (review) => (review?.overallScore ? `${Number(review.starRating).toFixed(1)} / 5` : 'Not rated');
const showDate = (value) => String(value || '').slice(0, 10) || '—';
const average = (numbers) => (numbers.length ? numbers.reduce((a, b) => a + b, 0) / numbers.length : 0);

function useSave(onSaved) {
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState('');
  const save = async (request, message) => {
    setSaving(true);
    setError('');
    try {
      await request();
      onSaved(message);
      return true;
    } catch (err) {
      setError(err.message || 'This could not be saved.');
      return false;
    } finally {
      setSaving(false);
    }
  };
  return { save, saving, error };
}

function EmployeeSelect({ employees, value, onChange, label = 'Employee' }) {
  return (
    <Field label={label}>
      <select required value={value} onChange={(e) => onChange(e.target.value)}>
        <option value="">Choose an employee</option>
        {employees.map((e) => <option key={e.id} value={e.id}>{e.name} ({e.employee_code || e.id})</option>)}
      </select>
    </Field>
  );
}

function SelfReview({ value }) {
  if (!value || value.draft || !Object.keys(value).length) {
    return <p className="sh-note">The self review has not been submitted yet.</p>;
  }
  const lines = [['Achievements', value.achievements], ['Challenges', value.challenges], ['Development goals', value.developmentGoals]];
  return (
    <ul className="sh-thread">
      {lines.filter(([, text]) => text).map(([label, text]) => <li key={label}><strong>{label}</strong><br />{text}</li>)}
    </ul>
  );
}

function Evaluation({ person, review, cycle, onSaved, onClose }) {
  const previous = (review?.feedback || []).find((f) => f.type === 'Evaluation');
  const [ratings, setRatings] = useState(previous?.ratings || DEFAULT_RATINGS);
  const [strengths, setStrengths] = useState(previous?.strengths || '');
  const [growth, setGrowth] = useState(previous?.growth || '');
  const [readiness, setReadiness] = useState(previous?.promotionReadiness || READINESS[0]);
  const { save, saving, error } = useSave(onSaved);
  const stars = starsFrom(ratings);

  const submit = (status) => {
    const content = [strengths && `Strengths: ${strengths.trim()}`, growth && `To improve: ${growth.trim()}`].filter(Boolean).join('\n');
    return save(
      () => apiClient.post('/v1/performance', {
        employeeId: person.id,
        cycle,
        overallScore: Math.round(stars * 20 * 10) / 10,
        rating: ratingLabel(stars),
        status,
        ...(content && {
          addFeedback: { type: 'Evaluation', content, ratings, strengths, growth, promotionReadiness: readiness },
        }),
      }),
      status === 'Completed' ? `${person.name}'s ${cycle} review was completed.` : `${person.name}'s review was saved. It is still in progress.`
    );
  };

  return (
    <Panel title={`${person.name}, ${cycle}`} note={person.designation || person.department} level={3} actions={<Button onClick={onClose}>Close</Button>}>
      <h4>Self review</h4>
      <SelfReview value={review?.selfReview} />
      <form className="sh-grid" onSubmit={(e) => { e.preventDefault(); submit('Completed'); }}>
        {COMPETENCIES.map(([id, label, weight]) => (
          <Field key={id} label={`${label} (${weight}%)`}>
            <select value={ratings[id]} onChange={(e) => setRatings((prev) => ({ ...prev, [id]: Number(e.target.value) }))}>
              {[1, 2, 3, 4, 5].map((n) => <option key={n} value={n}>{n} / 5</option>)}
            </select>
          </Field>
        ))}
        <Field label="Promotion readiness">
          <select value={readiness} onChange={(e) => setReadiness(e.target.value)}>{READINESS.map((r) => <option key={r}>{r}</option>)}</select>
        </Field>
        <Field label="Strengths" wide><textarea required maxLength={1000} value={strengths} onChange={(e) => setStrengths(e.target.value)} /></Field>
        <Field label="What to improve" wide><textarea maxLength={1000} value={growth} onChange={(e) => setGrowth(e.target.value)} /></Field>
        <div className="sh-wide sh-stack">
          <p className="sh-note">Overall rating: {stars.toFixed(1)} / 5, {ratingLabel(stars)}</p>
          <Message error={error} />
          <div className="sh-row">
            <Button type="submit" tone="primary" disabled={saving}>Complete review</Button>
            <Button disabled={saving} onClick={() => submit('In Progress')}>Save and finish later</Button>
          </div>
        </div>
      </form>
    </Panel>
  );
}

function Reviews({ employees, reviews, cycle, onSaved }) {
  const [openId, setOpenId] = useState('');
  const byEmployee = new Map(reviews.filter((r) => r.cycle === cycle).map((r) => [r.employeeId, r]));
  const rows = employees.map((e) => ({ ...e, review: byEmployee.get(e.id) }));
  const person = employees.find((e) => e.id === openId);
  const scored = rows.filter((r) => r.review?.overallScore);
  const stats = [
    ['People', rows.length],
    ['Reviews completed', rows.filter((r) => r.review?.status === 'Completed').length],
    ['Self reviews received', rows.filter((r) => r.review?.selfReview?.submittedAt).length],
    ['Average rating', scored.length ? `${average(scored.map((r) => r.review.starRating)).toFixed(1)} / 5` : 'None yet'],
  ];

  return (
    <>
      <div className="sh-grid">{stats.map(([label, value]) => <div className="sh-stat" key={label}><strong>{value}</strong><span>{label}</span></div>)}</div>
      {person && (
        <Evaluation
          key={`${person.id}-${cycle}`}
          person={person}
          review={byEmployee.get(person.id)}
          cycle={cycle}
          onClose={() => setOpenId('')}
          onSaved={(message) => { setOpenId(''); onSaved(message); }}
        />
      )}
      <Panel title={`${cycle} reviews`}>
        <DataTable
          rows={rows}
          empty="Nobody reports to you yet."
          columns={[
            { key: 'name', label: 'Employee', render: (r) => <>{r.name}<span className="sh-sub">{r.designation}</span></> },
            { key: 'department', label: 'Department' },
            { key: 'self', label: 'Self review', render: (r) => (r.review?.selfReview?.submittedAt ? showDate(r.review.selfReview.submittedAt) : 'Not submitted') },
            { key: 'score', label: 'Rating', render: (r) => <>{showStars(r.review)}{r.review?.overallScore ? <span className="sh-sub">{r.review.rating}</span> : null}</> },
            { key: 'status', label: 'Status', render: (r) => <Tag>{r.review?.status || 'Not started'}</Tag> },
            { key: 'open', label: 'Action', render: (r) => <Button onClick={() => setOpenId(r.id)}>{r.review?.status === 'Completed' ? 'Edit review' : 'Review'}</Button> },
          ]}
        />
      </Panel>
    </>
  );
}

const EMPTY_GOAL = { employeeId: '', title: '', keyResults: '', weight: 25, dueDate: '' };

function Goals({ employees, reviews, cycle, onSaved }) {
  const [form, setForm] = useState(EMPTY_GOAL);
  const { save, saving, error } = useSave(onSaved);
  const set = (key) => (e) => setForm((prev) => ({ ...prev, [key]: e.target.value }));
  const managed = new Set(employees.map((e) => e.id));
  const current = reviews.filter((r) => r.cycle === cycle && managed.has(r.employeeId));
  const goalsOf = (employeeId) => current.find((r) => r.employeeId === employeeId)?.goals || [];
  const rows = current.flatMap((r) => r.goals.map((goal) => ({ ...goal, goalId: goal.id, id: `${r.id}-${goal.id}`, employeeId: r.employeeId, employeeName: r.employeeName })));

  const saveGoals = (employeeId, goals, message) =>
    save(() => apiClient.post('/v1/performance', { employeeId, cycle, goals }), message);

  const add = async (event) => {
    event.preventDefault();
    const goal = {
      id: `G-${Date.now()}`,
      title: form.title.trim(),
      type: 'Individual',
      weight: Number(form.weight),
      keyResults: form.keyResults.trim(),
      dueDate: form.dueDate,
      progress: 0,
      status: 'On track',
    };
    if (await saveGoals(form.employeeId, [...goalsOf(form.employeeId), goal], 'The goal was assigned.')) setForm(EMPTY_GOAL);
  };
  const change = (row, changes, message) =>
    saveGoals(row.employeeId, goalsOf(row.employeeId).map((g) => (g.id === row.goalId ? { ...g, ...changes } : g)), message);
  const remove = async (row) => {
    if (!(await appConfirm(`Remove the goal "${row.title}"?`, { title: "Remove Goal", confirmLabel: "Remove", destructive: true }))) return;
    saveGoals(row.employeeId, goalsOf(row.employeeId).filter((g) => g.id !== row.goalId), 'The goal was removed.');
  };

  return (
    <>
      <Panel title="Assign a goal" level={3}>
        <form className="sh-grid" onSubmit={add}>
          <EmployeeSelect employees={employees} value={form.employeeId} onChange={(employeeId) => setForm((prev) => ({ ...prev, employeeId }))} />
          <Field label="Goal"><input required maxLength={200} value={form.title} onChange={set('title')} /></Field>
          <Field label="Weight (%)"><input required type="number" min="1" max="100" value={form.weight} onChange={set('weight')} /></Field>
          <Field label="Due date"><input required type="date" value={form.dueDate} onChange={set('dueDate')} /></Field>
          <Field label="Key results" wide><textarea value={form.keyResults} onChange={set('keyResults')} /></Field>
          <div className="sh-wide sh-stack">
            <Message error={error} />
            <div className="sh-row"><Button type="submit" tone="primary" disabled={saving}>Assign goal</Button></div>
          </div>
        </form>
      </Panel>
      <Panel title={`${cycle} goals`}>
        <DataTable
          rows={rows}
          empty="No goals have been set for this cycle."
          columns={[
            { key: 'employeeName', label: 'Employee' },
            { key: 'title', label: 'Goal', render: (r) => <>{r.title}{typeof r.keyResults === 'string' && r.keyResults && <span className="sh-sub">{r.keyResults}</span>}</> },
            { key: 'weight', label: 'Weight', numeric: true, render: (r) => (r.weight ? `${r.weight}%` : '—') },
            { key: 'dueDate', label: 'Due', render: (r) => showDate(r.dueDate) },
            {
              key: 'progress',
              label: 'Progress',
              render: (r) => (
                <select
                  className="sh-select"
                  aria-label={`Progress of ${r.title}`}
                  disabled={saving}
                  value={Number(r.progress || 0)}
                  onChange={(e) => change(r, { progress: Number(e.target.value), status: Number(e.target.value) === 100 ? 'Completed' : 'On track' }, 'Progress was updated.')}
                >
                  {[...new Set([0, 25, 50, 75, 100, Number(r.progress || 0)])].sort((a, b) => a - b).map((n) => <option key={n} value={n}>{n}%</option>)}
                </select>
              ),
            },
            { key: 'status', label: 'Status', render: (r) => <Tag>{r.status}</Tag> },
            {
              key: 'actions',
              label: 'Action',
              render: (r) => (
                <div className="sh-row">
                  {r.status === 'Awaiting approval' && <Button tone="primary" disabled={saving} onClick={() => change(r, { status: 'On track' }, 'The goal was approved.')}>Approve</Button>}
                  <Button tone="danger" disabled={saving} onClick={() => remove(r)}>Remove</Button>
                </div>
              ),
            },
          ]}
        />
      </Panel>
    </>
  );
}

const emptyKpi = () => ({ id: '', employeeId: '', name: '', description: '', targetValue: '', actualValue: 0, unit: '', evaluationPeriod: currentReviewCycle(), dueDate: '' });

function Kpis({ employees, kpis, onSaved }) {
  const [form, setForm] = useState(emptyKpi);
  const [period, setPeriod] = useState('');
  const { save, saving, error } = useSave(onSaved);
  const set = (key) => (e) => setForm((prev) => ({ ...prev, [key]: e.target.value }));
  const managed = new Set(employees.map((e) => e.id));
  const team = kpis.filter((k) => managed.has(k.employeeId));
  const rows = team.filter((k) => !period || k.evaluationPeriod === period);

  const submit = async (event) => {
    event.preventDefault();
    const { id, employeeId, ...fields } = form;
    const body = {
      ...fields,
      description: fields.description?.trim() || null,
      targetValue: Number(fields.targetValue),
      actualValue: Number(fields.actualValue),
    };
    const saved = await save(
      () => (id ? apiClient.patch(`/v1/performance/kpis/${encodeURIComponent(id)}`, body) : apiClient.post('/v1/performance/kpis', { ...body, employeeId })),
      id ? 'The KPI was updated.' : 'The KPI was assigned.'
    );
    if (saved) setForm(emptyKpi());
  };
  const edit = (row) => setForm(Object.fromEntries(Object.keys(emptyKpi()).map((key) => [key, row[key] ?? ''])));

  return (
    <>
      <Panel title={form.id ? 'Edit KPI' : 'Assign a KPI'} level={3}>
        <form className="sh-grid" onSubmit={submit}>
          {form.id
            ? <Field label="Employee"><input disabled value={employees.find((e) => e.id === form.employeeId)?.name || form.employeeId} /></Field>
            : <EmployeeSelect employees={employees} value={form.employeeId} onChange={(employeeId) => setForm((prev) => ({ ...prev, employeeId }))} />}
          <Field label="KPI"><input required maxLength={200} value={form.name} onChange={set('name')} /></Field>
          <Field label="Target"><input required type="number" min="0.01" step="any" value={form.targetValue} onChange={set('targetValue')} /></Field>
          <Field label="Achieved so far"><input required type="number" min="0" step="any" value={form.actualValue} onChange={set('actualValue')} /></Field>
          <Field label="Unit"><input maxLength={40} placeholder="%, tickets, hours" value={form.unit} onChange={set('unit')} /></Field>
          <Field label="Period"><input required maxLength={80} value={form.evaluationPeriod} onChange={set('evaluationPeriod')} /></Field>
          <Field label="Due date"><input required type="date" value={form.dueDate} onChange={set('dueDate')} /></Field>
          <Field label="Description" wide><textarea value={form.description} onChange={set('description')} /></Field>
          <div className="sh-wide sh-stack">
            <Message error={error} />
            <div className="sh-row">
              <Button type="submit" tone="primary" disabled={saving}>{form.id ? 'Save KPI' : 'Assign KPI'}</Button>
              {form.id && <Button onClick={() => setForm(emptyKpi())}>Cancel</Button>}
            </div>
          </div>
        </form>
      </Panel>
      <Panel
        title="KPIs"
        actions={(
          <select className="sh-select" aria-label="Period" value={period} onChange={(e) => setPeriod(e.target.value)}>
            <option value="">All periods</option>
            {[...new Set(team.map((k) => k.evaluationPeriod))].map((p) => <option key={p}>{p}</option>)}
          </select>
        )}
      >
        <DataTable
          rows={rows}
          empty="No KPIs have been set."
          columns={[
            { key: 'employeeName', label: 'Employee' },
            { key: 'name', label: 'KPI', render: (r) => <>{r.name}<span className="sh-sub">{r.evaluationPeriod}</span></> },
            { key: 'targetValue', label: 'Target', numeric: true, render: (r) => `${r.targetValue} ${r.unit}` },
            { key: 'actualValue', label: 'Achieved', numeric: true, render: (r) => `${r.actualValue} ${r.unit}` },
            { key: 'progressPercentage', label: 'Progress', numeric: true, render: (r) => `${r.progressPercentage}%` },
            { key: 'dueDate', label: 'Due', render: (r) => showDate(r.dueDate) },
            { key: 'status', label: 'Status', render: (r) => <Tag>{r.status}</Tag> },
            { key: 'edit', label: 'Action', render: (r) => <Button onClick={() => edit(r)}>Edit</Button> },
          ]}
        />
      </Panel>
    </>
  );
}

function Feedback({ employees, reviews, cycle, onSaved }) {
  const [employeeId, setEmployeeId] = useState('');
  const [type, setType] = useState(FEEDBACK_TYPES[0]);
  const [content, setContent] = useState('');
  const { save, saving, error } = useSave(onSaved);
  const managed = new Set(employees.map((e) => e.id));
  const items = reviews
    .filter((r) => managed.has(r.employeeId))
    .flatMap((r) => r.feedback.map((f) => ({ ...f, key: `${r.id}-${f.id}`, employeeName: r.employeeName, cycle: r.cycle })))
    .sort((a, b) => String(b.date).localeCompare(String(a.date)));

  const submit = async (event) => {
    event.preventDefault();
    const saved = await save(
      () => apiClient.post('/v1/performance', { employeeId, cycle, addFeedback: { type, content: content.trim() } }),
      'Your feedback was sent.'
    );
    if (saved) setContent('');
  };

  return (
    <>
      <Panel title="Give feedback" note="The employee can read this on their own Performance page." level={3}>
        <form className="sh-grid" onSubmit={submit}>
          <EmployeeSelect employees={employees} value={employeeId} onChange={setEmployeeId} />
          <Field label="Type"><select value={type} onChange={(e) => setType(e.target.value)}>{FEEDBACK_TYPES.map((t) => <option key={t}>{t}</option>)}</select></Field>
          <Field label="Feedback" wide><textarea required maxLength={1000} value={content} onChange={(e) => setContent(e.target.value)} /></Field>
          <div className="sh-wide sh-stack">
            <Message error={error} />
            <div className="sh-row"><Button type="submit" tone="primary" disabled={saving}>Send feedback</Button></div>
          </div>
        </form>
      </Panel>
      <Panel title="Feedback given">
        {items.length === 0 ? <div className="sh-empty">No feedback yet.</div> : (
          <ul className="sh-thread">
            {items.map((f) => (
              <li key={f.key}>
                <strong>{f.employeeName}</strong> <Tag>{f.type || 'Feedback'}</Tag>
                <span className="sh-sub">{f.giver}, {showDate(f.date)}, {f.cycle}</span>
                {f.content}
              </li>
            ))}
          </ul>
        )}
      </Panel>
    </>
  );
}

function History({ employees, reviews }) {
  const [employeeId, setEmployeeId] = useState('');
  const managed = new Set(employees.map((e) => e.id));
  const rows = reviews.filter((r) => managed.has(r.employeeId) && (!employeeId || r.employeeId === employeeId));
  return (
    <Panel
      title="Review history"
      actions={(
        <select className="sh-select" aria-label="Employee" value={employeeId} onChange={(e) => setEmployeeId(e.target.value)}>
          <option value="">Everyone</option>
          {employees.map((e) => <option key={e.id} value={e.id}>{e.name}</option>)}
        </select>
      )}
    >
      <DataTable
        rows={rows}
        empty="No reviews yet."
        columns={[
          { key: 'employeeName', label: 'Employee', render: (r) => <>{r.employeeName}<span className="sh-sub">{r.department}</span></> },
          { key: 'cycle', label: 'Cycle' },
          { key: 'rating', label: 'Rating', render: (r) => <>{showStars(r)}{r.overallScore ? <span className="sh-sub">{r.rating}</span> : null}</> },
          { key: 'goals', label: 'Goal progress', numeric: true, render: (r) => (r.goals.length ? `${Math.round(average(r.goals.map((g) => Number(g.progress || 0))))}%` : '—') },
          { key: 'status', label: 'Status', render: (r) => <Tag>{r.status}</Tag> },
          { key: 'createdAt', label: 'Started', render: (r) => showDate(r.createdAt) },
        ]}
      />
    </Panel>
  );
}

const SELF_FIELDS = [['achievements', 'What went well'], ['challenges', 'What was difficult'], ['developmentGoals', 'What you want to improve']];

function MyReview({ reviews, kpis, cycle, currentUserId, onSaved }) {
  const mine = reviews.filter((r) => r.employeeId === currentUserId);
  const review = mine.find((r) => r.cycle === cycle);
  const [form, setForm] = useState(() => Object.fromEntries(SELF_FIELDS.map(([key]) => [key, review?.selfReview?.[key] || ''])));
  const { save, saving, error } = useSave(onSaved);
  const send = (extra, message) =>
    save(() => apiClient.post('/v1/performance', { cycle, selfReview: { ...review?.selfReview, submittedAt: undefined, draft: undefined, ...form, ...extra } }), message);

  return (
    <>
      <Panel title={`My ${cycle} self review`} note={review ? `Status: ${review.status}. Rating: ${showStars(review)}.` : 'Not started.'}>
        <form className="sh-grid" onSubmit={(e) => { e.preventDefault(); send({ submittedAt: new Date().toISOString() }, 'Your self review was sent.'); }}>
          {SELF_FIELDS.map(([key, label]) => (
            <Field key={key} label={label} wide>
              <textarea required={key === 'achievements'} value={form[key]} onChange={(e) => setForm((prev) => ({ ...prev, [key]: e.target.value }))} />
            </Field>
          ))}
          <div className="sh-wide sh-stack">
            <Message error={error} />
            <div className="sh-row">
              <Button type="submit" tone="primary" disabled={saving}>Send self review</Button>
              <Button disabled={saving} onClick={() => send({ draft: true }, 'Your draft was saved.')}>Save draft</Button>
            </div>
          </div>
        </form>
      </Panel>
      <Panel title="My goals and KPIs">
        <DataTable
          rows={[
            ...(review?.goals || []).map((g) => ({ id: `goal-${g.id}`, name: g.title, kind: 'Goal', progress: g.progress, due: g.dueDate, status: g.status })),
            ...kpis.filter((k) => k.employeeId === currentUserId).map((k) => ({ id: k.id, name: k.name, kind: 'KPI', progress: k.progressPercentage, due: k.dueDate, status: k.status })),
          ]}
          empty="Nothing has been set for you yet."
          columns={[
            { key: 'name', label: 'Name' },
            { key: 'kind', label: 'Type' },
            { key: 'progress', label: 'Progress', numeric: true, render: (r) => `${Number(r.progress || 0)}%` },
            { key: 'due', label: 'Due', render: (r) => showDate(r.due) },
            { key: 'status', label: 'Status', render: (r) => <Tag>{r.status}</Tag> },
          ]}
        />
      </Panel>
      <Panel title="Feedback for me">
        {mine.every((r) => !r.feedback.length) ? <div className="sh-empty">No feedback yet.</div> : (
          <ul className="sh-thread">
            {mine.flatMap((r) => r.feedback.map((f) => (
              <li key={`${r.id}-${f.id}`}><strong>{f.giver}</strong> <Tag>{f.type || 'Feedback'}</Tag><span className="sh-sub">{showDate(f.date)}, {r.cycle}</span>{f.content}</li>
            )))}
          </ul>
        )}
      </Panel>
    </>
  );
}

/** Reviews, goals, KPIs and feedback for everyone the signed-in lead, manager, HR user or admin may review. */
export default function TeamPerformance({ currentUserId, initialTab = 'reviews' }) {
  const { data, loading, error, reload } = useLiveData(loadPerformance, ['performance', 'employees'], EMPTY_DATA);
  const [tab, setTab] = useState(TABS.some(([id]) => id === initialTab) ? initialTab : 'reviews');
  const [cycle, setCycle] = useState(currentReviewCycle());
  const [success, setSuccess] = useState('');

  const employees = useMemo(() => data.employees.filter((e) => e.id !== currentUserId), [data.employees, currentUserId]);
  const cycles = [...new Set([...recentReviewCycles(4), ...data.reviews.map((r) => r.cycle)])];
  const onSaved = (message) => { setSuccess(message); reload(); };
  const Section = { reviews: Reviews, goals: Goals, kpis: Kpis, feedback: Feedback, history: History, mine: MyReview }[tab];

  return (
    <div className="sh-stack">
      <div className="sh-head">
        <div className="sh-row">
          {TABS.map(([id, label]) => (
            <Button key={id} active={tab === id} aria-pressed={tab === id} onClick={() => { setTab(id); setSuccess(''); }}>{label}</Button>
          ))}
        </div>
        {['reviews', 'goals', 'feedback', 'mine'].includes(tab) && (
          <label className="sh-row">Cycle
            <select className="sh-select" value={cycle} onChange={(e) => setCycle(e.target.value)}>{cycles.map((c) => <option key={c}>{c}</option>)}</select>
          </label>
        )}
      </div>
      <Message error={error} success={success} />
      {loading && !data.employees.length
        ? <div className="sh-empty">Loading…</div>
        : <Section key={tab === 'mine' ? cycle : tab} currentUserId={currentUserId} employees={employees} reviews={data.reviews} kpis={data.kpis} cycle={cycle} onSaved={onSaved} />}
    </div>
  );
}
