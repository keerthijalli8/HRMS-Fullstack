import 'package:flutter/material.dart';

import '../core/hrms_api.dart';
import '../core/ui.dart';
import '../theme/zoho_theme.dart';
import 'attendance_actions.dart';
import 'leave_page.dart';
import 'more_pages.dart';
import 'profile_page.dart';

class _HomeData {
  final TodayAttendance today;
  final Map<String, dynamic> balances;
  final List<Map<String, dynamic>> holidays;
  final List<Map<String, dynamic>> announcements;
  final int unread;
  final int teamPending;
  const _HomeData(this.today, this.balances, this.holidays, this.announcements, this.unread, this.teamPending);
}

class HomePage extends StatelessWidget {
  final ValueChanged<int> onNavigate;
  const HomePage({super.key, required this.onNavigate});

  Future<_HomeData> _load() async {
    final user = HrmsApi.user!;
    final results = await Future.wait<dynamic>([
      TodayAttendance.load(),
      HrmsApi.object('/v1/leaves/balances').catchError((_) => <String, dynamic>{}),
      HrmsApi.list('/v1/holidays').catchError((_) => <Map<String, dynamic>>[]),
      HrmsApi.list('/v1/announcements').catchError((_) => <Map<String, dynamic>>[]),
      HrmsApi.list('/v1/notifications').catchError((_) => <Map<String, dynamic>>[]),
      if (user.canApproveTeam)
        HrmsApi.list('/v1/leaves/manager/pending').catchError((_) => <Map<String, dynamic>>[]),
    ]);
    final today = isoDate(DateTime.now());
    final holidays = (results[2] as List<Map<String, dynamic>>)
        .where((h) => s(h['holidayDate']).compareTo(today) >= 0)
        .toList()
      ..sort((a, b) => s(a['holidayDate']).compareTo(s(b['holidayDate'])));
    final notes = results[4] as List<Map<String, dynamic>>;
    return _HomeData(
      results[0] as TodayAttendance,
      results[1] as Map<String, dynamic>,
      holidays,
      (results[3] as List<Map<String, dynamic>>).where((a) => s(a['status'], 'Published') == 'Published').toList(),
      notes.where((x) => x['isRead'] != true).length,
      user.canApproveTeam ? (results[5] as List).length : 0,
    );
  }

