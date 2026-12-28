import 'package:flutter/material.dart';

import '../core/app_state.dart';
import '../core/hrms_api.dart';
import '../core/services.dart';
import '../core/ui.dart';
import '../theme/zoho_theme.dart';
import 'attendance_actions.dart';

class _AttendanceData {
  final TodayAttendance today;
  final List<Map<String, dynamic>> history;
  final List<Map<String, dynamic>> regularizations;
  const _AttendanceData(this.today, this.history, this.regularizations);
}

class AttendancePage extends StatefulWidget {
  const AttendancePage({super.key});
  @override
  State<AttendancePage> createState() => _AttendancePageState();
}

class _AttendancePageState extends State<AttendancePage> {
  String _mode = 'Office';
  bool _busy = false;

  Future<_AttendanceData> _load() async {
    final user = HrmsApi.user!;
    final now = DateTime.now();
    final from = isoDate(now.subtract(const Duration(days: 30)));
    final results = await Future.wait<dynamic>([
      TodayAttendance.load(),
      HrmsApi.list('/v1/attendance', query: {'employeeId': user.employeeId, 'fromDate': from, 'toDate': isoDate(now)}),
      HrmsApi.list('/v1/attendance/regularizations', query: {'employeeId': user.employeeId})
          .catchError((_) => <Map<String, dynamic>>[]),
    ]);
    final history = (results[1] as List<Map<String, dynamic>>).where((r) => s(r['employeeId']) == user.employeeId).toList()
      ..sort((a, b) => s(b['workDate']).compareTo(s(a['workDate'])));
    final regs = (results[2] as List<Map<String, dynamic>>).where((r) => s(r['employeeId']) == user.employeeId).toList();
    return _AttendanceData(results[0] as TodayAttendance, history, regs);
  }

  Future<void> _run(Future<bool> Function() action) async {
    setState(() => _busy = true);
    await action();
    if (mounted) setState(() => _busy = false);
  }

