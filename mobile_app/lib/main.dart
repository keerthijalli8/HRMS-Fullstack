import 'package:flutter/material.dart';

import 'auth/login_page.dart';
import 'core/app_config.dart';
import 'core/hrms_api.dart';
import 'theme/zoho_theme.dart';

final navigatorKey = GlobalKey<NavigatorState>();

void main() {
  WidgetsFlutterBinding.ensureInitialized();
  // When the server ends the session (signed out by the admin, password changed, account
  // suspended), go back to sign-in with a clear message.
  HrmsApi.onSessionExpired = () {
    navigatorKey.currentState?.pushAndRemoveUntil(
      MaterialPageRoute(builder: (_) => const LoginPage(notice: 'Your session has ended. Please sign in again.')),
      (route) => false,
    );
  };
  runApp(const HrmsMobileApp());
}

class HrmsMobileApp extends StatelessWidget {
  const HrmsMobileApp({super.key});

  @override
  Widget build(BuildContext context) {
    return MaterialApp(
      title: AppConfig.appName,
      navigatorKey: navigatorKey,
      debugShowCheckedModeBanner: false,
      theme: buildZohoTheme(),
      home: const LoginPage(),
    );
  }
}