  @override
  Widget build(BuildContext context) {
    final user = HrmsApi.user!;
    return Loader<_HomeData>(
      load: _load,
      builder: (context, data, reload) => RefreshIndicator(
        onRefresh: reload,
        child: ListView(padding: const EdgeInsets.all(16), children: [
          Row(children: [
            InkWell(
              borderRadius: BorderRadius.circular(30),
              onTap: () => Navigator.push(context, MaterialPageRoute(builder: (_) => const ProfilePage())),
              child: InitialsAvatar(user.name, radius: 24),
            ),
            const SizedBox(width: 12),
            Expanded(
              child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
                Text('Hello, ${user.firstName}', style: const TextStyle(fontSize: 20, fontWeight: FontWeight.w800)),
                Text([user.roleLabel, if (user.companyName.isNotEmpty) user.companyName].join(' · '),
                    style: const TextStyle(color: Z.textMuted, fontSize: 12.5)),
              ]),
            ),
            IconButton(
              tooltip: 'Notifications',
              onPressed: () => Navigator.push(context, MaterialPageRoute(builder: (_) => const NotificationsPage())),
              icon: Badge(
                isLabelVisible: data.unread > 0,
                label: Text('${data.unread}'),
                child: const Icon(Icons.notifications_none_rounded),
              ),
            ),
          ]),
          const SizedBox(height: 16),
          _TodayCard(data: data.today, onOpenAttendance: () => onNavigate(1)),
          if (user.canApproveTeam)
            ZCard(
              onTap: () => Navigator.push(context, MaterialPageRoute(builder: (_) => const TeamLeaveApprovalsPage())),
              child: Row(children: [
                IconTile(Icons.fact_check_outlined, Z.purple),
                const SizedBox(width: 12),
                const Expanded(
                  child: Text('Team leave approvals', style: TextStyle(fontWeight: FontWeight.w700)),
                ),
                if (data.teamPending > 0) StatusPill('${data.teamPending} pending', Z.orange),
                const Icon(Icons.chevron_right, color: Z.textFaint),
              ]),
            ),
          const SectionHeader('Leave balance'),
          ZCard(
            onTap: () => onNavigate(2),
            child: Row(children: [
              for (final b in const [('casual', 'Casual', Z.primary), ('sick', 'Sick', Z.orange), ('earned', 'Earned', Z.green)]) ...[
                BalanceTile(b.$2, n((data.balances[b.$1] as Map?)?['available']), n((data.balances[b.$1] as Map?)?['total']), b.$3),
                if (b.$1 != 'earned') const SizedBox(width: 8),
              ],
            ]),
          ),
          const SectionHeader('Quick actions'),
          GridView.count(
            crossAxisCount: 4,
            shrinkWrap: true,
            physics: const NeverScrollableScrollPhysics(),
            childAspectRatio: .86,
            children: [
              _Quick(Icons.event_available_outlined, 'Apply leave', Z.primary, () => onNavigate(2)),
              _Quick(Icons.receipt_long_outlined, 'Payslips', Z.green, () => onNavigate(3)),
              _Quick(Icons.folder_outlined, 'Documents', Z.orange, () => onNavigate(4)),
              _Quick(Icons.support_agent_outlined, 'Help desk', Z.purple,
                  () => Navigator.push(context, MaterialPageRoute(builder: (_) => const SupportPage()))),
            ],
          ),
          SectionHeader('Upcoming holidays',
              action: data.holidays.isEmpty ? null : 'All',
              onAction: () => Navigator.push(context, MaterialPageRoute(builder: (_) => const HolidaysPage()))),
          if (data.holidays.isEmpty)
            const ZCard(child: Text('No upcoming holidays have been published.', style: TextStyle(color: Z.textMuted)))
          else
            ZCard(
              padding: EdgeInsets.zero,
              child: Column(children: [
                for (final h in data.holidays.take(3))
                  ListTile(
                    leading: IconTile(Icons.celebration_outlined, Z.orange, size: 36),
                    title: Text(s(h['title']), style: const TextStyle(fontWeight: FontWeight.w700)),
                    subtitle: Text([fmtDate(h['holidayDate']), s(h['category'])].where((e) => e.isNotEmpty).join(' · ')),
                  ),
              ]),
            ),
          const SectionHeader('Announcements'),
          if (data.announcements.isEmpty)
            const ZCard(child: Text('No announcements right now.', style: TextStyle(color: Z.textMuted)))
          else
            for (final a in data.announcements.take(5))
              ZCard(
                child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
                  Row(children: [
                    const Icon(Icons.campaign_outlined, color: Z.primary, size: 20),
                    const SizedBox(width: 8),
                    Expanded(child: Text(s(a['title']), style: const TextStyle(fontWeight: FontWeight.w800))),
                    if (s(a['priority']).toLowerCase() == 'high' || s(a['priority']).toLowerCase() == 'urgent')
                      StatusPill(s(a['priority']), Z.red),
                  ]),
                  const SizedBox(height: 6),
                  Text(s(a['message']), style: const TextStyle(color: Z.text, height: 1.4)),
                  const SizedBox(height: 6),
                  Text(fmtDateTime(a['createdAt']), style: const TextStyle(color: Z.textFaint, fontSize: 11.5)),
                ]),
              ),
        ]),
      ),
    );
  }
}

class _TodayCard extends StatefulWidget {
  final TodayAttendance data;
  final VoidCallback onOpenAttendance;
  const _TodayCard({required this.data, required this.onOpenAttendance});
  @override
  State<_TodayCard> createState() => _TodayCardState();
}

class _TodayCardState extends State<_TodayCard> {
  bool _busy = false;

