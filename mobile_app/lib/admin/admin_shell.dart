import 'package:flutter/material.dart';

import '../core/hrms_api.dart';
import '../core/ui.dart';
import '../employee/profile_page.dart';
import '../theme/zoho_theme.dart';
import 'admin_approvals.dart';
import 'admin_data.dart';
import 'admin_employees.dart';
import 'admin_more.dart';

/// Admin side of the app, for the company admin. It reads the same records the Admin
/// dashboard shows and refreshes every few seconds, so check-ins and leave from the
/// employee app (or the web) appear here without a restart.
class AdminShell extends StatefulWidget {
  const AdminShell({super.key});
  @override
  State<AdminShell> createState() => _AdminShellState();
}

class _AdminShellState extends State<AdminShell> {
  int _tab = 0;

  @override
  Widget build(BuildContext context) {
    return Loader<AdminSnapshot>(
      load: AdminSnapshot.load,
      builder: (context, snap, reload) {
        final pages = [
          AdminHomeTab(snap: snap, reload: reload, onNavigate: (i) => setState(() => _tab = i)),
          EmployeeDirectoryTab(snap: snap, reload: reload),
          ApprovalsTab(snap: snap, reload: reload),
          const AdminMoreTab(),
        ];
        return Scaffold(
          body: SafeArea(child: IndexedStack(index: _tab, children: pages)),
          bottomNavigationBar: NavigationBar(
            selectedIndex: _tab,
            onDestinationSelected: (i) => setState(() => _tab = i),
            destinations: [
              const NavigationDestination(
                  icon: Icon(Icons.space_dashboard_outlined), selectedIcon: Icon(Icons.space_dashboard_rounded), label: 'Home'),
              const NavigationDestination(
                  icon: Icon(Icons.people_alt_outlined), selectedIcon: Icon(Icons.people_alt_rounded), label: 'Employees'),
              NavigationDestination(
                icon: Badge(
                  isLabelVisible: snap.pendingCount > 0,
                  label: Text('${snap.pendingCount}'),
                  child: const Icon(Icons.task_outlined),
                ),
                label: 'Approvals',
              ),
              const NavigationDestination(icon: Icon(Icons.grid_view_outlined), selectedIcon: Icon(Icons.grid_view_rounded), label: 'More'),
            ],
          ),
        );
      },
    );
  }
}

class AdminHomeTab extends StatelessWidget {
  final AdminSnapshot snap;
  final Future<void> Function() reload;
  final ValueChanged<int> onNavigate;
  const AdminHomeTab({super.key, required this.snap, required this.reload, required this.onNavigate});

  @override
  Widget build(BuildContext context) {
    final me = HrmsApi.user!;
    final active = snap.employees.where((e) => e.active).length;
    final feed = snap.feed;
    return RefreshIndicator(
      onRefresh: reload,
      child: ListView(padding: const EdgeInsets.all(16), children: [
        Row(children: [
          InkWell(
            borderRadius: BorderRadius.circular(30),
            onTap: () => Navigator.push(context, MaterialPageRoute(builder: (_) => const ProfilePage())),
            child: InitialsAvatar(me.name, radius: 24),
          ),
          const SizedBox(width: 12),
          Expanded(
            child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
              Text('Hello, ${me.firstName}', style: const TextStyle(fontSize: 20, fontWeight: FontWeight.w800)),
              Text(['Admin', if (me.companyName.isNotEmpty) me.companyName].join(' · '),
                  style: const TextStyle(color: Z.textMuted, fontSize: 12.5)),
            ]),
          ),
          const LiveBadge(),
        ]),
        const SizedBox(height: 16),
        Container(
          padding: const EdgeInsets.all(18),
          decoration: BoxDecoration(gradient: Z.headerGradient, borderRadius: BorderRadius.circular(18)),
          child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
            Text('Today · ${fmtDate(DateTime.now().toIso8601String())}', style: const TextStyle(color: Colors.white70)),
            const SizedBox(height: 6),
            Text('${snap.count(Presence.present) + snap.count(Presence.remote) + snap.count(Presence.checkedOut)} of $active checked in',
                style: const TextStyle(color: Colors.white, fontSize: 22, fontWeight: FontWeight.w800)),
            const SizedBox(height: 4),
            Text('Updated ${TimeOfDay.fromDateTime(snap.loadedAt).format(context)}',
                style: const TextStyle(color: Colors.white60, fontSize: 12)),
          ]),
        ),
        const SizedBox(height: 12),
        GridView.count(
          crossAxisCount: 2,
          shrinkWrap: true,
          physics: const NeverScrollableScrollPhysics(),
          mainAxisSpacing: 10,
          crossAxisSpacing: 10,
          childAspectRatio: 2.3,
          children: [
            for (final p in Presence.values) _Stat(p.label, snap.count(p), p.color, () => onNavigate(1)),
            _Stat('Pending approvals', snap.pendingCount, Z.orange, () => onNavigate(2)),
          ],
        ),
        const SectionHeader('Today\'s activity'),
        if (feed.isEmpty)
          const ZCard(child: Text('No one has checked in yet today.', style: TextStyle(color: Z.textMuted)))
        else
          ZCard(
            padding: EdgeInsets.zero,
            child: Column(children: [
              for (final f in feed.take(15))
                ListTile(
                  dense: true,
                  leading: InitialsAvatar(f.$2.name, radius: 16),
                  title: Text('${f.$2.name} ${f.$3}', style: const TextStyle(fontWeight: FontWeight.w600)),
                  subtitle: Text(f.$2.department),
                  trailing: Text(f.$1, style: TextStyle(color: f.$4, fontWeight: FontWeight.w700)),
                  onTap: () => Navigator.push(
                      context, MaterialPageRoute(builder: (_) => EmployeeDetailPage(employeeId: f.$2.id))),
                ),
            ]),
          ),
      ]),
    );
  }
}

class _Stat extends StatelessWidget {
  final String label;
  final int value;
  final Color color;
  final VoidCallback onTap;
  const _Stat(this.label, this.value, this.color, this.onTap);
  @override
  Widget build(BuildContext context) => ZCard(
        margin: EdgeInsets.zero,
        padding: const EdgeInsets.symmetric(horizontal: 14, vertical: 10),
        onTap: onTap,
        child: Row(children: [
          StatusDot(color),
          const SizedBox(width: 10),
          Expanded(
            child: Column(mainAxisAlignment: MainAxisAlignment.center, crossAxisAlignment: CrossAxisAlignment.start, children: [
              Text('$value', style: const TextStyle(fontSize: 20, fontWeight: FontWeight.w800)),
              Text(label, overflow: TextOverflow.ellipsis, style: const TextStyle(color: Z.textMuted, fontSize: 12)),
            ]),
          ),
        ]),
      );
}
