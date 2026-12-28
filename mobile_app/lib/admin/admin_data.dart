import 'package:flutter/material.dart';

import '../core/hrms_api.dart';
import '../theme/zoho_theme.dart';

/// Modules of the employee app that an admin can switch off per person.
/// Stored in the employee's profile (profile.appAccess.modules) in the database.
class AppModule {
  final String key;
  final String label;
  final IconData icon;
  const AppModule(this.key, this.label, this.icon);
}

const employeeModules = [
  AppModule('attendance', 'Attendance & check-in', Icons.fingerprint),
  AppModule('leave', 'Leave', Icons.event_available_outlined),
  AppModule('payslips', 'Payslips', Icons.receipt_long_outlined),
  AppModule('documents', 'Documents', Icons.folder_outlined),
];

/// System roles the backend accepts for an employee, with their display names.
const assignableRoles = {
  'EMPLOYEE': 'Employee',
  'TEAM_LEAD': 'Team Lead',
  'MANAGER': 'Manager',
  'HR': 'HR',
  'IT_ADMIN': 'IT Admin',
  'ADMIN': 'Admin',
};

enum Presence { present, remote, onLeave, checkedOut, notIn }

extension PresenceInfo on Presence {
  String get label => switch (this) {
        Presence.present => 'In office',
        Presence.remote => 'Remote',
        Presence.onLeave => 'On leave',
        Presence.checkedOut => 'Checked out',
        Presence.notIn => 'Not in yet',
      };
  Color get color => switch (this) {
        Presence.present => Z.green,
        Presence.remote => Z.primary,
        Presence.onLeave => Z.purple,
        Presence.checkedOut => Z.textMuted,
        Presence.notIn => Z.textFaint,
      };
}

class EmployeeRow {
  final Map<String, dynamic> raw;
  final Map<String, dynamic>? today;
  final Map<String, dynamic>? leave;
  const EmployeeRow(this.raw, this.today, this.leave);

  String get id => s(raw['id']);
  String get name => s(raw['name'], id);
  String get email => s(raw['work_email'] ?? raw['workEmail'] ?? raw['email']);
  String get department => s(raw['department']);
  String get designation => s(raw['designation']);
  String get role => s(raw['role'], 'EMPLOYEE').toUpperCase();
  String get roleLabel => roleLabelOf(role);
  bool get active => raw['is_active'] != 0 && raw['is_active'] != false && raw['isActive'] != false;
  String get phone => s(raw['phone']);
  Map<String, dynamic> get profile => raw['profile'] is Map ? Map<String, dynamic>.from(raw['profile'] as Map) : {};
  Set<String> get modules {
    final access = profile['appAccess'];
    final list = access is Map ? access['modules'] : null;
    if (list is! List) return employeeModules.map((m) => m.key).toSet();
    return list.map((e) => '$e').toSet();
  }

  Presence get presence {
    if (today != null && s(today!['checkIn']).isNotEmpty) {
      if (s(today!['checkOut']).isNotEmpty) return Presence.checkedOut;
      return s(today!['workMode']).toLowerCase().contains('remote') ? Presence.remote : Presence.present;
    }
    if (leave != null) return Presence.onLeave;
    return Presence.notIn;
  }
}

class AdminSnapshot {
  final List<EmployeeRow> employees;
  final List<Map<String, dynamic>> pendingLeaves;
  final List<Map<String, dynamic>> pendingCorrections;
  final DateTime loadedAt;
  const AdminSnapshot(this.employees, this.pendingLeaves, this.pendingCorrections, this.loadedAt);

  int get pendingCount => pendingLeaves.length + pendingCorrections.length;
  int count(Presence p) => employees.where((e) => e.active && e.presence == p).length;

  /// Today's check-ins and check-outs, newest first, built from the attendance register.
  List<(String time, EmployeeRow who, String what, Color color)> get feed {
    final items = <(String, EmployeeRow, String, Color)>[];
    for (final e in employees) {
      final t = e.today;
      if (t == null) continue;
      if (s(t['checkIn']).isNotEmpty) {
        items.add((s(t['checkIn']), e, 'checked in (${s(t['workMode'], 'Office')})', Z.green));
      }
      if (s(t['checkOut']).isNotEmpty) items.add((s(t['checkOut']), e, 'checked out', Z.textMuted));
    }
    int minutes(String hhmm) {
      final m = RegExp(r'(\d{1,2}):(\d{2})\s*([AP]M)?', caseSensitive: false).firstMatch(hhmm);
      if (m == null) return 0;
      var h = int.parse(m.group(1)!) % 12;
      if ((m.group(3) ?? '').toUpperCase() == 'PM') h += 12;
      if (m.group(3) == null) h = int.parse(m.group(1)!);
      return h * 60 + int.parse(m.group(2)!);
    }

    items.sort((a, b) => minutes(b.$1).compareTo(minutes(a.$1)));
    return items;
  }

  static Future<AdminSnapshot> load() async {
    final me = HrmsApi.user!;
    final today = isoDate(DateTime.now());
    final results = await Future.wait<dynamic>([
      HrmsApi.list('/v1/employees'),
      HrmsApi.list('/v1/attendance', query: {'fromDate': today, 'toDate': today}),
      HrmsApi.list('/v1/leaves'),
      HrmsApi.list('/v1/attendance/regularizations').catchError((_) => <Map<String, dynamic>>[]),
    ]);
    final attendance = {
      for (final a in results[1] as List<Map<String, dynamic>>)
        if (s(a['workDate']) == today) s(a['employeeId']): a,
    };
    final leaves = results[2] as List<Map<String, dynamic>>;
    final onLeave = <String, Map<String, dynamic>>{
      for (final l in leaves)
        if (s(l['status']) == 'Approved' && s(l['startDate']).compareTo(today) <= 0 && s(l['endDate']).compareTo(today) >= 0)
          s(l['employeeId']): l,
    };
    final employees = [
      for (final e in results[0] as List<Map<String, dynamic>>)
        EmployeeRow(e, attendance[s(e['id'])], onLeave[s(e['id'])]),
    ]..sort((a, b) => a.name.toLowerCase().compareTo(b.name.toLowerCase()));
    final pendingLeaves = leaves.where((l) => s(l['status']) == 'Pending' && s(l['employeeId']) != me.employeeId).toList()
      ..sort((a, b) => s(b['createdAt']).compareTo(s(a['createdAt'])));
    final corrections = (results[3] as List<Map<String, dynamic>>)
        .where((r) => s(r['status'], 'Pending') == 'Pending' && s(r['employeeId']) != me.employeeId)
        .toList();
    return AdminSnapshot(employees, pendingLeaves, corrections, DateTime.now());
  }
}
