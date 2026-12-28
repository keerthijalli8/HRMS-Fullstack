import 'package:flutter/material.dart';

import '../core/hrms_api.dart';
import '../core/ui.dart';
import '../theme/zoho_theme.dart';
import 'more_pages.dart';

const leaveTypes = ['Casual Leave', 'Sick Leave', 'Earned Leave'];

class _LeaveData {
  final Map<String, dynamic> balances;
  final List<Map<String, dynamic>> requests;
  const _LeaveData(this.balances, this.requests);
}

class LeavePage extends StatelessWidget {
  const LeavePage({super.key});

  Future<_LeaveData> _load() async {
    final user = HrmsApi.user!;
    final results = await Future.wait<dynamic>([
      HrmsApi.object('/v1/leaves/balances'),
      HrmsApi.list('/v1/leaves', query: {'employeeId': user.employeeId}),
    ]);
    final mine = (results[1] as List<Map<String, dynamic>>).where((r) => s(r['employeeId']) == user.employeeId).toList()
      ..sort((a, b) => s(b['createdAt']).compareTo(s(a['createdAt'])));
    return _LeaveData(results[0] as Map<String, dynamic>, mine);
  }

  @override
  Widget build(BuildContext context) {
    final user = HrmsApi.user!;
    return Loader<_LeaveData>(
      load: _load,
      builder: (context, data, reload) => RefreshIndicator(
        onRefresh: reload,
        child: ListView(padding: const EdgeInsets.all(16), children: [
          PageHeader('Leave',
              subtitle: 'Balances, requests and holidays',
              trailing: FilledButton.icon(
                key: const Key('leave-apply'),
                onPressed: () => _apply(context, data.balances),
                icon: const Icon(Icons.add),
                label: const Text('Apply'),
              )),
          ZCard(
            child: Row(children: [
              for (final b in const [('casual', 'Casual', Z.primary), ('sick', 'Sick', Z.orange), ('earned', 'Earned', Z.green)]) ...[
                BalanceTile(b.$2, n((data.balances[b.$1] as Map?)?['available']), n((data.balances[b.$1] as Map?)?['total']), b.$3),
                if (b.$1 != 'earned') const SizedBox(width: 8),
              ],
            ]),
          ),
          Row(children: [
            Expanded(
              child: OutlinedButton.icon(
                onPressed: () => Navigator.push(context, MaterialPageRoute(builder: (_) => const HolidaysPage())),
                icon: const Icon(Icons.celebration_outlined),
                label: const Text('Holidays'),
              ),
            ),
            if (user.canApproveTeam) ...[
              const SizedBox(width: 10),
              Expanded(
                child: OutlinedButton.icon(
                  onPressed: () => Navigator.push(context, MaterialPageRoute(builder: (_) => const TeamLeaveApprovalsPage())),
                  icon: const Icon(Icons.fact_check_outlined),
                  label: const Text('Team approvals'),
                ),
              ),
            ],
          ]),
          const SectionHeader('My requests'),
          if (data.requests.isEmpty)
            const ZCard(child: Text('You have not applied for leave yet.', style: TextStyle(color: Z.textMuted)))
          else
            for (final r in data.requests)
              ZCard(
                child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
                  Row(children: [
                    Expanded(child: Text(s(r['leaveType']), style: const TextStyle(fontWeight: FontWeight.w800))),
                    StatusPill(s(r['status'], 'Pending'), statusColor(s(r['status'], 'Pending'))),
                  ]),
                  const SizedBox(height: 4),
                  Text('${dateRange(r['startDate'], r['endDate'])} · ${fmtDays(r['days'])}',
                      style: const TextStyle(color: Z.textMuted)),
                  if (s(r['reason']).isNotEmpty) Text(s(r['reason']), style: const TextStyle(height: 1.4)),
                  if (s(r['reviewComment']).isNotEmpty)
                    Text('Comment: ${s(r['reviewComment'])}', style: const TextStyle(color: Z.textMuted, fontSize: 12.5)),
                  if (s(r['status']) == 'Pending')
                    Align(
                      alignment: Alignment.centerRight,
                      child: TextButton(
                        onPressed: () async {
                          if (!await confirm(context, 'Withdraw request?', 'Your manager will no longer see this request.',
                              action: 'Withdraw', danger: true)) {
                            return;
                          }
                          if (!context.mounted) return;
                          await runAction(context, () => HrmsApi.post('/v1/leaves/${s(r['id'])}/withdraw'),
                              success: 'Leave request withdrawn.');
                        },
                        child: const Text('Withdraw', style: TextStyle(color: Z.red)),
                      ),
                    ),
                ]),
              ),
        ]),
      ),
    );
  }

  Future<void> _apply(BuildContext context, Map<String, dynamic> balances) async {
    final body = await showModalBottomSheet<Map<String, dynamic>>(
      context: context,
      isScrollControlled: true,
      builder: (_) => _ApplySheet(balances: balances),
    );
    if (body == null || !context.mounted) return;
    await runAction(context, () => HrmsApi.post('/v1/leaves', body), success: 'Leave request sent for approval.');
  }
}

