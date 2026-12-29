import React from 'react';
import { NotificationBellButton } from '../../../../components/NotificationBellDrawer.jsx';
import { useNavigate } from 'react-router-dom';
import { useStore } from '../../context/StoreContext';
import { resolveNotificationRoute } from '../../../../services/notificationsService.js';

export function NotificationsMenu() {
  const routerNavigate = useNavigate();
  const { hasPermission, isAuthenticated } = useStore();

  const handleOpenNotification = (notification) => {
    if (!isAuthenticated) return;
    const path = resolveNotificationRoute(notification, 'IT_ADMIN');
    const pageId = path.replace(/^\/it-admin\/?/, '').split('?')[0] || 'dashboard';
    const permByPage = {
      accounts: 'User Profiles',
      access: 'Security',
      inventory: 'Assets',
      allocate: 'Assets',
      desk: 'Helpdesk',
      licences: 'Software',
      events: 'Security',
      reports: 'Reports',
    };
    const requiredPerm = permByPage[pageId];
    if (!requiredPerm || hasPermission(requiredPerm, 'read')) {
      routerNavigate(path);
    } else {
      routerNavigate('/it-admin/dashboard');
    }
  };

  return (
    <NotificationBellButton
      iconSize={16}
      onOpenNotification={handleOpenNotification}
    />
  );
}

export default NotificationsMenu;
