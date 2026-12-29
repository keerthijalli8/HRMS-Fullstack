import 'package:flutter/material.dart';

import '../core/hrms_api.dart';
import '../core/ui.dart';
import '../theme/zoho_theme.dart';

class NotificationsPage extends StatelessWidget {
  const NotificationsPage({super.key});

  @override
  Widget build(BuildContext context) {
    return Scaffold(
      appBar: AppBar(title: const Text('Notifications'), actions: [
        TextButton(
          onPressed: () => runAction(context, () => HrmsApi.post('/v1/notifications/read-all'), success: 'All marked as read.'),
          child: const Text('Mark all read'),
        ),
      ]),
      body: Loader<List<Map<String, dynamic>>>(
        load: () => HrmsApi.list('/v1/notifications'),
        builder: (context, rows, reload) => RefreshIndicator(
          onRefresh: reload,
          child: rows.isEmpty
              ? ListView(children: const [
                  SizedBox(height: 80),
                  EmptyState(icon: Icons.notifications_none, title: 'No notifications', message: 'You are all caught up.'),
                ])
              : ListView.separated(
                  padding: const EdgeInsets.all(12),
                  itemCount: rows.length,
                  separatorBuilder: (_, __) => const SizedBox(height: 6),
                  itemBuilder: (context, i) {
                    final x = rows[i];
                    final unread = x['isRead'] != true;
                    return ZCard(
                      margin: EdgeInsets.zero,
                      color: unread ? Z.primaryLight : Z.surface,
                      onTap: unread
                          ? () => runAction(context, () => HrmsApi.patch('/v1/notifications/${s(x['id'])}/read', {'isRead': true}))
                          : null,
                      child: Row(crossAxisAlignment: CrossAxisAlignment.start, children: [
                        IconTile(_icon(s(x['category'])), unread ? Z.primary : Z.textMuted, size: 36),
                        const SizedBox(width: 12),
                        Expanded(
                          child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
                            Text(s(x['title']), style: TextStyle(fontWeight: unread ? FontWeight.w800 : FontWeight.w600)),
                            if (s(x['message']).isNotEmpty) Text(s(x['message']), style: const TextStyle(height: 1.35)),
                            const SizedBox(height: 3),
                            Text(fmtDateTime(x['createdAt']), style: const TextStyle(color: Z.textFaint, fontSize: 11.5)),
                          ]),
                        ),
                      ]),
                    );
                  },
                ),
        ),
      ),
    );
  }

  static IconData _icon(String category) => switch (category.toLowerCase()) {
        'leave' => Icons.event_note_outlined,
        'attendance' => Icons.fingerprint,
        'payroll' => Icons.payments_outlined,
        'announcement' => Icons.campaign_outlined,
        _ => Icons.notifications_none_rounded,
      };
}

class HolidaysPage extends StatelessWidget {
  const HolidaysPage({super.key});
  @override
  Widget build(BuildContext context) {
    return Scaffold(
      appBar: AppBar(title: const Text('Holidays')),
      body: Loader<List<Map<String, dynamic>>>(
        load: () async => (await HrmsApi.list('/v1/holidays'))..sort((a, b) => s(a['holidayDate']).compareTo(s(b['holidayDate']))),
        builder: (context, rows, reload) => rows.isEmpty
            ? const EmptyState(icon: Icons.celebration_outlined, title: 'No holidays', message: 'HR has not published the holiday calendar yet.')
            : ListView(padding: const EdgeInsets.all(16), children: [
                ZCard(
                  padding: EdgeInsets.zero,
                  child: Column(children: [
                    for (final h in rows)
                      ListTile(
                        leading: IconTile(Icons.celebration_outlined,
                            s(h['holidayDate']).compareTo(isoDate(DateTime.now())) < 0 ? Z.textFaint : Z.orange, size: 36),
                        title: Text(s(h['title']), style: const TextStyle(fontWeight: FontWeight.w700)),
                        subtitle: Text([fmtDate(h['holidayDate']), s(h['category']), s(h['location'])]
                            .where((e) => e.isNotEmpty)
                            .join(' · ')),
                      ),
                  ]),
                ),
              ]),
      ),
    );
  }
}

const supportCategories = {
  'Attendance': 'Attendance',
  'Leave': 'Leave',
  'Payroll': 'Payroll',
  'Documents': 'Documents',
  'Profile change': 'Profile / shift change',
  'IT or access': 'IT or access',
  'Policy question': 'Policy question',
  'Other': 'Other',
};

/// Help desk tickets: the same tickets HR and IT see on their dashboards.
class SupportPage extends StatelessWidget {
  const SupportPage({super.key});

