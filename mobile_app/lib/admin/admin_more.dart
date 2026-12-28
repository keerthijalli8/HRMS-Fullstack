import 'package:flutter/material.dart';

import '../core/hrms_api.dart';
import '../core/ui.dart';
import '../employee/more_pages.dart';
import '../employee/profile_page.dart';
import '../theme/zoho_theme.dart';

class AdminMoreTab extends StatelessWidget {
  const AdminMoreTab({super.key});

  @override
  Widget build(BuildContext context) {
    void open(Widget page) => Navigator.push(context, MaterialPageRoute(builder: (_) => page));
    return ListView(padding: const EdgeInsets.all(16), children: [
      const PageHeader('More'),
      ZCard(
        padding: EdgeInsets.zero,
        child: Column(children: [
          ListTile(
            leading: IconTile(Icons.campaign_outlined, Z.primary, size: 36),
            title: const Text('Announcements'),
            trailing: const Icon(Icons.chevron_right),
            onTap: () => open(const AnnouncementsPage()),
          ),
          ListTile(
            leading: IconTile(Icons.history_rounded, Z.purple, size: 36),
            title: const Text('Audit log'),
            trailing: const Icon(Icons.chevron_right),
            onTap: () => open(const AuditLogPage()),
          ),
          ListTile(
            leading: IconTile(Icons.celebration_outlined, Z.orange, size: 36),
            title: const Text('Holidays'),
            trailing: const Icon(Icons.chevron_right),
            onTap: () => open(const HolidaysPage()),
          ),
          ListTile(
            leading: IconTile(Icons.notifications_none_rounded, Z.teal, size: 36),
            title: const Text('Notifications'),
            trailing: const Icon(Icons.chevron_right),
            onTap: () => open(const NotificationsPage()),
          ),
          ListTile(
            leading: IconTile(Icons.person_outline, Z.green, size: 36),
            title: const Text('My profile'),
            trailing: const Icon(Icons.chevron_right),
            onTap: () => open(const ProfilePage()),
          ),
          ListTile(
            leading: IconTile(Icons.logout_rounded, Z.red, size: 36),
            title: const Text('Sign out', style: TextStyle(color: Z.red, fontWeight: FontWeight.w700)),
            onTap: () => signOut(context),
          ),
        ]),
      ),
      const SizedBox(height: 6),
      const Text(
        'Payroll, recruitment, settings and the other admin modules are on the web dashboard.',
        textAlign: TextAlign.center,
        style: TextStyle(color: Z.textMuted, fontSize: 12.5),
      ),
    ]);
  }
}

class AnnouncementsPage extends StatelessWidget {
  const AnnouncementsPage({super.key});

  @override
  Widget build(BuildContext context) {
    return Scaffold(
      appBar: AppBar(title: const Text('Announcements')),
      floatingActionButton: FloatingActionButton.extended(
        onPressed: () => _post(context),
        icon: const Icon(Icons.add),
        label: const Text('New'),
      ),
      body: Loader<List<Map<String, dynamic>>>(
        load: () => HrmsApi.list('/v1/announcements'),
        builder: (context, rows, reload) => RefreshIndicator(
          onRefresh: reload,
          child: rows.isEmpty
              ? ListView(children: const [
                  SizedBox(height: 80),
                  EmptyState(icon: Icons.campaign_outlined, title: 'No announcements', message: 'Post one and every employee will see it.'),
                ])
              : ListView(padding: const EdgeInsets.fromLTRB(16, 16, 16, 90), children: [
                  for (final a in rows)
                    ZCard(
                      child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
                        Row(children: [
                          Expanded(child: Text(s(a['title']), style: const TextStyle(fontWeight: FontWeight.w800))),
                          StatusPill(s(a['status'], 'Published'), statusColor(s(a['status'], 'Published'))),
                        ]),
                        const SizedBox(height: 4),
                        Text(s(a['message'])),
                        const SizedBox(height: 4),
                        Text('${s(a['audience'], 'All')} · ${s(a['priority'], 'Normal')} · ${fmtDateTime(a['createdAt'])}',
                            style: const TextStyle(color: Z.textFaint, fontSize: 11.5)),
                      ]),
                    ),
                ]),
        ),
      ),
    );
  }

  Future<void> _post(BuildContext context) async {
    final title = TextEditingController();
    final message = TextEditingController();
    var priority = 'Normal';
    final ok = await showDialog<bool>(
      context: context,
      builder: (ctx) => StatefulBuilder(
        builder: (ctx, setLocal) => AlertDialog(
          title: const Text('New announcement'),
          content: Column(mainAxisSize: MainAxisSize.min, children: [
            TextField(controller: title, onChanged: (_) => setLocal(() {}), decoration: const InputDecoration(labelText: 'Title')),
            const SizedBox(height: 10),
            TextField(
              controller: message,
              maxLines: 3,
              onChanged: (_) => setLocal(() {}),
              decoration: const InputDecoration(labelText: 'Message'),
            ),
            const SizedBox(height: 10),
            DropdownButtonFormField<String>(
              initialValue: priority,
              decoration: const InputDecoration(labelText: 'Priority'),
              items: const ['Normal', 'High'].map((e) => DropdownMenuItem(value: e, child: Text(e))).toList(),
              onChanged: (v) => priority = v ?? priority,
            ),
          ]),
          actions: [
            TextButton(onPressed: () => Navigator.pop(ctx, false), child: const Text('Cancel')),
            FilledButton(
              onPressed: title.text.trim().isEmpty || message.text.trim().isEmpty ? null : () => Navigator.pop(ctx, true),
              child: const Text('Publish'),
            ),
          ],
        ),
      ),
    );
    if (ok != true || !context.mounted) return;
    await runAction(
      context,
      () => HrmsApi.post('/v1/announcements', {
        'title': title.text.trim(),
        'message': message.text.trim(),
        'audience': 'ALL',
        'priority': priority,
        'status': 'Published',
      }),
      success: 'Announcement published to all employees.',
    );
  }
}

class AuditLogPage extends StatelessWidget {
  const AuditLogPage({super.key});
  @override
  Widget build(BuildContext context) {
    return Scaffold(
      appBar: AppBar(title: const Text('Audit log')),
      body: Loader<List<Map<String, dynamic>>>(
        load: () async => (await HrmsApi.list('/v1/audit-logs/organization'))
            .where((a) => s(a['category']).toLowerCase() != 'navigation')
            .toList(),
        builder: (context, rows, reload) => rows.isEmpty
            ? const EmptyState(icon: Icons.history_rounded, title: 'No activity yet', message: 'Changes made in your company appear here.')
            : ListView.separated(
                padding: const EdgeInsets.all(12),
                itemCount: rows.length,
                separatorBuilder: (_, __) => const Divider(height: 1),
                itemBuilder: (context, i) {
                  final a = rows[i];
                  return ListTile(
                    dense: true,
                    title: Text(s(a['summary'], s(a['action'])), style: const TextStyle(fontWeight: FontWeight.w600)),
                    subtitle: Text('${s(a['actor'])} · ${s(a['module'])} · ${fmtDateTime(a['timestamp'])}'),
                  );
                },
              ),
      ),
    );
  }
}