  @override
  Widget build(BuildContext context) {
    return Loader<_AttendanceData>(
      load: _load,
      builder: (context, data, reload) {
        final t = data.today;
        return RefreshIndicator(
          onRefresh: reload,
          child: ListView(padding: const EdgeInsets.all(16), children: [
            const PageHeader('Attendance', subtitle: 'Your check-ins, breaks and corrections'),
            ZCard(
              child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
                Row(children: [
                  const Text('Today', style: TextStyle(fontWeight: FontWeight.w800, fontSize: 16)),
                  const Spacer(),
                  StatusPill(
                    !t.allowed
                        ? 'Restricted'
                        : t.checkedOut
                            ? 'Completed'
                            : t.onBreak
                                ? 'On break'
                                : t.checkedIn
                                    ? 'Working'
                                    : 'Not checked in',
                    !t.allowed ? Z.red : (t.checkedIn ? Z.green : Z.textMuted),
                  ),
                ]),
                const SizedBox(height: 12),
                InfoRow(Icons.login_rounded, 'Check in', t.checkIn.isEmpty ? '--' : t.checkIn),
                InfoRow(Icons.logout_rounded, 'Check out', t.checkOut.isEmpty ? '--' : t.checkOut),
                InfoRow(Icons.free_breakfast_outlined, 'Breaks', '${t.breakMinutes} min'),
                if (t.record != null) InfoRow(Icons.work_outline, 'Work mode', t.workMode),
                ValueListenableBuilder<LocationSnapshot?>(
                  valueListenable: latestLocationSnapshot,
                  builder: (context, snap, _) => snap == null
                      ? const SizedBox.shrink()
                      : InfoRow(Icons.my_location, 'Last location', snap.verificationStatus),
                ),
                const SizedBox(height: 10),
                if (!t.allowed)
                  Text(t.blockedMessage, style: const TextStyle(color: Z.red))
                else if (!t.checkedIn && !t.checkedOut) ...[
                  SegmentedButton<String>(
                    segments: const [
                      ButtonSegment(value: 'Office', label: Text('Office'), icon: Icon(Icons.apartment_outlined)),
                      ButtonSegment(value: 'Remote', label: Text('Remote'), icon: Icon(Icons.home_work_outlined)),
                    ],
                    selected: {_mode},
                    onSelectionChanged: (v) => setState(() => _mode = v.first),
                  ),
                  const SizedBox(height: 10),
                  SizedBox(
                    width: double.infinity,
                    child: FilledButton.icon(
                      key: const Key('attendance-punch-in'),
                      onPressed: _busy ? null : () => _run(() => punchIn(context, workMode: _mode)),
                      icon: const Icon(Icons.login_rounded),
                      label: const Text('Check in'),
                    ),
                  ),
                ] else if (t.checkedIn)
                  Row(children: [
                    Expanded(
                      child: OutlinedButton.icon(
                        onPressed: _busy ? null : () => _run(() => toggleBreak(context, t.onBreak)),
                        icon: Icon(t.onBreak ? Icons.play_arrow_rounded : Icons.free_breakfast_outlined),
                        label: Text(t.onBreak ? 'End break' : 'Start break'),
                      ),
                    ),
                    const SizedBox(width: 10),
                    Expanded(
                      child: FilledButton.icon(
                        key: const Key('attendance-punch-out'),
                        style: FilledButton.styleFrom(backgroundColor: Z.red),
                        onPressed: _busy ? null : () => _run(() => punchOut(context)),
                        icon: const Icon(Icons.logout_rounded),
                        label: const Text('Check out'),
                      ),
                    ),
                  ]),
              ]),
            ),
            SectionHeader('Corrections', action: 'Request', onAction: () => _requestCorrection(context)),
            if (data.regularizations.isEmpty)
              const ZCard(child: Text('No correction requests.', style: TextStyle(color: Z.textMuted)))
            else
              for (final r in data.regularizations.take(10))
                ZCard(
                  child: Row(children: [
                    Expanded(
                      child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
                        Text('${s(r['issueType'])} · ${fmtDate(r['workDate'])}', style: const TextStyle(fontWeight: FontWeight.w700)),
                        const SizedBox(height: 3),
                        Text(
                          [
                            if (s(r['correctedCheckIn']).isNotEmpty) 'In ${s(r['correctedCheckIn'])}',
                            if (s(r['correctedCheckOut']).isNotEmpty) 'Out ${s(r['correctedCheckOut'])}',
                            s(r['reason']),
                          ].join(' · '),
                          style: const TextStyle(color: Z.textMuted, fontSize: 12.5),
                        ),
                        if (s(r['reviewComment']).isNotEmpty)
                          Text('Comment: ${s(r['reviewComment'])}', style: const TextStyle(color: Z.textMuted, fontSize: 12)),
                      ]),
                    ),
                    StatusPill(s(r['status'], 'Pending'), statusColor(s(r['status'], 'Pending'))),
                  ]),
                ),
            const SectionHeader('Last 30 days'),
            if (data.history.isEmpty)
              const ZCard(child: Text('No attendance records yet.', style: TextStyle(color: Z.textMuted)))
            else
              ZCard(
                padding: EdgeInsets.zero,
                child: Column(children: [
                  for (final r in data.history)
                    ListTile(
                      dense: true,
                      title: Text(fmtDate(r['workDate']), style: const TextStyle(fontWeight: FontWeight.w700)),
                      subtitle: Text('${s(r['checkIn'], '--')} → ${s(r['checkOut'], '--')} · ${s(r['workMode'], 'Office')}'
                          '${n(r['breakMinutes']) > 0 ? ' · break ${n(r['breakMinutes']).round()} min' : ''}'),
                      trailing: StatusPill(s(r['status'], 'Present'), statusColor(s(r['status'], 'Present'))),
                    ),
                ]),
              ),
          ]),
        );
      },
    );
  }

  Future<void> _requestCorrection(BuildContext context) async {
    final result = await showModalBottomSheet<Map<String, dynamic>>(
      context: context,
      isScrollControlled: true,
      builder: (_) => const _CorrectionSheet(),
    );
    if (result == null || !context.mounted) return;
    await runAction(context, () => HrmsApi.post('/v1/attendance/regularizations', result),
        success: 'Correction request sent to your manager.');
  }
}

