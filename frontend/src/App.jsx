// src/App.jsx
import React from 'react';
import { BrowserRouter, Routes, Route, Navigate } from 'react-router-dom';
import { ToastProvider } from './context/ToastContext.jsx';
import { ThemeProvider } from './context/ThemeContext.jsx';
import { AuthProvider, FACE_ENABLED, useAuth } from './auth/AuthContext.jsx';
import { RoleGuard } from './auth/RoleGuard.jsx';
import DashboardChatbot from './components/chatbot/DashboardChatbot.jsx';
import { ErrorBoundary } from './components/ErrorBoundary.jsx';
import { DialogProvider } from './components/AppDialog.jsx';
import { getHomeRouteForRoles } from './auth/roles.js';
import { Layout } from './modules/auth/components/layout/Layout.jsx';

import { Login } from './modules/auth/pages/Login.jsx';
import { Careers } from './pages/Careers.jsx';
import { CandidateUploadPortal } from './modules/hr/pages/CandidateUploadPortal.jsx';
import { FaceEnrollment } from './modules/auth/pages/FaceEnrollment.jsx';
import { AdminDashboard } from './modules/auth/pages/AdminDashboard.jsx';

const ManagerModuleRoutes = React.lazy(() => import('./modules/manager/ManagerModuleRoutes.jsx'));
const TeamLeadModuleRoutes = React.lazy(() => import('./modules/team-lead/TeamLeadModuleRoutes.jsx'));
const EmployeeModuleRoutes = React.lazy(() => import('./modules/employee/EmployeeModuleRoutes.jsx'));
const HrModuleRoutes = React.lazy(() => import('./modules/hr/HrModuleRoutes.jsx'));
const ItAdminModuleRoutes = React.lazy(() => import('./modules/it-admin/ItAdminModuleRoutes.jsx'));
const SuperAdminModuleRoutes = React.lazy(() => import('./modules/super-admin/SuperAdminModuleRoutes.jsx'));
const AdminModuleRoutes = React.lazy(() => import('./modules/admin/AdminModuleRoutes.jsx'));

function RootRedirect() {
  const { user, loading, isAuthenticated } = useAuth();

  if (loading) {
    return (
      <div className="min-h-screen flex items-center justify-center text-muted">
        <div className="flex flex-col items-center gap-3">
          <div className="w-8 h-8 border-2 border-accent border-t-transparent rounded-full animate-spin" />
          <span className="text-xs font-semibold">Verifying secure session...</span>
        </div>
      </div>
    );
  }

  if (!isAuthenticated || !user) {
    return <Navigate to="/login" replace />;
  }

  return <Navigate to={getHomeRouteForRoles(user.roles)} replace />;
}

function ModuleLoadingScreen() {
  return (
    <div className="min-h-screen flex items-center justify-center text-muted">
      <div className="flex flex-col items-center gap-3">
        <div className="w-8 h-8 border-2 border-accent border-t-transparent rounded-full animate-spin" />
        <span className="text-xs font-semibold">Loading dashboard…</span>
      </div>
    </div>
  );
}

export function App() {
  return (
    <ErrorBoundary label="Application">
    <DialogProvider>
    <BrowserRouter>
      <ToastProvider>
        <AuthProvider>
          <ThemeProvider>
            <Routes>
            {/* Public Entry & Onboarding Routes */}
            <Route path="/login" element={<Login />} />
            <Route path="/careers" element={<Careers />} />
            <Route path="/onboarding/upload" element={<CandidateUploadPortal />} />

            {/* Face pages exist only when face login is switched on for this build */}
            {FACE_ENABLED && (
              <Route
                path="/enroll"
                element={
                  <RoleGuard skipEnrollmentCheck>
                    <Layout title="Face Enrollment">
                      <FaceEnrollment />
                    </Layout>
                  </RoleGuard>
                }
              />
            )}
            {FACE_ENABLED && (
              <Route
                path="/hr/face-audit"
                element={
                  <RoleGuard allowedRoles={['ADMIN', 'HR', 'MANAGER']}>
                    <Layout title="HR Face Login Audit">
                      <AdminDashboard />
                    </Layout>
                  </RoleGuard>
                }
              />
            )}

            {/* Role-Specific Dashboard Routes (per-route Suspense prevents Login from staying painted under v7 startTransition) */}
            <Route
              path="/super-admin/*"
              element={
                <RoleGuard allowedRoles={['SUPER_ADMIN']}>
                  <ErrorBoundary label="Super Admin Portal">
                    <React.Suspense fallback={<ModuleLoadingScreen />}>
                      <SuperAdminModuleRoutes />
                    </React.Suspense>
                  </ErrorBoundary>
                </RoleGuard>
              }
            />
            <Route
              path="/admin/*"
              element={
                <RoleGuard allowedRoles={['ADMIN']}>
                  <ErrorBoundary label="Admin Portal">
                    <React.Suspense fallback={<ModuleLoadingScreen />}>
                      <AdminModuleRoutes />
                    </React.Suspense>
                  </ErrorBoundary>
                </RoleGuard>
              }
            />
            <Route
              path="/it-admin/*"
              element={
                <RoleGuard allowedRoles={['IT_ADMIN']}>
                  <ErrorBoundary label="IT Admin Portal">
                    <React.Suspense fallback={<ModuleLoadingScreen />}>
                      <ItAdminModuleRoutes />
                    </React.Suspense>
                  </ErrorBoundary>
                </RoleGuard>
              }
            />
            <Route
              path="/hr/*"
              element={
                <RoleGuard allowedRoles={['HR', 'ADMIN']}>
                  <React.Suspense fallback={<ModuleLoadingScreen />}>
                    <HrModuleRoutes />
                  </React.Suspense>
                </RoleGuard>
              }
            />
            <Route
              path="/manager/*"
              element={
                <RoleGuard allowedRoles={['MANAGER']}>
                  <React.Suspense fallback={<ModuleLoadingScreen />}>
                    <ManagerModuleRoutes />
                  </React.Suspense>
                </RoleGuard>
              }
            />
            <Route
              path="/team-lead/*"
              element={
                <RoleGuard allowedRoles={['TEAM_LEAD']}>
                  <React.Suspense fallback={<ModuleLoadingScreen />}>
                    <TeamLeadModuleRoutes />
                  </React.Suspense>
                </RoleGuard>
              }
            />
            <Route
              path="/employee/*"
              element={
                <RoleGuard allowedRoles={['EMPLOYEE']}>
                  <ErrorBoundary label="Employee Portal">
                    <React.Suspense fallback={<ModuleLoadingScreen />}>
                      <EmployeeModuleRoutes />
                    </React.Suspense>
                  </ErrorBoundary>
                </RoleGuard>
              }
            />

            {/* Root & Fallback Redirect */}
            <Route path="/" element={<RootRedirect />} />
            <Route path="*" element={<RootRedirect />} />
          </Routes>
          <DashboardChatbot />
          </ThemeProvider>
        </AuthProvider>
      </ToastProvider>
    </BrowserRouter>
    </DialogProvider>
    </ErrorBoundary>
  );
}

export default App;
