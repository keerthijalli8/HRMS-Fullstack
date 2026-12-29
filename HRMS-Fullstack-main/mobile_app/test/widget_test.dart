import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:shared_preferences/shared_preferences.dart';
import 'package:technomold_employee/core/hrms_api.dart';
import 'package:technomold_employee/main.dart';

void main() {
  testWidgets('app opens on email and password sign-in (face login off)', (tester) async {
    SharedPreferences.setMockInitialValues({});
    await tester.pumpWidget(const HrmsMobileApp());
    await tester.pumpAndSettle();
    expect(find.text('Sign in'), findsWidgets);
    expect(find.byKey(const Key('login-id')), findsOneWidget);
    expect(find.byKey(const Key('login-password')), findsOneWidget);
    expect(find.text('Face recognition sign-in is turned off for now.'), findsOneWidget);
  });

  test('only company admins get the Admin side of the app', () {
    for (final role in ['ADMIN', 'TENANT_ADMIN', 'Tenant Admin']) {
      expect(SessionUser({'role': role}).isAdmin, isTrue, reason: role);
    }
    for (final role in ['EMPLOYEE', 'TEAM_LEAD', 'MANAGER', 'HR', 'IT_ADMIN']) {
      expect(SessionUser({'role': role}).isAdmin, isFalse, reason: role);
    }
    expect(SessionUser({'role': 'SUPER_ADMIN'}).isSuperAdmin, isTrue);
  });

  test('team leave approvals follow the backend (HR and Manager only)', () {
    expect(SessionUser({'role': 'MANAGER'}).canApproveTeam, isTrue);
    expect(SessionUser({'role': 'HR'}).canApproveTeam, isTrue);
    expect(SessionUser({'role': 'TEAM_LEAD'}).canApproveTeam, isFalse);
  });

  test('admin module switches are read from the profile', () {
    final u = SessionUser({
      'role': 'EMPLOYEE',
      'profile': {
        'appAccess': {'modules': ['attendance', 'leave']}
      }
    });
    expect(u.moduleEnabled('attendance'), isTrue);
    expect(u.moduleEnabled('payslips'), isFalse);
    expect(SessionUser({'role': 'EMPLOYEE'}).moduleEnabled('payslips'), isTrue);
  });
}