  Future<void> _run(Future<bool> Function() action) async {
    setState(() => _busy = true);
    await action();
    if (mounted) setState(() => _busy = false);
  }

  @override
  Widget build(BuildContext context) {
    final d = widget.data;
    final user = HrmsApi.user!;
    final status = !d.allowed
        ? 'Check-in restricted'
        : d.checkedOut
            ? 'Day complete'
            : d.onBreak
                ? 'On break'
                : d.checkedIn
                    ? 'Checked in'
                    : 'Not checked in';
    return Container(
      margin: const EdgeInsets.only(bottom: 12),
      padding: const EdgeInsets.all(18),
      decoration: BoxDecoration(gradient: Z.headerGradient, borderRadius: BorderRadius.circular(18)),
      child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
        Row(children: [
          const Icon(Icons.today_rounded, color: Colors.white70, size: 18),
          const SizedBox(width: 6),
          Text(fmtDate(DateTime.now().toIso8601String()), style: const TextStyle(color: Colors.white70)),
          const Spacer(),
          Container(
            padding: const EdgeInsets.symmetric(horizontal: 10, vertical: 4),
            decoration: BoxDecoration(color: Colors.white24, borderRadius: BorderRadius.circular(20)),
            child: Text(status, style: const TextStyle(color: Colors.white, fontWeight: FontWeight.w700, fontSize: 12)),
          ),
        ]),
        const SizedBox(height: 14),
        Row(children: [
          _time('Check in', d.checkIn),
          _time('Check out', d.checkOut),
          _time('Mode', d.record == null ? '' : _cap(d.workMode)),
        ]),
        const SizedBox(height: 14),
        if (!d.allowed)
          Text(d.blockedMessage, style: const TextStyle(color: Colors.white))
        else if (!user.moduleEnabled('attendance'))
          const Text('Attendance is turned off for your account.', style: TextStyle(color: Colors.white))
        else if (!d.checkedOut)
          SizedBox(
            width: double.infinity,
            child: FilledButton.icon(
              key: const Key('home-punch'),
              style: FilledButton.styleFrom(backgroundColor: Colors.white, foregroundColor: Z.primary),
              onPressed: _busy
                  ? null
                  : () => _run(() => d.checkedIn ? punchOut(context) : punchIn(context, workMode: 'Office')),
              icon: _busy
                  ? const SizedBox(width: 16, height: 16, child: CircularProgressIndicator(strokeWidth: 2))
                  : Icon(d.checkedIn ? Icons.logout_rounded : Icons.login_rounded),
              label: Text(d.checkedIn ? 'Check out' : 'Check in'),
            ),
          )
        else
          TextButton(
            onPressed: widget.onOpenAttendance,
            style: TextButton.styleFrom(foregroundColor: Colors.white),
            child: const Text('View attendance history'),
          ),
      ]),
    );
  }

  Widget _time(String label, String value) => Expanded(
        child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
          Text(label, style: const TextStyle(color: Colors.white60, fontSize: 11.5)),
          const SizedBox(height: 2),
          Text(value.isEmpty ? '--' : value,
              style: const TextStyle(color: Colors.white, fontSize: 17, fontWeight: FontWeight.w800)),
        ]),
      );
}

class _Quick extends StatelessWidget {
  final IconData icon;
  final String label;
  final Color color;
  final VoidCallback onTap;
  const _Quick(this.icon, this.label, this.color, this.onTap);
  @override
  Widget build(BuildContext context) => InkWell(
        borderRadius: BorderRadius.circular(12),
        onTap: onTap,
        child: Column(mainAxisAlignment: MainAxisAlignment.center, children: [
          IconTile(icon, color, size: 46),
          const SizedBox(height: 6),
          Text(label, textAlign: TextAlign.center, style: const TextStyle(fontSize: 11.5, fontWeight: FontWeight.w600)),
        ]),
      );
}

String _cap(String v) => v.isEmpty ? v : v[0].toUpperCase() + v.substring(1);
