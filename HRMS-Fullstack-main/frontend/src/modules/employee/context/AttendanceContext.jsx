// src/context/AttendanceContext.jsx
// Manages live attendance state, punch operations, multi-tab sync, and real-time net/gross tick calculations.

import React, { createContext, useContext, useState, useEffect, useCallback, useMemo } from 'react';
import { useAuth } from '../../../auth/AuthContext.jsx';
import { subscribeLiveSync } from '../../../services/liveSync.js';
import { attendanceService } from '../services/attendanceService.js';
import { evaluateDay, timeToMinutes } from '../utils/attendanceEngine.js';
import { ATTENDANCE_RULES } from '../config/attendanceRules.js';

const AttendanceContext = createContext(null);

export function AttendanceProvider({ children }) {
  const { user } = useAuth();
  const authEmployeeId = user?.employeeId || user?.employee_id || null;
  const [todayData, setTodayData] = useState(null);
  const [loading, setLoading] = useState(true);
  const [nowDate, setNowDate] = useState(() => new Date());

  // Helper: getNow() ensuring simulated time or actual device time
  const getNow = useCallback(() => {
    return new Date();
  }, []);

  // Tick every 1000ms for live timer and net calculations
  useEffect(() => {
    const timer = setInterval(() => {
      setNowDate(new Date());
    }, 1000);
    return () => clearInterval(timer);
  }, []);

  // Load initial / switched-user today record
  const refreshToday = useCallback(async () => {
    if (!authEmployeeId) {
      setTodayData(null);
      setLoading(false);
      return;
    }
    try {
      const data = await attendanceService.getToday();
      setTodayData(data);
    } catch (error) {
      setTodayData(null);
      console.error('Failed to load attendance from backend:', error);
    } finally {
      setLoading(false);
    }
  }, [authEmployeeId]);

  useEffect(() => {
    let cancelled = false;
    setTodayData(null);
    setLoading(true);
    if (!authEmployeeId) {
      setLoading(false);
      return () => {
        cancelled = true;
      };
    }
    attendanceService.getToday().then((data) => {
      if (!cancelled) {
        setTodayData(data);
        setLoading(false);
      }
    }).catch((error) => {
      if (!cancelled) {
        setTodayData(null);
        setLoading(false);
        console.error('Failed to load attendance from backend:', error);
      }
    });
    return () => {
      cancelled = true;
    };
  }, [authEmployeeId]);

  // Sync across browser tabs and server updates for the authenticated employee
  useEffect(() => {
    const handleStorage = (e) => {
      const activeKey = attendanceService.getTodayStorageKey?.();
      if (activeKey && e.key === activeKey) {
        try {
          if (e.newValue) {
            setTodayData(JSON.parse(e.newValue));
          } else {
            refreshToday();
          }
        } catch (err) {
          console.error('Storage sync error:', err);
        }
      }
    };
    const unsubLive = subscribeLiveSync(['attendance', 'shifts', 'holidays', 'state'], refreshToday);
    window.addEventListener('storage', handleStorage);
    return () => {
      unsubLive();
      window.removeEventListener('storage', handleStorage);
    };
  }, [refreshToday]);

  // Late marks earlier this month decide whether another one goes over the monthly allowance.
  const [lateMarks, setLateMarks] = useState(0);
  const todayDate = todayData?.date;
  useEffect(() => {
    if (!todayDate) return undefined;
    let cancelled = false;
    attendanceService.getHistory().then((days) => {
      if (cancelled) return;
      setLateMarks((days || []).filter((day) =>
        String(day.date).startsWith(todayDate.slice(0, 7)) &&
        day.date !== todayDate &&
        evaluateDay(day, ATTENDANCE_RULES).flags?.includes('LATE')).length);
    }).catch(() => {});
    return () => { cancelled = true; };
  }, [todayDate, authEmployeeId]);

  // Live evaluation of today's attendance
  const evaluation = useMemo(() => {
    if (!todayData) {
      return {
        status: 'absent',
        label: 'Not Checked In',
        statusColor: 'bad',
        netMinutes: 0,
        grossMinutes: 0,
        breakMinutes: 0,
        recordedBreakMinutes: 0,
        netSeconds: 0,
        grossSeconds: 0,
        breakSeconds: 0,
        recordedBreakSeconds: 0,
        flags: ['NO_PUNCH']
      };
    }

    const currentMin = nowDate.getHours() * 60 + nowDate.getMinutes();
    const currentSec = currentMin * 60 + nowDate.getSeconds();
    return evaluateDay(todayData, ATTENDANCE_RULES, {
      nowMinutes: currentMin,
      nowSeconds: currentSec,
      currentMonthLateCount: lateMarks,
    });
  }, [todayData, nowDate, lateMarks]);

  // Active break detection
  const activeBreak = useMemo(() => {
    if (!todayData?.breaks?.length) return null;
    const last = todayData.breaks[todayData.breaks.length - 1];
    return last && !last.end ? last : null;
  }, [todayData]);

  // Action methods with validation + instant clock sync so transitions never lag a tick
  const punchIn = useCallback(async (mode = 'Office', note = '', location = null) => {
    const res = await attendanceService.punchIn(mode, note, location);
    setNowDate(new Date());
    setTodayData(res);
    return res;
  }, []);

  const punchOut = useCallback(async (location = null, earlyReason = '') => {
    const res = await attendanceService.punchOut(location, earlyReason);
    setNowDate(new Date());
    setTodayData(res);
    return res;
  }, []);

  const startBreak = useCallback(async (type = 'Lunch') => {
    const res = await attendanceService.startBreak(type);
    setNowDate(new Date());
    setTodayData(res);
    return res;
  }, []);

  const endBreak = useCallback(async () => {
    const res = await attendanceService.endBreak();
    setNowDate(new Date());
    setTodayData(res);
    return res;
  }, []);

  const setWorkMode = useCallback(async (mode, note = '') => {
    const res = await attendanceService.setWorkMode(mode, note);
    setTodayData(res);
    return res;
  }, []);

  const updateTodayLocation = useCallback(async (location) => {
    const res = await attendanceService.updateTodayLocation(location);
    setTodayData(res);
    return res;
  }, []);

  return (
    <AttendanceContext.Provider
      value={{
        todayData,
        loading,
        nowDate,
        getNow,
        evaluation,
        activeBreak,
        punchIn,
        punchOut,
        startBreak,
        endBreak,
        setWorkMode,
        updateTodayLocation,
        refreshToday
      }}
    >
      {children}
    </AttendanceContext.Provider>
  );
}

export function useAttendance() {
  const ctx = useContext(AttendanceContext);
  if (!ctx) throw new Error('useAttendance must be used within AttendanceProvider');
  return ctx;
}

export default AttendanceContext;