class _CorrectionSheet extends StatefulWidget {
  const _CorrectionSheet();
  @override
  State<_CorrectionSheet> createState() => _CorrectionSheetState();
}

class _CorrectionSheetState extends State<_CorrectionSheet> {
  DateTime _date = DateTime.now().subtract(const Duration(days: 1));
  String _type = 'Missed check-out';
  TimeOfDay? _in, _out;
  final _reason = TextEditingController();

  String? _fmt(TimeOfDay? t) => t == null
      ? null
      : '${(t.hourOfPeriod == 0 ? 12 : t.hourOfPeriod).toString().padLeft(2, '0')}:${t.minute.toString().padLeft(2, '0')} ${t.period == DayPeriod.am ? 'AM' : 'PM'}';

  @override
  Widget build(BuildContext context) {
    return Padding(
      padding: EdgeInsets.fromLTRB(20, 20, 20, 20 + MediaQuery.of(context).viewInsets.bottom),
      child: Column(mainAxisSize: MainAxisSize.min, crossAxisAlignment: CrossAxisAlignment.stretch, children: [
        const Text('Request attendance correction', style: TextStyle(fontSize: 18, fontWeight: FontWeight.w800)),
        const SizedBox(height: 14),
        OutlinedButton.icon(
          icon: const Icon(Icons.calendar_today_outlined),
          label: Text('Date: ${fmtDate(isoDate(_date))}'),
          onPressed: () async {
            final d = await showDatePicker(
              context: context,
              initialDate: _date,
              firstDate: DateTime.now().subtract(const Duration(days: 60)),
              lastDate: DateTime.now(),
            );
            if (d != null) setState(() => _date = d);
          },
        ),
        const SizedBox(height: 10),
        DropdownButtonFormField<String>(
          initialValue: _type,
          decoration: const InputDecoration(labelText: 'Issue'),
          items: const ['Missed check-in', 'Missed check-out', 'Wrong time', 'Forgot to check in']
              .map((e) => DropdownMenuItem(value: e, child: Text(e)))
              .toList(),
          onChanged: (v) => setState(() => _type = v ?? _type),
        ),
        const SizedBox(height: 10),
        Row(children: [
          Expanded(
            child: OutlinedButton(
              onPressed: () async {
                final t = await showTimePicker(context: context, initialTime: const TimeOfDay(hour: 9, minute: 30));
                if (t != null) setState(() => _in = t);
              },
              child: Text(_in == null ? 'Correct check-in' : 'In ${_fmt(_in)}'),
            ),
          ),
          const SizedBox(width: 10),
          Expanded(
            child: OutlinedButton(
              onPressed: () async {
                final t = await showTimePicker(context: context, initialTime: const TimeOfDay(hour: 18, minute: 30));
                if (t != null) setState(() => _out = t);
              },
              child: Text(_out == null ? 'Correct check-out' : 'Out ${_fmt(_out)}'),
            ),
          ),
        ]),
        const SizedBox(height: 10),
        TextField(
          controller: _reason,
          maxLines: 2,
          onChanged: (_) => setState(() {}),
          decoration: const InputDecoration(labelText: 'Reason'),
        ),
        const SizedBox(height: 14),
        FilledButton(
          onPressed: _reason.text.trim().length < 3 || (_in == null && _out == null)
              ? null
              : () => Navigator.pop(context, {
                    'workDate': isoDate(_date),
                    'issueType': _type,
                    'correctedCheckIn': _fmt(_in),
                    'correctedCheckOut': _fmt(_out),
                    'reason': _reason.text.trim(),
                  }),
          child: const Text('Send request'),
        ),
      ]),
    );
  }
}
