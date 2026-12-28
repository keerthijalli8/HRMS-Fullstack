import React, { useEffect, useRef, useState } from 'react';
import { Link, useNavigate } from 'react-router-dom';
import { apiClient, hasBackendSession } from '../../../api/index.js';
import { useAuth } from '../../../auth/AuthContext.jsx';
import { subscribeLiveSync } from '../../../services/liveSync.js';
import Card from '../components/Card';
import Kpi from '../components/Kpi';
import Drawer from '../components/Drawer';
import FormField from '../components/FormField';
import Select from '../components/Select';
import Textarea from '../components/Textarea';
import Tag from '../components/Tag';
import Avatar from '../components/Avatar';
import StatusPill from '../components/StatusPill';
import KanbanBoard from '../components/KanbanBoard';
import PersonSelect from '../components/PersonSelect';
import ExtensionRequest from '../../../shared/ExtensionRequest.jsx';
import { DataTable } from '../../../shared/ui.jsx';
import { TASK_STATUSES } from '../../../utils/recordValues.js';
import SearchEmployeeSelect from '../components/SearchEmployeeSelect';
import {
  CheckSquare,
  Plus,
  LayoutGrid,
  List,
  Calendar,
  AlertCircle,
  Clock,
  Paperclip,
  Send,
  Check,
  Filter,
  Gauge,
  Briefcase,
  UserPlus,
  TrendingUp,
  Layers,
  AlertOctagon,
  ArrowUpRight,
} from 'lucide-react';

const isOpen = (task) => !['Done', 'Cancelled'].includes(task.status);

function mapServerTaskToManager(task) {
  const assigneeName = task.assigneeName || task.assigneeId || 'Team Member';
  const dueDate = task.dueDate || '';
  const parsedDueDate = dueDate ? new Date(dueDate) : null;
  const overdue = parsedDueDate && !Number.isNaN(parsedDueDate.getTime())
    && parsedDueDate < new Date(new Date().setHours(0, 0, 0, 0))
    && isOpen(task);
  return {
    ...(task.meta || {}),
    id: task.id,
    title: task.title,
    description: task.description || '',
    status: task.status || 'To do',
    progress: Number(task.progress ?? 0),
    waitingForManager: Boolean(task.waitingForManager),
    assigneeId: task.assigneeId,
    assigneeName,
    assigneeAvatar: assigneeName.slice(0, 2).toUpperCase(),
    priority: task.priority || 'Medium',
    dueDate,
    isOverdue: Boolean(overdue),
    subtasks: Array.isArray(task.checklist) ? task.checklist : [],
    comments: Array.isArray(task.comments) ? task.comments : [],
    activity: task.meta?.activity || [
      { action: 'Loaded from database', time: (task.createdAt || '').slice(0, 10) },
    ],
  };
}

