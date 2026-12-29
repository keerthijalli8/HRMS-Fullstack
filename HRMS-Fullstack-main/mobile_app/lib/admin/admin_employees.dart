import 'package:flutter/material.dart';

import '../core/hrms_api.dart';
import '../core/ui.dart';
import '../theme/zoho_theme.dart';
import 'admin_data.dart';

class EmployeeDirectoryTab extends StatefulWidget {
  final AdminSnapshot snap;
  final Future<void> Function() reload;
  const EmployeeDirectoryTab({super.key, required this.snap, required this.reload});
  @override
  State<EmployeeDirectoryTab> createState() => _EmployeeDirectoryTabState();
}

class _EmployeeDirectoryTabState extends State<EmployeeDirectoryTab> {
  String _query = '';
  Presence? _filter;

  @override
  Widget build(BuildContext context) {
    final q = _query.toLowerCase();
    final rows = widget.snap.employees.where((e) {
      if (_filter != null && e.presence != _filter) return false;
      if (q.isEmpty) return true;
      return '${e.name} ${e.id} ${e.department} ${e.designation} ${e.email}'.toLowerCase().contains(q);
    }).toList();
    return RefreshIndicator(
      onRefresh: widget.reload,
      child: ListView(padding: const EdgeInsets.all(16), children: [
        PageHeader('Employees', subtitle: '${widget.snap.employees.length} in your company'),
        TextField(
          decoration: const InputDecoration(prefixIcon: Icon(Icons.search), hintText: 'Search name, ID, department'),
          onChanged: (v) => setState(() => _query = v),
        ),
        const SizedBox(height: 10),
        SingleChildScrollView(
          scrollDirection: Axis.horizontal,
          child: Row(children: [
            ChoiceChip(label: const Text('All'), selected: _filter == null, onSelected: (_) => setState(() => _filter = null)),
            for (final p in Presence.values) ...[
              const SizedBox(width: 6),
              ChoiceChip(label: Text(p.label), selected: _filter == p, onSelected: (_) => setState(() => _filter = p)),
            ],
          ]),
        ),
        const SizedBox(height: 10),
        if (rows.isEmpty)
          const Padding(
            padding: EdgeInsets.only(top: 30),
            child: EmptyState(icon: Icons.person_search_outlined, title: 'No one found', message: 'Try a different search or filter.'),
          )
        else
          ZCard(
            padding: EdgeInsets.zero,
            child: Column(children: [
              for (final e in rows)
                ListTile(
                  leading: InitialsAvatar(e.name, radius: 20, badge: StatusDot(e.presence.color)),
                  title: Text(e.name, style: const TextStyle(fontWeight: FontWeight.w700)),
                  subtitle: Text([e.id, e.designation, e.department].where((x) => x.isNotEmpty).join(' · '),
                      maxLines: 1, overflow: TextOverflow.ellipsis),
                  trailing: e.active
                      ? Text(e.presence.label, style: TextStyle(color: e.presence.color, fontSize: 12, fontWeight: FontWeight.w700))
                      : const StatusPill('Inactive', Z.red),
                  onTap: () async {
                    await Navigator.push(context, MaterialPageRoute(builder: (_) => EmployeeDetailPage(employeeId: e.id)));
                    widget.reload();
                  },
                ),
            ]),
          ),
      ]),
    );
  }
}

class _Detail {
  final Map<String, dynamic> employee;
  final List<Map<String, dynamic>> attendance;
  final Map<String, dynamic> balances;
  final List<Map<String, dynamic>> restrictions;
  const _Detail(this.employee, this.attendance, this.balances, this.restrictions);

  EmployeeRow get row => EmployeeRow(employee, null, null);
  Map<String, dynamic>? get activeSuspension {
    for (final r in restrictions) {
      if (s(r['type']).toUpperCase() == 'SUSPENSION' &&
          const {'ACTIVE', 'SCHEDULED'}.contains(s(r['computed_status']).toUpperCase())) {
        return r;
      }
    }
    return null;
  }
}

/// One employee: profile, attendance, leave balance and app access controls.
class EmployeeDetailPage extends StatelessWidget {
  final String employeeId;
  const EmployeeDetailPage({super.key, required this.employeeId});

  Future<_Detail> _load() async {
    final id = Uri.encodeComponent(employeeId);
    final now = DateTime.now();
    final results = await Future.wait<dynamic>([
      HrmsApi.object('/v1/employees/$id'),
      HrmsApi.list('/v1/attendance',
          query: {'employeeId': employeeId, 'fromDate': isoDate(now.subtract(const Duration(days: 14))), 'toDate': isoDate(now)}),
      HrmsApi.object('/v1/leaves/balances', query: {'employeeId': employeeId}).catchError((_) => <String, dynamic>{}),
      HrmsApi.list('/admin/employees/$id/restrictions').catchError((_) => <Map<String, dynamic>>[]),
    ]);
    final attendance = (results[1] as List<Map<String, dynamic>>).where((a) => s(a['employeeId']) == employeeId).toList()
      ..sort((a, b) => s(b['workDate']).compareTo(s(a['workDate'])));
    return _Detail(results[0] as Map<String, dynamic>, attendance, results[2] as Map<String, dynamic>,
        results[3] as List<Map<String, dynamic>>);
  }