class _ApplySheet extends StatefulWidget {
  final Map<String, dynamic> balances;
  const _ApplySheet({required this.balances});
  @override
  State<_ApplySheet> createState() => _ApplySheetState();
}

class _ApplySheetState extends State<_ApplySheet> {
  String _type = leaveTypes.first;
  DateTimeRange? _range;
  final _reason = TextEditingController();

  @override
  Widget build(BuildContext context) {
    final bucket = _type.startsWith('Sick') ? 'sick' : (_type.startsWith('Earned') ? 'earned' : 'casual');
    final available = n((widget.balances[bucket] as Map?)?['available']);
    final days = _range == null ? 0 : _range!.end.difference(_range!.start).inDays + 1;
    return Padding(
      padding: EdgeInsets.fromLTRB(20, 20, 20, 20 + MediaQuery.of(context).viewInsets.bottom),
      child: Column(mainAxisSize: MainAxisSize.min, crossAxisAlignment: CrossAxisAlignment.stretch, children: [
        const Text('Apply for leave', style: TextStyle(fontSize: 18, fontWeight: FontWeight.w800)),
        const SizedBox(height: 14),
        DropdownButtonFormField<String>(
          key: const Key('leave-type'),
          initialValue: _type,
          decoration: InputDecoration(labelText: 'Leave type', helperText: '${fmtDays(available)} available'),
          items: leaveTypes.map((e) => DropdownMenuItem(value: e, child: Text(e))).toList(),
          onChanged: (v) => setState(() => _type = v ?? _type),
        ),
        const SizedBox(height: 10),
        OutlinedButton.icon(
          key: const Key('leave-dates'),
          icon: const Icon(Icons.date_range_outlined),
          label: Text(_range == null
              ? 'Choose dates'
              : '${dateRange(isoDate(_range!.start), isoDate(_range!.end))} · ${fmtDays(days)}'),
          onPressed: () async {
            final now = DateTime.now();
            final r = await showDateRangePicker(
              context: context,
              firstDate: now.subtract(const Duration(days: 30)),
              lastDate: now.add(const Duration(days: 365)),
              initialDateRange: _range,
            );
            if (r != null) setState(() => _range = r);
          },
        ),
        if (_range != null && days > available)
          const Padding(
            padding: EdgeInsets.only(top: 6),
            child: Text('This is more than your available balance.', style: TextStyle(color: Z.orange, fontSize: 12.5)),
          ),
        const SizedBox(height: 10),
        TextField(
          key: const Key('leave-reason'),
          controller: _reason,
          maxLines: 2,
          onChanged: (_) => setState(() {}),
          decoration: const InputDecoration(labelText: 'Reason'),
        ),
        const SizedBox(height: 14),
        FilledButton(
          key: const Key('leave-submit'),
          onPressed: _range == null || _reason.text.trim().length < 2
              ? null
              : () => Navigator.pop(context, {
                    'leaveType': _type,
                    'startDate': isoDate(_range!.start),
                    'endDate': isoDate(_range!.end),
                    'reason': _reason.text.trim(),
                  }),
          child: const Text('Submit'),
        ),
      ]),
    );
  }
}