export default function Tasks({ employees = [], onTriggerToast }) {
  const { user, logout } = useAuth();
  const navigate = useNavigate();
  const [tasks, setTasks] = useState([]);
  // Workload per assignee, built from the tasks loaded from the database.
  const teamWorkloadList = Object.values(
    tasks.reduce((acc, task) => {
      const key = task.assigneeId || task.assigneeName;
      if (!key) return acc;
      const row = acc[key] || { employeeId: key, name: task.assigneeName, totalTasks: 0, openTasks: 0, completedTasks: 0, overdueCount: 0 };
      row.totalTasks += 1;
      if (task.status === 'Done') row.completedTasks += 1;
      if (isOpen(task)) row.openTasks += 1;
      if (task.isOverdue) row.overdueCount += 1;
      acc[key] = row;
      return acc;
    }, {})
  ).sort((a, b) => b.totalTasks - a.totalTasks);
  const [viewMode, setViewMode] = useState('board'); // 'board' | 'list'
  const toastHandlerRef = useRef(onTriggerToast);
  toastHandlerRef.current = onTriggerToast;

  useEffect(() => {
    let active = true;
    const syncTasks = () => {
      if (!hasBackendSession()) return Promise.resolve();
      return apiClient
        .get('/v1/tasks')
        .then((res) => {
          if (!active || !Array.isArray(res?.data)) return;
          const list = res.data.map(mapServerTaskToManager);
          setTasks(list);
          // Keep an open task in step with changes made by the employee or HR.
          setSelectedTask((current) => (current ? list.find((task) => task.id === current.id) || null : null));
        })
        .catch((error) => {
          if (active) toastHandlerRef.current?.(error?.message || 'Could not load sprint tasks.');
        });
    };

    syncTasks();
    const unsub = subscribeLiveSync(['tasks', 'employees', 'state'], syncTasks);
    return () => {
      active = false;
      unsub();
    };
  }, []);
  const [selectedPerson, setSelectedPerson] = useState('all');
  const [filterPriority, setFilterPriority] = useState('all');

  // Assign Task Drawer State
  const [isAssignDrawerOpen, setIsAssignDrawerOpen] = useState(false);
  const [assignForm, setAssignForm] = useState({
    title: '',
    description: '',
    assigneeId: '',
    priority: 'High',
    startDate: '',
    dueDate: '',
    linkedGoal: '',
    checklist: [{ text: '', done: false }],
    reminder: '1 day before',
  });
  const [assignErrors, setAssignErrors] = useState({});
  const [assignableEmployees, setAssignableEmployees] = useState([]);
  const [isLoadingAssignees, setIsLoadingAssignees] = useState(false);
  const [assigneeLoadError, setAssigneeLoadError] = useState('');
  const [isAssigning, setIsAssigning] = useState(false);

  useEffect(() => {
    if (!isAssignDrawerOpen) return undefined;
    let active = true;
    setAssignableEmployees([]);
    setAssigneeLoadError('');

    if (!hasBackendSession()) {
      setAssigneeLoadError(
        user?.testOnly
          ? 'This is a local demo session, not a backend login. Sign out and sign in with your manager account to load team employees.'
          : 'Your backend session is missing or expired. Sign in again to load team employees.'
      );
      return () => {
        active = false;
      };
    }

    setIsLoadingAssignees(true);
    apiClient.get('/v1/employees?taskAssignees=true')
      .then((res) => {
        if (!active) return;
        const rows = Array.isArray(res?.data) ? res.data : [];
        setAssignableEmployees(rows);
        if (!rows.length) setAssigneeLoadError('No active employees are assigned to your team.');
      })
      .catch((error) => {
        if (active) setAssigneeLoadError(error?.message || 'Could not load team employees.');
      })
      .finally(() => {
        if (active) setIsLoadingAssignees(false);
      });

    return () => {
      active = false;
    };
  }, [isAssignDrawerOpen, user?.testOnly]);

  // Task Detail Drawer State
  const [selectedTask, setSelectedTask] = useState(null);
  const [newComment, setNewComment] = useState('');
  const [isExtendingDeadline, setIsExtendingDeadline] = useState(false);
  const [extendedDate, setExtendedDate] = useState('');
  const [extendReason, setExtendReason] = useState('');

  const notify = (msg, undoFn) => {
    if (onTriggerToast) onTriggerToast(msg, undoFn);
  };

  // Move task (Kanban drag/drop or keyboard action)
  const handleMoveTask = async (taskId, targetStatus) => {
    const targetTask = tasks.find((t) => t.id === taskId);
    if (!targetTask) return;

    if (hasBackendSession()) {
      try {
        const res = await apiClient.patch(`/v1/tasks/${encodeURIComponent(taskId)}`, {
          status: targetStatus,
          progress: targetStatus === 'Done' ? 100 : undefined,
        });
        if (!res?.data?.id) throw new Error('The task status was not saved by the backend.');
        const updatedTask = mapServerTaskToManager(res?.data);
        setTasks((current) => current.map((task) => task.id === taskId ? updatedTask : task));
        setSelectedTask((current) => current?.id === taskId ? updatedTask : current);
        notify(`Moved "${targetTask.title}" to ${targetStatus}`);
      } catch (error) {
        notify(error?.message || 'Could not update task status.');
      }
      return;
    }

    const prev = [...tasks];
    setTasks(
      tasks.map((t) =>
        t.id === taskId
          ? {
              ...t,
              status: targetStatus,
              isOverdue: targetStatus === 'Done' ? false : t.isOverdue,
              activity: [
                {
                  action: `Status moved to ${targetStatus}`,
                  time: 'Just now',
                },
                ...t.activity,
              ],
            }
          : t
      )
    );

    notify(
      `Moved "${targetTask.title}" to ${targetStatus}`,
      () => setTasks(prev)
    );
  };

  // Assign Task submit
  const handleAssignTaskSubmit = async () => {
    if (!assignForm.title.trim()) {
      setAssignErrors((current) => ({ ...current, title: 'Task title is required' }));
      return;
    }
    if (!assignForm.assigneeId) {
      setAssignErrors((current) => ({ ...current, assigneeId: 'Select an employee before assigning.' }));
      return;
    }
    if (!hasBackendSession()) {
      setAssignErrors((current) => ({
        ...current,
        assigneeId: 'A backend-authenticated account is required to assign a database task.',
      }));
      return;
    }

    const assignee = assignableEmployees.find((employee) => employee.id === assignForm.assigneeId);
    if (!assignee) {
      setAssignErrors((current) => ({ ...current, assigneeId: 'Select an active member of your team.' }));
      return;
    }

    setIsAssigning(true);
    try {
      const res = await apiClient.post('/v1/tasks', {
        title: assignForm.title.trim(),
        description: assignForm.description,
        assigneeId: assignForm.assigneeId,
        priority: assignForm.priority,
        status: 'To do',
        dueDate: assignForm.dueDate,
        checklist: assignForm.checklist
          .filter((item) => item.text.trim())
          .map((item) => ({ title: item.text.trim(), done: false })),
        meta: {
          linkedGoal: assignForm.linkedGoal,
          startDate: assignForm.startDate,
          activity: [activityEntry(`Task assigned to ${assignee.name}`)],
        },
      });
      if (!res?.data?.id) throw new Error('The task was not saved by the backend.');
      const newTask = mapServerTaskToManager(res.data);
      setTasks((current) => [newTask, ...current]);
      setIsAssignDrawerOpen(false);
      setAssignForm({
        title: '',
        description: '',
        assigneeId: '',
        priority: 'High',
        startDate: '',
        dueDate: '',
        linkedGoal: '',
        checklist: [{ text: '', done: false }],
        reminder: '1 day before',
      });
      setAssignErrors({});
      notify(`Task assigned to ${newTask.assigneeName}`);
    } catch (error) {
      notify(error?.message || 'Could not assign the sprint task.');
    } finally {
      setIsAssigning(false);
    }
  };

  // Saves changes to the open task, then shows what the server stored.
  const saveSelectedTask = async (changes) => {
    try {
      const res = await apiClient.patch(`/v1/tasks/${encodeURIComponent(selectedTask.id)}`, changes);
      const updated = mapServerTaskToManager(res.data);
      setTasks((current) => current.map((task) => (task.id === updated.id ? updated : task)));
      setSelectedTask((current) => (current?.id === updated.id ? updated : current));
      return true;
    } catch (error) {
      notify(error?.message || 'The task could not be saved.');
      return false;
    }
  };

  const activityEntry = (action) => ({ action, time: new Date().toLocaleString('en-IN', { dateStyle: 'medium', timeStyle: 'short' }) });

  const handleAddComment = async () => {
    if (!newComment.trim() || !selectedTask) return;
    const comment = {
      author: user?.name || 'Manager',
      text: newComment.trim(),
      time: activityEntry('').time,
      timestamp: new Date().toISOString(),
    };
    if (await saveSelectedTask({ comments: [...selectedTask.comments, comment] })) setNewComment('');
  };

  const handleToggleSubtask = (subtaskId) => saveSelectedTask({
    checklist: selectedTask.subtasks.map((s) => (s.id === subtaskId ? { ...s, done: !s.done } : s)),
  });

  const handleExtendDeadlineSubmit = async () => {
    if (!extendedDate || !selectedTask) return;
    const saved = await saveSelectedTask({
      dueDate: extendedDate,
      meta: {
        activity: [
          activityEntry(`Deadline extended to ${extendedDate} (${extendReason || 'Manager approval'})`),
          ...selectedTask.activity,
        ],
      },
    });
    if (!saved) return;
    setIsExtendingDeadline(false);
    setExtendedDate('');
    setExtendReason('');
    notify(`Deadline extended to ${extendedDate} for "${selectedTask.title}"`);
  };

  // Filter tasks
  const filteredTasks = tasks.filter((t) => {
    if (selectedPerson !== 'all' && t.assigneeId !== selectedPerson) return false;
    if (filterPriority !== 'all' && t.priority !== filterPriority) return false;
    return true;
  });
  const taskStats = {
    open: tasks.filter(isOpen).length,
    inProgress: tasks.filter((task) => task.status === 'In progress').length,
    overdue: tasks.filter((task) => task.isOverdue).length,
    completed: tasks.filter((task) => task.status === 'Done').length,
  };

  return (
    <div className="flex flex-col gap-3 w-full">
      <div className="flex items-center justify-end flex-wrap gap-3">
        <div className="flex items-center gap-2 ml-auto">
          {/* View Toggle */}
          <div className="flex items-center bg-surface2 rounded-xl border border-line p-0.5 text-[12px] font-semibold">
            <button
              type="button"
              onClick={() => setViewMode('board')}
              className={`flex items-center gap-1.5 px-3 py-1.5 rounded-lg transition-colors ${
                viewMode === 'board' ? 'bg-accent text-on-accent' : 'text-muted'
              }`}
            >
              <LayoutGrid size={13} />
              <span>Board</span>
            </button>
            <button
              type="button"
              onClick={() => setViewMode('list')}
              className={`flex items-center gap-1.5 px-3 py-1.5 rounded-lg transition-colors ${
                viewMode === 'list' ? 'bg-accent text-on-accent' : 'text-muted'
              }`}
            >
              <List size={13} />
              <span>List</span>
            </button>
            <button
              type="button"
              onClick={() => setViewMode('capacity')}
              className={`flex items-center gap-1.5 px-3 py-1.5 rounded-lg transition-colors ${
                viewMode === 'capacity' ? 'bg-accent text-on-accent' : 'text-muted'
              }`}
            >
              <Gauge size={13} />
              <span>Capacity & Staffing</span>
            </button>
          </div>

          <button
            type="button"
            onClick={() => setIsAssignDrawerOpen(true)}
            className="flex items-center gap-1.5 px-3.5 py-2 rounded-xl bg-accent text-on-accent text-[12.5px] font-bold shadow-sm hover:opacity-90"
          >
            <Plus size={14} strokeWidth={2.4} />
            <span>Assign task</span>
          </button>
        </div>
      </div>

      {/* View Mode Switching: Capacity & Staffing vs Board/List */}
      {viewMode === 'capacity' ? (
        <Card title="Workload by person" subtitle="Counted from the tasks your team has now">
          <DataTable
            columns={[
              { key: 'name', label: 'Person' },
              { key: 'openTasks', label: 'Open', numeric: true },
              { key: 'overdueCount', label: 'Overdue', numeric: true },
              { key: 'completedTasks', label: 'Done', numeric: true },
              { key: 'totalTasks', label: 'All tasks', numeric: true },
            ]}
            rows={teamWorkloadList.map((row) => ({ ...row, id: row.employeeId }))}
            empty="No tasks have been assigned to your team yet."
          />
        </Card>
      ) : (
        <>
          {/* Summary KPI Tiles */}
          <div className="grid grid-cols-2 md:grid-cols-4 gap-3.5">
            <Kpi
              label="Open Tasks"
              value={taskStats.open}
              change={`${tasks.length} total`}
              sublabel="Across your team"
              trend="neutral"
            />
            <Kpi
              label="In Progress"
              value={taskStats.inProgress}
              change="Active now"
              sublabel="Currently in progress"
              trend="up"
            />
            <Kpi
              label="Tasks Overdue"
              value={taskStats.overdue}
              change="Needs attention"
              sublabel="Past due date"
              trend="down"
            />
            <Kpi
              label="Completed Tasks"
              value={taskStats.completed}
              change="Total"
              sublabel="Marked complete"
              trend="up"
            />
          </div>

          {/* Grid: 2 equal columns, widgets taskboard and tasklist */}
          <div className="grid grid-cols-1 md:grid-cols-2 gap-4">
            {/* Widget: taskboard (spans 2) */}
            <Card
              id="taskboard"
              title="Sprint Task Board"
              className="col-span-1 md:col-span-2"
              action={
                <div className="flex items-center gap-3">
                  <PersonSelect
                    employees={employees}
                    selectedPerson={selectedPerson}
                    onChange={setSelectedPerson}
                    label="Assignee:"
                  />
                  <div className="flex items-center gap-1 text-[11px] font-semibold text-muted">
                    <span>Priority:</span>
                    <select
                      value={filterPriority}
                      onChange={(e) => setFilterPriority(e.target.value)}
                      className="bg-[#0a222b] text-ink rounded-lg px-2 py-1 border border-line text-[11px] outline-none cursor-pointer"
                      style={{ colorScheme: 'dark' }}
                    >
                      <option value="all" className="bg-[#0a222b] text-ink">All</option>
                      <option value="High" className="bg-[#0a222b] text-ink">High</option>
                      <option value="Medium" className="bg-[#0a222b] text-ink">Medium</option>
                      <option value="Low" className="bg-[#0a222b] text-ink">Low</option>
                    </select>
                  </div>
                </div>
              }
            >
              {viewMode === 'board' ? (
                <KanbanBoard
                  tasks={filteredTasks}
                  onTaskClick={setSelectedTask}
                  onMoveTask={handleMoveTask}
                />
              ) : (
                /* List View */
                <div className="overflow-x-auto w-full rounded-xl border border-line bg-surface/30">
                  <table className="w-full border-collapse text-left min-w-[650px] text-[12.5px]">
                    <thead>
                      <tr className="border-b border-line bg-surface2/50 text-[11px] font-bold uppercase tracking-wider text-muted font-mono">
                        <th className="py-2.5 px-3">Task Title</th>
                        <th className="py-2.5 px-3">Assignee</th>
                        <th className="py-2.5 px-3">Priority</th>
                        <th className="py-2.5 px-3">Status</th>
                        <th className="py-2.5 px-3">Due Date</th>
                        <th className="py-2.5 px-3 text-right">Subtasks</th>
                      </tr>
                    </thead>
                    <tbody className="divide-y divide-line/30">
                      {filteredTasks.map((t) => (
                        <tr
                          key={t.id}
                          onClick={() => setSelectedTask(t)}
                          className="hover:bg-surface2/40 cursor-pointer transition-colors"
                        >
                          <td className="py-3 px-3 font-semibold text-ink">{t.title}</td>
                          <td className="py-3 px-3">
                            <div className="flex items-center gap-2">
                              <Avatar name={t.assigneeName} size={22} />
                              <span className="text-muted">{t.assigneeName}</span>
                            </div>
                          </td>
                          <td className="py-3 px-3">
                            <Tag
                              variant={
                                t.priority === 'High'
                                  ? 'bad'
                                  : t.priority === 'Medium'
                                  ? 'warn'
                                  : 'default'
                              }
                            >
                              {t.priority}
                            </Tag>
                          </td>
                          <td className="py-3 px-3">
                            <span className="px-2 py-0.5 rounded-full text-[11px] font-semibold bg-surface2 text-ink border border-line">
                              {t.status}
                            </span>
                          </td>
                          <td className="py-3 px-3 font-mono">
                            <span className={t.isOverdue ? 'text-bad font-bold' : 'text-muted'}>
                              {t.dueDate}
                            </span>
                          </td>
                          <td className="py-3 px-3 text-right font-mono text-muted">
                            {t.subtasks?.filter((s) => s.done).length || 0}/{t.subtasks?.length || 0}
                          </td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>
              )}
            </Card>

            {/* Widget: tasklist (spans 2) - Workload by Engineer */}
            <Card
              id="tasklist"
              title="Team Workload & Capacity Tracker"
              className="col-span-1 md:col-span-2"
              action={
                <span className="text-[11px] font-mono text-muted">
                  {teamWorkloadList.length} team member{teamWorkloadList.length === 1 ? '' : 's'} with tasks
                </span>
              }
            >
              <div className="grid grid-cols-1 md:grid-cols-2 gap-3.5">
                {teamWorkloadList.length === 0 && (
                  <p className="text-[12px] text-muted">No tasks assigned yet. Workload appears here once tasks are created.</p>
                )}
                {teamWorkloadList.map((w) => {
                  const pct = Math.round((w.completedTasks / w.totalTasks) * 100);

                  return (
                    <div
                      key={w.employeeId}
                      className="p-3.5 rounded-xl bg-surface2/30 border border-line flex items-center justify-between gap-3"
                    >
                      <div className="flex items-center gap-2.5 min-w-0">
                        <Avatar name={w.name} size={32} />
                        <div className="flex flex-col min-w-0">
                          <span className="text-[13px] font-semibold text-ink truncate">
                            {w.name}
                          </span>
                          <span className="text-[11px] text-muted font-mono">
                            {w.completedTasks} of {w.totalTasks} completed
                          </span>
                        </div>
                      </div>

                      <div className="flex items-center gap-3 shrink-0">
                        <div className="w-24 flex flex-col gap-1">
                          <div className="w-full h-1.5 rounded-full bg-surface2 overflow-hidden">
                            <div
                              className="h-full bg-accent rounded-full transition-all"
                              style={{ width: `${pct}%` }}
                            />
                          </div>
                          <span className="text-[10px] font-mono text-muted text-right">
                            {pct}%
                          </span>
                        </div>

                        {w.overdueCount > 0 && (
                          <span className="px-2 py-0.5 rounded-full text-[10px] font-bold bg-bad/20 text-bad border border-bad/40">
                            {w.overdueCount} overdue
                          </span>
                        )}
                      </div>
                    </div>
                  );
                })}
              </div>
            </Card>
          </div>
        </>
      )}

      {/* Assign Task Drawer */}
      <Drawer
        isOpen={isAssignDrawerOpen}
        onClose={() => setIsAssignDrawerOpen(false)}
        title="Assign New Sprint Task"
        width="520px"
      >
        <div className="flex flex-col gap-4">
          <FormField label="Task Title" id="tsk-title" error={assignErrors.title} required>
            <input
              id="tsk-title"
              type="text"
              value={assignForm.title}
              onChange={(e) => setAssignForm({ ...assignForm, title: e.target.value })}
              placeholder="e.g. Implement WebSocket reconnection retry backoff"
              className="w-full bg-surface2 text-ink text-[13px] px-3.5 py-2 rounded-xl border border-line focus:border-accent outline-none"
            />
          </FormField>

          <FormField label="Description" id="tsk-desc">
            <Textarea
              id="tsk-desc"
              value={assignForm.description}
              onChange={(e) => setAssignForm({ ...assignForm, description: e.target.value })}
              placeholder="Detailed acceptance criteria, reproduction steps, or context..."
              rows={2}
            />
          </FormField>

          <div className="grid grid-cols-2 gap-3">
            <FormField
              label="Assignee"
              id="tsk-assignee"
              error={assignErrors.assigneeId || assigneeLoadError}
              required
            >
              <SearchEmployeeSelect
                value={assignForm.assigneeId}
                employees={assignableEmployees}
                loading={isLoadingAssignees}
                error={Boolean(assignErrors.assigneeId || assigneeLoadError)}
                emptyMessage={assigneeLoadError || 'No matching active team employees.'}
                onChange={(assigneeId) => {
                  setAssignForm((current) => ({ ...current, assigneeId }));
                  setAssignErrors((current) => ({ ...current, assigneeId: '' }));
                }}
              />
              {user?.testOnly && (
                <button
                  type="button"
                  onClick={() => {
                    logout();
                    navigate('/login', { replace: true });
                  }}
                  className="self-start text-[11px] font-semibold text-accent hover:underline"
                >
                  Sign out and use backend sign-in
                </button>
              )}
            </FormField>

            <FormField label="Priority" id="tsk-priority">
              <Select
                id="tsk-priority"
                value={assignForm.priority}
                onChange={(e) => setAssignForm({ ...assignForm, priority: e.target.value })}
                options={['Low', 'Medium', 'High']}
              />
            </FormField>
          </div>

          <div className="grid grid-cols-2 gap-3">
            <FormField label="Start Date" id="tsk-start">
              <input
                id="tsk-start"
                type="date"
                value={assignForm.startDate}
                onChange={(e) => setAssignForm({ ...assignForm, startDate: e.target.value })}
                className="w-full bg-surface2 text-ink text-[13px] px-3.5 py-2 rounded-xl border border-line font-mono"
              />
            </FormField>
            <FormField label="Due Date" id="tsk-due">
              <input
                id="tsk-due"
                type="date"
                value={assignForm.dueDate}
                onChange={(e) => setAssignForm({ ...assignForm, dueDate: e.target.value })}
                className="w-full bg-surface2 text-ink text-[13px] px-3.5 py-2 rounded-xl border border-line font-mono"
              />
            </FormField>
          </div>

          <FormField label="Link to OKR / Goal" id="tsk-goal">
            <input
              id="tsk-goal"
              type="text"
              value={assignForm.linkedGoal}
              placeholder="Optional goal or OKR title"
              onChange={(e) => setAssignForm({ ...assignForm, linkedGoal: e.target.value })}
              className="w-full bg-surface2 text-ink text-[13px] px-3.5 py-2 rounded-xl border border-line"
            />
          </FormField>

          <FormField label="Reminder Schedule" id="tsk-reminder">
            <Select
              id="tsk-reminder"
              value={assignForm.reminder}
              onChange={(e) => setAssignForm({ ...assignForm, reminder: e.target.value })}
              options={['1 day before', 'On due date', '2 hours before deadline']}
            />
          </FormField>

          <div className="flex items-center justify-end gap-3 pt-3 border-t border-line mt-2">
            <button
              type="button"
              onClick={() => setIsAssignDrawerOpen(false)}
              className="px-3.5 py-2 rounded-xl bg-surface2 text-muted border border-line text-[12.5px] font-semibold"
            >
              Cancel
            </button>
            <button
              type="button"
              onClick={handleAssignTaskSubmit}
              disabled={isAssigning || isLoadingAssignees}
              className="px-4 py-2 rounded-xl bg-accent text-on-accent text-[12.5px] font-bold shadow-sm hover:opacity-90 disabled:opacity-50 disabled:cursor-not-allowed"
            >
              {isAssigning ? 'Assigning…' : 'Assign task'}
            </button>
          </div>
        </div>
      </Drawer>

      {/* Task Detail Drawer */}
      <Drawer
        isOpen={Boolean(selectedTask)}
        onClose={() => {
          setSelectedTask(null);
          setIsExtendingDeadline(false);
        }}
        title={selectedTask?.title || 'Task Details'}
        width="520px"
      >
        {selectedTask && (
          <div className="flex flex-col gap-4 text-[13px]">
            <div className="flex items-center justify-between flex-wrap gap-2 pb-3 border-b border-line">
              <div className="flex items-center gap-2">
                <Tag
                  variant={
                    selectedTask.priority === 'High'
                      ? 'bad'
                      : selectedTask.priority === 'Medium'
                      ? 'warn'
                      : 'default'
                  }
                >
                  {selectedTask.priority} Priority
                </Tag>
                <select
                  aria-label="Task status"
                  value={selectedTask.status}
                  onChange={(e) => handleMoveTask(selectedTask.id, e.target.value)}
                  className="bg-surface2 text-ink text-[12px] px-2 py-1 rounded-lg border border-line"
                >
                  {TASK_STATUSES.map((s) => <option key={s} value={s}>{s}</option>)}
                </select>
              </div>

              <button
                type="button"
                onClick={() => handleMoveTask(selectedTask.id, 'Done')}
                className="px-3 py-1 rounded-xl bg-good text-[#06141c] text-[11.5px] font-bold flex items-center gap-1 shadow-sm"
              >
                <Check size={13} strokeWidth={2.4} />
                <span>Mark complete</span>
              </button>
            </div>

            <p className="text-ink/90 leading-relaxed bg-surface2/40 p-3 rounded-xl border border-line/40">
              {selectedTask.description}
            </p>

            <div className="grid grid-cols-2 gap-3 text-[12px]">
              <div>
                <span className="text-muted block text-[11px]">Assignee</span>
                <span className="font-bold text-ink flex items-center gap-1.5 mt-0.5">
                  <Avatar name={selectedTask.assigneeName} size={20} />
                  {selectedTask.assigneeName}
                </span>
              </div>
              <div>
                <span className="text-muted block text-[11px]">Due Date</span>
                <span className={`font-mono font-bold mt-0.5 inline-block ${selectedTask.isOverdue ? 'text-bad' : 'text-ink'}`}>
                  {selectedTask.dueDate} {selectedTask.isOverdue && '(Overdue)'}
                </span>
              </div>
            </div>

            <ExtensionRequest
              taskId={selectedTask.id}
              request={selectedTask.extensionRequested}
              canDecide
              onDecided={(decision) => notify(`New deadline ${decision.toLowerCase()} for "${selectedTask.title}"`)}
            />

            {/* Extend deadline accordion */}
            <div className="p-3 rounded-xl bg-surface2/30 border border-line flex flex-col gap-2">
              <div className="flex items-center justify-between">
                <span className="text-[12px] font-semibold text-muted">Need more time?</span>
                <button
                  type="button"
                  onClick={() => setIsExtendingDeadline(!isExtendingDeadline)}
                  className="text-[12px] text-accent font-bold hover:underline"
                >
                  {isExtendingDeadline ? 'Cancel' : 'Extend deadline'}
                </button>
              </div>

              {isExtendingDeadline && (
                <div className="flex flex-col gap-2 pt-2 border-t border-line/40">
                  <input
                    type="date"
                    aria-label="New due date"
                    value={extendedDate}
                    onChange={(e) => setExtendedDate(e.target.value)}
                    className="w-full bg-surface2 text-ink text-[12px] px-3 py-1.5 rounded-lg border border-line font-mono"
                  />
                  <input
                    type="text"
                    value={extendReason}
                    onChange={(e) => setExtendReason(e.target.value)}
                    placeholder="Reason for extension (e.g. Waiting on partner API)"
                    className="w-full bg-surface2 text-ink text-[12px] px-3 py-1.5 rounded-lg border border-line"
                  />
                  <button
                    type="button"
                    onClick={handleExtendDeadlineSubmit}
                    className="self-end px-3 py-1 bg-accent text-on-accent text-[11.5px] font-bold rounded-lg"
                  >
                    Confirm extension
                  </button>
                </div>
              )}
            </div>

            {/* Subtasks checklist */}
            {selectedTask.subtasks?.length > 0 && (
              <div className="flex flex-col gap-2">
                <span className="text-[11px] font-bold uppercase tracking-wider text-muted font-mono">
                  Subtasks Checklist
                </span>
                <div className="flex flex-col gap-1.5">
                  {selectedTask.subtasks.map((st) => (
                    <label key={st.id} className="flex items-center gap-2 cursor-pointer text-[12px]">
                      <input
                        type="checkbox"
                        checked={st.done}
                        onChange={() => handleToggleSubtask(st.id)}
                        className="rounded bg-surface2 border-line text-accent w-3.5 h-3.5"
                      />
                      <span className={st.done ? 'line-through text-muted' : 'text-ink'}>
                        {st.title}
                      </span>
                    </label>
                  ))}
                </div>
              </div>
            )}

            {/* Comments Thread */}
            <div className="flex flex-col gap-2 pt-2 border-t border-line">
              <span className="text-[11px] font-bold uppercase tracking-wider text-muted font-mono">
                Discussion & Notes
              </span>
              <div className="flex flex-col gap-2 max-h-36 overflow-y-auto">
                {selectedTask.comments?.map((c, i) => (
                  <div key={i} className="p-2.5 rounded-lg bg-surface2/40 text-[11.5px] flex flex-col gap-0.5">
                    <div className="flex items-center justify-between text-muted text-[10.5px]">
                      <strong className="text-ink">{c.author}</strong>
                      <span className="font-mono">{c.time}</span>
                    </div>
                    <p className="text-ink/90 mt-0.5">{c.text}</p>
                  </div>
                ))}
              </div>

              <div className="flex items-center gap-2 mt-1">
                <input
                  type="text"
                  value={newComment}
                  onChange={(e) => setNewComment(e.target.value)}
                  onKeyDown={(e) => e.key === 'Enter' && handleAddComment()}
                  placeholder="Post comment to thread..."
                  className="flex-1 bg-surface2 text-ink text-[12px] px-3 py-1.5 rounded-lg border border-line outline-none"
                />
                <button
                  type="button"
                  onClick={handleAddComment}
                  className="p-2 rounded-lg bg-accent text-on-accent"
                >
                  <Send size={13} />
                </button>
              </div>
            </div>
          </div>
        )}
      </Drawer>
    </div>
  );
}

