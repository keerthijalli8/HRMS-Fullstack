import 'package:flutter/foundation.dart';

/// App-wide settings. Nothing here is business data: every record comes from the HRMS backend.
class AppConfig {
  static const appName = 'HRMS';

  /// Address of the shared HRMS backend (the same one the web dashboards use), ending in /api.
  /// Pass it when you build or run the app, for example:
  ///   flutter run --dart-define=HRMS_API_BASE_URL=http://192.168.1.20:5006/api
  /// Defaults: the Android emulator reaches your PC at 10.0.2.2; web and desktop use localhost.
  static String get apiBaseUrl {
    const configured = String.fromEnvironment('HRMS_API_BASE_URL');
    if (configured.isNotEmpty) return configured.replaceAll(RegExp(r'/+$'), '');
    if (!kIsWeb && defaultTargetPlatform == TargetPlatform.android) {
      return 'http://10.0.2.2:5006/api';
    }
    return 'http://localhost:5006/api';
  }

  /// Face recognition is switched off for now. Sign-in is email (or employee ID) and password.
  static const faceLoginEnabled = false;

  /// Attendance geofence policy. Office coordinates come from Organization > Locations in the
  /// dashboard; when HR has not set coordinates, check-in records the GPS position without a fence.
  static const geofenceRadiusMeters = 300;
  static const maximumLocationAccuracyMeters = 100;
  static const locationRequestTimeout = Duration(seconds: 15);
  static const maximumPositionAge = Duration(seconds: 30);
  static const locationAccuracyReadings = 2;

  /// How often open screens refresh from the server, so dashboard changes show up in the app.
  static const liveRefresh = Duration(seconds: 20);
}