/// Pending leave of the people an HR person or Manager reviews (same list as the Manager and HR dashboards).
class TeamLeaveApprovalsPage extends StatelessWidget {
  const TeamLeaveApprovalsPage({super.key});

  @override
  Widget build(BuildContext context) {
    return Scaffold(
      appBar: AppBar(title: const Text('Team leave approvals')),
      body: Loader<List<Map<String, dynamic>>>(
        load: () => HrmsApi.list('/v1/leaves/manager/pending'),
        builder: (context, rows, reload) => RefreshIndicator(
          onRefresh: reload,
          child: rows.isEmpty
              ? ListView(children: const [
                  SizedBox(height: 80),
                  EmptyState(icon: Icons.task_alt, title: 'All caught up', message: 'There are no pending leave requests.'),
                ])
              : ListView(padding: const EdgeInsets.all(16), children: [
                  for (final r in rows) LeaveDecisionCard(leave: r),
                ]),
        ),
      ),
    );
  }
}

class LeaveDecisionCard extends StatelessWidget {
  final Map<String, dynamic> leave;
  const LeaveDecisionCard({super.key, required this.leave});

  Future<void> _decide(BuildContext context, bool approve) async {
    String? comment = '';
    if (!approve) {
      comment = await askText(context, title: 'Reject leave', label: 'Reason', minLength: 3, action: 'Reject');
      if (comment == null) return;
    }
    if (!context.mounted) return;
    await runAction(
      context,
      () => HrmsApi.patch('/v1/leaves/${s(leave['id'])}/review',
          {'status': approve ? 'Approved' : 'Rejected', if (comment!.isNotEmpty) 'comment': comment}),
      success: approve ? 'Leave approved.' : 'Leave rejected.',
    );
  }

  @override
  Widget build(BuildContext context) {
    final name = s(leave['employeeName'], s(leave['employeeId']));
    return ZCard(
      child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
        Row(children: [
          InitialsAvatar(name, radius: 18),
          const SizedBox(width: 10),
          Expanded(
            child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
              Text(name, style: const TextStyle(fontWeight: FontWeight.w800)),
              Text([s(leave['employeeId']), s(leave['department'])].where((e) => e.isNotEmpty).join(' · '),
                  style: const TextStyle(color: Z.textMuted, fontSize: 12)),
            ]),
          ),
          StatusPill(s(leave['status'], 'Pending'), statusColor(s(leave['status'], 'Pending'))),
        ]),
        const SizedBox(height: 10),
        Text('${s(leave['leaveType'])} · ${dateRange(leave['startDate'], leave['endDate'])} · ${fmtDays(leave['days'])}',
            style: const TextStyle(fontWeight: FontWeight.w600)),
        if (s(leave['reason']).isNotEmpty) Text(s(leave['reason']), style: const TextStyle(color: Z.textMuted, height: 1.4)),
        if (s(leave['status'], 'Pending') == 'Pending') ...[
          const SizedBox(height: 10),
          Row(children: [
            Expanded(
              child: OutlinedButton(
                onPressed: () => _decide(context, false),
                style: OutlinedButton.styleFrom(foregroundColor: Z.red),
                child: const Text('Reject'),
              ),
            ),
            const SizedBox(width: 10),
            Expanded(
              child: FilledButton(
                key: Key('approve-${s(leave['id'])}'),
                onPressed: () => _decide(context, true),
                style: FilledButton.styleFrom(backgroundColor: Z.green),
                child: const Text('Approve'),
              ),
            ),
          ]),
        ],
      ]),
    );
  }
}