  @override
  Widget build(BuildContext context) {
    return Scaffold(
      appBar: AppBar(title: const Text('Employee')),
      body: Loader<_Detail>(
        load: _load,
        builder: (context, d, reload) {
          final e = d.row;
          final isMe = e.id == HrmsApi.user?.employeeId;
          final suspension = d.activeSuspension;
          return RefreshIndicator(
            onRefresh: reload,
            child: ListView(padding: const EdgeInsets.all(16), children: [
              ZCard(
                child: Row(children: [
                  InitialsAvatar(e.name, radius: 28),
                  const SizedBox(width: 14),
                  Expanded(
                    child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
                      Text(e.name, style: const TextStyle(fontSize: 18, fontWeight: FontWeight.w800)),
                      Text([e.designation, e.department].where((x) => x.isNotEmpty).join(' · '),
                          style: const TextStyle(color: Z.textMuted)),
                      const SizedBox(height: 6),
                      Wrap(spacing: 6, children: [
                        StatusPill(e.roleLabel, Z.primary, dot: false),
                        if (!e.active) const StatusPill('Inactive', Z.red),
                        if (suspension != null) const StatusPill('Suspended', Z.red),
                      ]),
                    ]),
                  ),
                ]),
              ),
              ZCard(
                child: Column(children: [
                  InfoRow(Icons.badge_outlined, 'Employee ID', e.id),
                  InfoRow(Icons.mail_outline, 'Work email', e.email),
                  InfoRow(Icons.phone_outlined, 'Phone', e.phone.isEmpty ? 'Not added' : e.phone),
                  if (s(d.employee['joining_date'] ?? d.employee['joiningDate']).isNotEmpty)
                    InfoRow(Icons.event_outlined, 'Joined', fmtDate(d.employee['joining_date'] ?? d.employee['joiningDate'])),
                ]),
              ),
              if (d.balances.isNotEmpty) ...[
                const SectionHeader('Leave balance'),
                ZCard(
                  child: Row(children: [
                    for (final b in const [('casual', 'Casual', Z.primary), ('sick', 'Sick', Z.orange), ('earned', 'Earned', Z.green)]) ...[
                      BalanceTile(b.$2, n((d.balances[b.$1] as Map?)?['available']), n((d.balances[b.$1] as Map?)?['total']), b.$3),
                      if (b.$1 != 'earned') const SizedBox(width: 8),
                    ],
                  ]),
                ),
              ],
              const SectionHeader('Last 14 days'),
              if (d.attendance.isEmpty)
                const ZCard(child: Text('No attendance in the last 14 days.', style: TextStyle(color: Z.textMuted)))
              else
                ZCard(
                  padding: EdgeInsets.zero,
                  child: Column(children: [
                    for (final a in d.attendance)
                      ListTile(
                        dense: true,
                        title: Text(fmtDate(a['workDate']), style: const TextStyle(fontWeight: FontWeight.w700)),
                        subtitle: Text('${s(a['checkIn'], '--')} → ${s(a['checkOut'], '--')} · ${s(a['workMode'], 'Office')}'),
                        trailing: StatusPill(s(a['status'], 'Present'), statusColor(s(a['status'], 'Present'))),
                      ),
                  ]),
                ),
              if (!isMe) ...[
                const SectionHeader('App access'),
                ZCard(
                  padding: EdgeInsets.zero,
                  child: Column(children: [
                    for (final m in employeeModules)
                      SwitchListTile(
                        secondary: Icon(m.icon),
                        title: Text(m.label),
                        value: e.modules.contains(m.key),
                        onChanged: (on) async {
                          final modules = Set<String>.from(e.modules);
                          on ? modules.add(m.key) : modules.remove(m.key);
                          final access = Map<String, dynamic>.from(
                              e.profile['appAccess'] is Map ? e.profile['appAccess'] as Map : const {});
                          access['modules'] = modules.toList()..sort();
                          await runAction(
                            context,
                            () => HrmsApi.patch('/v1/employees/${Uri.encodeComponent(e.id)}', {
                              'profile': {'appAccess': access},
                            }),
                            success: '${m.label} ${on ? 'turned on' : 'turned off'} for ${e.name}.',
                          );
                        },
                      ),
                  ]),
                ),
                const SectionHeader('Account'),
                ZCard(
                  padding: EdgeInsets.zero,
                  child: Column(children: [
                    ListTile(
                      leading: const Icon(Icons.manage_accounts_outlined),
                      title: const Text('Role'),
                      subtitle: Text(e.roleLabel),
                      trailing: const Icon(Icons.chevron_right),
                      onTap: () => _changeRole(context, e),
                    ),
                    if (suspension == null)
                      ListTile(
                        leading: const Icon(Icons.block_rounded, color: Z.red),
                        title: const Text('Suspend check-in'),
                        subtitle: const Text('Blocks attendance for a period (same as the dashboard)'),
                        onTap: () => _suspend(context, e),
                      )
                    else
                      ListTile(
                        leading: const Icon(Icons.lock_open_rounded, color: Z.green),
                        title: const Text('End suspension'),
                        subtitle: Text('${fmtDate(suspension['start_date'])} – ${fmtDate(suspension['end_date'])} · ${s(suspension['reason'])}'),
                        onTap: () async {
                          if (!await confirm(context, 'End suspension?', '${e.name} will be able to check in again.', action: 'End')) {
                            return;
                          }
                          if (!context.mounted) return;
                          await runAction(context, () => HrmsApi.post('/admin/restrictions/${suspension['id']}/revoke', const {}),
                              success: 'Suspension ended.');
                        },
                      ),
                    ListTile(
                      leading: const Icon(Icons.logout_rounded, color: Z.orange),
                      title: const Text('Sign out of all devices'),
                      subtitle: const Text('Ends every open session on the app and the web'),
                      onTap: () async {
                        if (!await confirm(context, 'Sign out everywhere?',
                            '${e.name} will be signed out of the app and the web portal.', action: 'Sign out', danger: true)) {
                          return;
                        }
                        if (!context.mounted) return;
                        await runAction(
                            context, () => HrmsApi.post('/v1/employees/${Uri.encodeComponent(e.id)}/sign-out-everywhere'),
                            success: '${e.name} was signed out everywhere.');
                      },
                    ),
                  ]),
                ),
              ],
            ]),
          );
        },
      ),
    );
  }

  Future<void> _changeRole(BuildContext context, EmployeeRow e) async {
    final role = await showModalBottomSheet<String>(
      context: context,
      builder: (ctx) => SafeArea(
        child: Column(mainAxisSize: MainAxisSize.min, children: [
          const Padding(
            padding: EdgeInsets.all(16),
            child: Text('Change role', style: TextStyle(fontSize: 17, fontWeight: FontWeight.w800)),
          ),
          for (final r in assignableRoles.entries)
            ListTile(
              title: Text(r.value),
              trailing: roleLabelOf(e.role) == r.value ? const Icon(Icons.check, color: Z.primary) : null,
              onTap: () => Navigator.pop(ctx, r.key),
            ),
        ]),
      ),
    );
    if (role == null || roleLabelOf(role) == e.roleLabel || !context.mounted) return;
    await runAction(context, () => HrmsApi.patch('/v1/employees/${Uri.encodeComponent(e.id)}', {'role': role}),
        success: '${e.name} is now ${assignableRoles[role]}.');
  }

  Future<void> _suspend(BuildContext context, EmployeeRow e) async {
    DateTimeRange range = DateTimeRange(start: DateTime.now(), end: DateTime.now().add(const Duration(days: 2)));
    final reason = TextEditingController();
    final ok = await showDialog<bool>(
      context: context,
      builder: (ctx) => StatefulBuilder(
        builder: (ctx, setLocal) => AlertDialog(
          title: Text('Suspend ${e.name}'),
          content: Column(mainAxisSize: MainAxisSize.min, children: [
            OutlinedButton.icon(
              icon: const Icon(Icons.date_range_outlined),
              label: Text(dateRange(isoDate(range.start), isoDate(range.end))),
              onPressed: () async {
                final r = await showDateRangePicker(
                  context: ctx,
                  firstDate: DateTime.now(),
                  lastDate: DateTime.now().add(const Duration(days: 365)),
                  initialDateRange: range,
                );
                if (r != null) setLocal(() => range = r);
              },
            ),
            const SizedBox(height: 10),
            TextField(
              controller: reason,
              maxLines: 2,
              onChanged: (_) => setLocal(() {}),
              decoration: const InputDecoration(labelText: 'Reason (at least 10 characters)'),
            ),
          ]),
          actions: [
            TextButton(onPressed: () => Navigator.pop(ctx, false), child: const Text('Cancel')),
            FilledButton(
              style: FilledButton.styleFrom(backgroundColor: Z.red),
              onPressed: reason.text.trim().length < 10 ? null : () => Navigator.pop(ctx, true),
              child: const Text('Suspend'),
            ),
          ],
        ),
      ),
    );
    if (ok != true || !context.mounted) return;
    await runAction(
      context,
      () => HrmsApi.post('/admin/employees/${Uri.encodeComponent(e.id)}/suspend', {
        'start_date': isoDate(range.start),
        'end_date': isoDate(range.end),
        'reason': reason.text.trim(),
        'is_paid': false,
      }),
      success: '${e.name} is suspended.',
    );
  }
}