  Future<List<Map<String, dynamic>>> _load() async {
    final user = HrmsApi.user!;
    final rows = await HrmsApi.list('/v1/support/tickets');
    return rows.where((t) => s(t['employeeId']) == user.employeeId).toList()
      ..sort((a, b) => s(b['createdAt']).compareTo(s(a['createdAt'])));
  }

  @override
  Widget build(BuildContext context) {
    return Scaffold(
      appBar: AppBar(title: const Text('Help desk')),
      floatingActionButton: FloatingActionButton.extended(
        onPressed: () => _raise(context),
        icon: const Icon(Icons.add),
        label: const Text('New ticket'),
      ),
      body: Loader<List<Map<String, dynamic>>>(
        load: _load,
        builder: (context, rows, reload) => RefreshIndicator(
          onRefresh: reload,
          child: rows.isEmpty
              ? ListView(children: const [
                  SizedBox(height: 80),
                  EmptyState(icon: Icons.support_agent_outlined, title: 'No tickets', message: 'Raise a ticket and HR or IT will reply here.'),
                ])
              : ListView(padding: const EdgeInsets.fromLTRB(16, 16, 16, 90), children: [
                  for (final t in rows)
                    ZCard(
                      child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
                        Row(children: [
                          Expanded(child: Text(s(t['subject']), style: const TextStyle(fontWeight: FontWeight.w800))),
                          StatusPill(s(t['status'], 'Open'), statusColor(s(t['status'], 'Open'))),
                        ]),
                        const SizedBox(height: 4),
                        Text('${s(t['category'])} · ${s(t['priority'])} · ${fmtDateTime(t['createdAt'])}',
                            style: const TextStyle(color: Z.textMuted, fontSize: 12.5)),
                        const SizedBox(height: 4),
                        Text(s(t['description']), style: const TextStyle(height: 1.4)),
                        if (s(t['assignedTo']).isNotEmpty)
                          Text('Assigned to ${s(t['assignedTo'])}', style: const TextStyle(color: Z.textMuted, fontSize: 12)),
                      ]),
                    ),
                ]),
        ),
      ),
    );
  }

  Future<void> _raise(BuildContext context) async {
    final body = await showModalBottomSheet<Map<String, dynamic>>(
      context: context,
      isScrollControlled: true,
      builder: (_) => const _TicketSheet(),
    );
    if (body == null || !context.mounted) return;
    await runAction(context, () => HrmsApi.post('/v1/support/tickets', body), success: 'Ticket raised.');
  }
}

class _TicketSheet extends StatefulWidget {
  const _TicketSheet();
  @override
  State<_TicketSheet> createState() => _TicketSheetState();
}

class _TicketSheetState extends State<_TicketSheet> {
  String _category = 'Attendance';
  String _priority = 'Normal';
  final _subject = TextEditingController();
  final _description = TextEditingController();

  @override
  Widget build(BuildContext context) {
    return Padding(
      padding: EdgeInsets.fromLTRB(20, 20, 20, 20 + MediaQuery.of(context).viewInsets.bottom),
      child: Column(mainAxisSize: MainAxisSize.min, crossAxisAlignment: CrossAxisAlignment.stretch, children: [
        const Text('New help desk ticket', style: TextStyle(fontSize: 18, fontWeight: FontWeight.w800)),
        const SizedBox(height: 14),
        DropdownButtonFormField<String>(
          initialValue: _category,
          decoration: const InputDecoration(labelText: 'Category'),
          items: supportCategories.entries.map((e) => DropdownMenuItem(value: e.key, child: Text(e.value))).toList(),
          onChanged: (v) => setState(() => _category = v ?? _category),
        ),
        const SizedBox(height: 10),
        DropdownButtonFormField<String>(
          initialValue: _priority,
          decoration: const InputDecoration(labelText: 'Priority'),
          items: const ['Low', 'Normal', 'High'].map((e) => DropdownMenuItem(value: e, child: Text(e))).toList(),
          onChanged: (v) => setState(() => _priority = v ?? _priority),
        ),
        const SizedBox(height: 10),
        TextField(controller: _subject, onChanged: (_) => setState(() {}), decoration: const InputDecoration(labelText: 'Subject')),
        const SizedBox(height: 10),
        TextField(
          controller: _description,
          maxLines: 3,
          onChanged: (_) => setState(() {}),
          decoration: const InputDecoration(labelText: 'Describe the issue'),
        ),
        const SizedBox(height: 14),
        FilledButton(
          onPressed: _subject.text.trim().length < 2 || _description.text.trim().length < 2
              ? null
              : () => Navigator.pop(context, {
                    'category': _category,
                    'priority': _priority,
                    'subject': _subject.text.trim(),
                    'description': _description.text.trim(),
                  }),
          child: const Text('Submit'),
        ),
      ]),
    );
  }
}
