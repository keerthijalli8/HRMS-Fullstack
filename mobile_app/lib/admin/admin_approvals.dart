import 'package:flutter/material.dart';

import '../core/hrms_api.dart';
import '../core/ui.dart';
import '../employee/leave_page.dart';
import '../theme/zoho_theme.dart';
import 'admin_data.dart';

/// Pending leave and attendance corrections for the whole company, the same queue as
/// the Admin dashboard. Decisions are saved to the backend straight away.
class ApprovalsTab extends StatefulWidget {
  final AdminSnapshot snap;
  final Future<void> Function() reload;
  const ApprovalsTab({super.key, required this.snap, required this.reload});
  @override
  State<ApprovalsTab> createState() => _ApprovalsTabState();
}

class _ApprovalsTabState extends State<ApprovalsTab> {
  int _view = 0;

  String _nameOf(String id) {
    for (final e in widget.snap.employees) {
      if (e.id == id) return e.name;
    }
    return id;
  }

  Future<void> _decideCorrection(Map<String, dynamic> r, bool approve) async {
    String? comment = '';
    if (!approve) {
      comment = await askText(context, title: 'Reject correction', label: 'Reason', minLength: 3, action: 'Reject');
      if (comment == null) return;
    }
    if (!mounted) return;
    await runAction(
      context,
      () => HrmsApi.patch('/v1/attendance/regularizations/${s(r['id'])}',
          {'status': approve ? 'Approved' : 'Rejected', if (comment!.isNotEmpty) 'comment': comment}),
      success: approve ? 'Correction approved and attendance updated.' : 'Correction rejected.',
    );
  }

  @override
  Widget build(BuildContext context) {
    final leaves = widget.snap.pendingLeaves;
    final corrections = widget.snap.pendingCorrections;
    return RefreshIndicator(
      onRefresh: widget.reload,
      child: ListView(padding: const EdgeInsets.all(16), children: [
        const PageHeader('Approvals', subtitle: 'Leave and attendance corrections waiting for you'),
        SegmentedButton<int>(
          segments: [
            ButtonSegment(value: 0, label: Text('Leave (${leaves.length})')),
            ButtonSegment(value: 1, label: Text('Corrections (${corrections.length})')),
          ],
          selected: {_view},
          onSelectionChanged: (v) => setState(() => _view = v.first),
        ),
        const SizedBox(height: 12),
        if (_view == 0)
          if (leaves.isEmpty)
            const Padding(
              padding: EdgeInsets.only(top: 30),
              child: EmptyState(icon: Icons.task_alt, title: 'All caught up', message: 'No leave requests are waiting.'),
            )
          else
            for (final l in leaves) LeaveDecisionCard(leave: l)
        else if (corrections.isEmpty)
          const Padding(
            padding: EdgeInsets.only(top: 30),
            child: EmptyState(icon: Icons.task_alt, title: 'All caught up', message: 'No attendance corrections are waiting.'),
          )
        else
          for (final r in corrections)
            ZCard(
              child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
                Row(children: [
                  InitialsAvatar(_nameOf(s(r['employeeId'])), radius: 18),
                  const SizedBox(width: 10),
                  Expanded(
                    child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
                      Text(s(r['employeeName'], _nameOf(s(r['employeeId']))), style: const TextStyle(fontWeight: FontWeight.w800)),
                      Text(s(r['employeeId']), style: const TextStyle(color: Z.textMuted, fontSize: 12)),
                    ]),
                  ),
                  const StatusPill('Pending', Z.orange),
                ]),
                const SizedBox(height: 10),
                Text('${s(r['issueType'])} · ${fmtDate(r['workDate'])}', style: const TextStyle(fontWeight: FontWeight.w600)),
                Text(
                  [
                    if (s(r['correctedCheckIn']).isNotEmpty) 'In ${s(r['correctedCheckIn'])}',
                    if (s(r['correctedCheckOut']).isNotEmpty) 'Out ${s(r['correctedCheckOut'])}',
                  ].join(' · '),
                ),
                if (s(r['reason']).isNotEmpty) Text(s(r['reason']), style: const TextStyle(color: Z.textMuted)),
                const SizedBox(height: 10),
                Row(children: [
                  Expanded(
                    child: OutlinedButton(
                      style: OutlinedButton.styleFrom(foregroundColor: Z.red),
                      onPressed: () => _decideCorrection(r, false),
                      child: const Text('Reject'),
                    ),
                  ),
                  const SizedBox(width: 10),
                  Expanded(
                    child: FilledButton(
                      style: FilledButton.styleFrom(backgroundColor: Z.green),
                      onPressed: () => _decideCorrection(r, true),
                      child: const Text('Approve'),
                    ),
                  ),
                ]),
              ]),
            ),
      ]),
    );
  }
}
