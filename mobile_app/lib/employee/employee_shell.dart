import 'package:flutter/material.dart';

import '../core/hrms_api.dart';
import '../theme/zoho_theme.dart';
import 'attendance_page.dart';
import 'documents_page.dart';
import 'home_page.dart';
import 'leave_page.dart';
import 'payslips_page.dart';

/// Employee side of the app, used by Employee, Team Lead, Manager, HR and IT Admin accounts.
/// Every tab reads and writes the shared backend, so it shows the same data as the dashboards.
class EmployeeShell extends StatefulWidget {
  const EmployeeShell({super.key});
  @override
  State<EmployeeShell> createState() => _EmployeeShellState();
}

class _EmployeeShellState extends State<EmployeeShell> {
  int index = 0;

  Widget _gate(String module, String label, Widget child) {
    final user = HrmsApi.user;
    if (user == null || user.moduleEnabled(module)) return child;
    return ModuleDisabled(label: label);
  }

  @override
  Widget build(BuildContext context) {
    final pages = [
      HomePage(onNavigate: (v) => setState(() => index = v)),
      _gate('attendance', 'Attendance', const AttendancePage()),
      _gate('leave', 'Leave', const LeavePage()),
      _gate('payslips', 'Payslips', const PayslipsPage()),
      _gate('documents', 'Documents', const DocumentsPage()),
    ];
    return Scaffold(
      body: SafeArea(child: IndexedStack(index: index, children: pages)),
      bottomNavigationBar: NavigationBar(
        selectedIndex: index,
        onDestinationSelected: (v) => setState(() => index = v),
        destinations: const [
          NavigationDestination(icon: Icon(Icons.home_outlined), selectedIcon: Icon(Icons.home_rounded), label: 'Home'),
          NavigationDestination(icon: Icon(Icons.fingerprint), selectedIcon: Icon(Icons.fingerprint_rounded), label: 'Attendance'),
          NavigationDestination(icon: Icon(Icons.event_note_outlined), selectedIcon: Icon(Icons.event_available_rounded), label: 'Leave'),
          NavigationDestination(icon: Icon(Icons.receipt_long_outlined), selectedIcon: Icon(Icons.receipt_long_rounded), label: 'Payslips'),
          NavigationDestination(icon: Icon(Icons.folder_outlined), selectedIcon: Icon(Icons.folder_rounded), label: 'Documents'),
        ],
      ),
    );
  }
}

class ModuleDisabled extends StatelessWidget {
  final String label;
  const ModuleDisabled({super.key, required this.label});
  @override
  Widget build(BuildContext context) => Center(
        child: Padding(
          padding: const EdgeInsets.all(28),
          child: Column(mainAxisSize: MainAxisSize.min, children: [
            IconTile(Icons.lock_outline_rounded, Z.orange, size: 64),
            const SizedBox(height: 16),
            Text('$label is turned off', style: const TextStyle(fontSize: 18, fontWeight: FontWeight.w800)),
            const SizedBox(height: 8),
            const Text('Your administrator has turned this off for your account. Contact HR if you need access.',
                textAlign: TextAlign.center, style: TextStyle(color: Z.textMuted, height: 1.45)),
          ]),
        ),
      );
}
