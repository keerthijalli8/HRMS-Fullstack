import 'package:flutter/material.dart';

import '../core/app_config.dart';
import '../core/app_state.dart';
import '../core/hrms_api.dart';
import '../core/services.dart';
import '../core/ui.dart';

/// Today's attendance for the signed-in person, straight from the backend.
class TodayAttendance {
  final Map<String, dynamic>? record;
  final Map<String, dynamic> eligibility;
  const TodayAttendance(this.record, this.eligibility);

  bool get checkedIn => record != null && s(record!['checkIn']).isNotEmpty && s(record!['checkOut']).isEmpty;
  bool get checkedOut => record != null && s(record!['checkOut']).isNotEmpty;
  bool get onBreak => record != null && record!['activeBreak'] != null;
  bool get allowed => eligibility['allowed'] != false;
  String get blockedMessage => s(eligibility['message'], 'Check-in is restricted for your account.');
  String get checkIn => s(record?['checkIn']);
  String get checkOut => s(record?['checkOut']);
  String get workMode => s(record?['workMode'], 'Office');
  int get breakMinutes => n(record?['breakMinutes']).round();

  static Future<TodayAttendance> load() async {
    final user = HrmsApi.user!;
    final today = isoDate(DateTime.now());
    final results = await Future.wait([
      HrmsApi.list('/v1/attendance', query: {'employeeId': user.employeeId, 'fromDate': today, 'toDate': today}),
      HrmsApi.object('/me/attendance-status').catchError((_) => <String, dynamic>{}),
    ]);
    final rows = results[0] as List<Map<String, dynamic>>;
    final mine = rows.where((r) => s(r['employeeId']) == user.employeeId && s(r['workDate']) == today).toList();
    return TodayAttendance(mine.isEmpty ? null : mine.first, results[1] as Map<String, dynamic>);
  }
}

/// Takes a fresh GPS reading. Returns null (and explains why) when the phone cannot give one.
Future<LocationSnapshot?> _readLocation(BuildContext context) async {
  final service = AppServices.location;
  try {
    if (!service.loaded) await service.loadWorkLocations();
  } catch (_) {
    // Without the location list the reading is still recorded, just not compared to an office.
  }
  try {
    final snap = await service.getCurrentLocation();
    latestLocationSnapshot.value = snap;
    return snap;
  } on LocationException catch (e) {
    if (context.mounted) {
      final go = await confirm(context, 'Location not available',
          '${e.message}\n\nYou can check in without a location. HR will see that no location was shared.',
          action: 'Continue without location');
      if (!go) throw const _Cancelled();
    }
    return null;
  }
}

class _Cancelled implements Exception {
  const _Cancelled();
}

Future<bool> punchIn(BuildContext context, {required String workMode}) async {
  try {
    final snap = await _readLocation(context);
    if (!context.mounted) return false;
    if (snap != null &&
        workMode == 'Office' &&
        AppServices.location.geofenceConfigured &&
        !snap.inside) {
      final remote = await confirm(
        context,
        'You are outside the office area',
        'You are ${snap.distance.round()} m from ${snap.nearestLocationName} '
            '(allowed: ${AppConfig.geofenceRadiusMeters} m). Check in as Remote instead?',
        action: 'Check in as Remote',
      );
      if (!remote) return false;
      workMode = 'Remote';
    }
    if (!context.mounted) return false;
    return await runAction(
      context,
      () => HrmsApi.post('/v1/attendance/punch-in', {
        'workMode': workMode,
        if (snap != null) 'location': locationPayload(snap),
      }),
      success: 'Checked in ($workMode).',
    );
  } on _Cancelled {
    return false;
  }
}

Future<bool> punchOut(BuildContext context) async {
  if (!await confirm(context, 'Check out?', 'This ends your working day in the attendance register.', action: 'Check out')) {
    return false;
  }
  try {
    if (!context.mounted) return false;
    final snap = await _readLocation(context);
    if (!context.mounted) return false;
    return await runAction(
      context,
      () => HrmsApi.post('/v1/attendance/punch-out', {if (snap != null) 'location': locationPayload(snap)}),
      success: 'Checked out.',
    );
  } on _Cancelled {
    return false;
  }
}

Future<bool> toggleBreak(BuildContext context, bool onBreak) => runAction(
      context,
      () => HrmsApi.post(onBreak ? '/v1/attendance/break-end' : '/v1/attendance/break-start', const {}),
      success: onBreak ? 'Break ended.' : 'Break started.',
    );
