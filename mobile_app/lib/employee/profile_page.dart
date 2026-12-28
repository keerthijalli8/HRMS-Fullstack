import 'package:flutter/material.dart';

import '../auth/login_page.dart';
import '../core/hrms_api.dart';
import '../core/ui.dart';
import '../theme/zoho_theme.dart';
import 'more_pages.dart';

Future<void> signOut(BuildContext context, {String? notice}) async {
  await HrmsApi.logout();
  if (!context.mounted) return;
  Navigator.of(context).pushAndRemoveUntil(
    MaterialPageRoute(builder: (_) => LoginPage(notice: notice)),
    (route) => false,
  );
}

/// The signed-in person's own profile (same record the dashboards show).
class ProfilePage extends StatelessWidget {
  const ProfilePage({super.key});

  @override
  Widget build(BuildContext context) {
    return Scaffold(
      appBar: AppBar(title: const Text('My profile')),
      body: Loader<SessionUser>(
        load: HrmsApi.loadProfile,
        live: false,
        builder: (context, u, reload) => ListView(padding: const EdgeInsets.all(16), children: [
          ZCard(
            child: Row(children: [
              InitialsAvatar(u.name, radius: 30),
              const SizedBox(width: 14),
              Expanded(
                child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
                  Text(u.name, style: const TextStyle(fontSize: 19, fontWeight: FontWeight.w800)),
                  Text([u.designation, u.department].where((e) => e.isNotEmpty).join(' · '),
                      style: const TextStyle(color: Z.textMuted)),
                  const SizedBox(height: 6),
                  StatusPill(u.roleLabel, Z.primary, dot: false),
                ]),
              ),
            ]),
          ),
          ZCard(
            child: Column(children: [
              InfoRow(Icons.badge_outlined, 'Employee ID', u.employeeId),
              InfoRow(Icons.mail_outline, 'Work email', u.email),
              InfoRow(Icons.phone_outlined, 'Phone', u.phone.isEmpty ? 'Not added' : u.phone),
              if (u.companyName.isNotEmpty) InfoRow(Icons.apartment_outlined, 'Company', u.companyName),
              if (u.joiningDate.isNotEmpty) InfoRow(Icons.event_outlined, 'Joined', fmtDate(u.joiningDate)),
            ]),
          ),
          ZCard(
            padding: EdgeInsets.zero,
            child: Column(children: [
              ListTile(
                leading: const Icon(Icons.edit_outlined),
                title: const Text('Update phone number'),
                onTap: () async {
                  final phone = await askText(context, title: 'Phone number', label: 'Phone', minLength: 6, action: 'Save');
                  if (phone == null || !context.mounted) return;
                  if (await runAction(context, () => HrmsApi.put('/v1/auth/profile', {'phone': phone}), success: 'Phone updated.')) {
                    await reload();
                  }
                },
              ),
              ListTile(
                leading: const Icon(Icons.lock_reset_outlined),
                title: const Text('Change password'),
                onTap: () => _changePassword(context),
              ),
              ListTile(
                leading: const Icon(Icons.notifications_none_rounded),
                title: const Text('Notifications'),
                onTap: () => Navigator.push(context, MaterialPageRoute(builder: (_) => const NotificationsPage())),
              ),
              ListTile(
                leading: const Icon(Icons.support_agent_outlined),
                title: const Text('Help desk'),
                onTap: () => Navigator.push(context, MaterialPageRoute(builder: (_) => const SupportPage())),
              ),
              ListTile(
                leading: const Icon(Icons.logout_rounded, color: Z.red),
                title: const Text('Sign out', style: TextStyle(color: Z.red, fontWeight: FontWeight.w700)),
                onTap: () => signOut(context),
              ),
            ]),
          ),
          const SizedBox(height: 8),
          Text('Server: ${HrmsApi.baseUrl}', textAlign: TextAlign.center, style: const TextStyle(color: Z.textFaint, fontSize: 11)),
        ]),
      ),
    );
  }

  Future<void> _changePassword(BuildContext context) async {
    final current = TextEditingController();
    final next = TextEditingController();
    final ok = await showDialog<bool>(
      context: context,
      builder: (ctx) => AlertDialog(
        title: const Text('Change password'),
        content: Column(mainAxisSize: MainAxisSize.min, children: [
          TextField(controller: current, obscureText: true, decoration: const InputDecoration(labelText: 'Current password')),
          const SizedBox(height: 10),
          TextField(
            controller: next,
            obscureText: true,
            decoration: const InputDecoration(labelText: 'New password', helperText: 'At least 8 characters'),
          ),
        ]),
        actions: [
          TextButton(onPressed: () => Navigator.pop(ctx, false), child: const Text('Cancel')),
          FilledButton(onPressed: () => Navigator.pop(ctx, true), child: const Text('Change')),
        ],
      ),
    );
    if (ok != true || !context.mounted) return;
    final changed = await runAction(
      context,
      () => HrmsApi.post('/v1/auth/change-password', {'currentPassword': current.text, 'newPassword': next.text}),
    );
    if (changed && context.mounted) {
      await signOut(context, notice: 'Password changed. Please sign in with your new password.');
    }
  }
}
