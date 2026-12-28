/**
 * The shifts and roster the HR attendance pages need, read from the server.
 * Shifts are edited in shared/ShiftRoster.jsx.
 */
import { apiClient, hasBackendSession } from '../../../api/index.js';

const EVENT_NAME = 'hrms_shifts_updated';
const PAST_DAYS = 45;
const FUTURE_DAYS = 14;
const DEFAULT_SHIFT = { code: 'GEN', name: 'General Shift', startTime: '09:00', endTime: '18:00', breakMinutes: 60, graceMinutes: 15 };

let shiftsByCode = new Map();
let rosterByEmployee = new Map();
let pendingRequests = 0;

const isoDay = (offset) => {
  const date = new Date();
  date.setDate(date.getDate() + offset);
  return date.toLocaleDateString('en-CA', { timeZone: 'Asia/Kolkata' });
};

export async function syncShiftsFromApi() {
  if (!hasBackendSession()) return;
  const [shifts, roster, swaps] = await Promise.all([
    apiClient.get('/v1/shifts?includeInactive=true'),
    apiClient.get(`/v1/shifts/roster?start=${isoDay(-PAST_DAYS)}&end=${isoDay(FUTURE_DAYS)}`),
    apiClient.get('/v1/shifts/swaps'),
  ]);
  shiftsByCode = new Map(shifts.data.map((shift) => [shift.code, shift]));
  rosterByEmployee = new Map(roster.data.map((row) => [row.employeeId, row.days]));
  pendingRequests = swaps.data.filter((row) => row.status === 'Pending').length;
  window.dispatchEvent(new CustomEvent(EVENT_NAME));
}

export function subscribeShifts(callback) {
  window.addEventListener(EVENT_NAME, callback);
  return () => window.removeEventListener(EVENT_NAME, callback);
}

export const getPendingCount = () => pendingRequests;

export function formatTime12(time24) {
  const [hours, minutes = '00'] = String(time24 || '').split(':');
  const hour = Number(hours);
  if (!time24 || Number.isNaN(hour)) return '--';
  return `${String(hour % 12 || 12).padStart(2, '0')}:${minutes.slice(0, 2)} ${hour >= 12 ? 'PM' : 'AM'}`;
}

const minutesOf = (time) => {
  const [hours, minutes] = String(time).split(':').map(Number);
  return hours * 60 + (minutes || 0);
};

function toAttendanceShift(shift) {
  const start = shift.startTime;
  const end = shift.endTime;
  const length = minutesOf(end) - minutesOf(start);
  const durationMinutes = length > 0 ? length : length + 24 * 60;
  return {
    code: shift.code,
    name: shift.name,
    start,
    end,
    breakMinutes: shift.breakMinutes,
    graceMinutes: shift.graceMinutes,
    durationMinutes,
    netMinutes: Math.max(0, durationMinutes - shift.breakMinutes),
  };
}

export function getShiftForDay(employeeId, dateKey) {
  const day = rosterByEmployee.get(employeeId)?.[dateKey];
  const weekday = new Date(`${dateKey}T12:00:00`).getDay();
  const isWeekOff = day ? day.isWeekOff : weekday === 0 || weekday === 6;
  if (isWeekOff) return { shift: null, code: 'WO', isWeekOff: true, source: day?.source || 'default' };
  const shift = { ...DEFAULT_SHIFT, ...(shiftsByCode.get(day?.code || 'GEN') || {}), ...(day && { startTime: day.startTime, endTime: day.endTime }) };
  return { shift: toAttendanceShift(shift), code: shift.code, isWeekOff: false, source: day?.source || 'default' };
}
