import 'package:flutter/material.dart';

import '../admin/admin_shell.dart';
import '../core/app_config.dart';
import '../core/hrms_api.dart';
import '../employee/employee_shell.dart';
import '../theme/zoho_theme.dart';

/// Sign-in for every role. The backend decides who the person is; the app then opens the
/// Admin side for company admins and the Employee side for everyone else.
class LoginPage extends StatefulWidget {
  final String? notice;
  const LoginPage({super.key, this.notice});
  @override
  State<LoginPage> createState() => _LoginPageState();
}

class _LoginPageState extends State<LoginPage> {
  final _id = TextEditingController();
  final _password = TextEditingController();
  bool _busy = false, _obscure = true, _restoring = true;
  String? _error;

  @override
  void initState() {
    super.initState();
    _error = widget.notice;
    _restore();
  }

  Future<void> _restore() async {
    final ok = await HrmsApi.restoreSession();
    if (!mounted) return;
    setState(() => _restoring = false);
    if (ok) _open();
  }

  Future<void> _login() async {
    if (_id.text.trim().isEmpty || _password.text.isEmpty) {
      setState(() => _error = 'Enter your work email or employee ID and your password.');
      return;
    }
    setState(() {
      _busy = true;
      _error = null;
    });
    try {
      await HrmsApi.login(_id.text, _password.text);
      if (mounted) _open();
    } on ApiException catch (e) {
      if (mounted) setState(() => _error = e.message);
    } finally {
      if (mounted) setState(() => _busy = false);
    }
  }

  void _open() {
    final user = HrmsApi.user;
    if (user == null) return;
    if (user.isSuperAdmin) {
      HrmsApi.logout();
      setState(() => _error = 'The Super Admin works in the web portal. Please sign in there.');
      return;
    }
    final Widget home = user.isAdmin ? const AdminShell() : const EmployeeShell();
    Navigator.of(context).pushReplacement(MaterialPageRoute(builder: (_) => home));
  }

  @override
  void dispose() {
    _id.dispose();
    _password.dispose();
    super.dispose();
  }

  @override
  Widget build(BuildContext context) {
    return Scaffold(
      body: SafeArea(
        child: Center(
          child: SingleChildScrollView(
            padding: const EdgeInsets.all(24),
            child: ConstrainedBox(
              constraints: const BoxConstraints(maxWidth: 440),
              child: Column(crossAxisAlignment: CrossAxisAlignment.stretch, children: [
                const SizedBox(height: 24),
                Container(
                  width: 64,
                  height: 64,
                  alignment: Alignment.center,
                  decoration: BoxDecoration(gradient: Z.headerGradient, borderRadius: BorderRadius.circular(18)),
                  child: const Icon(Icons.apartment_rounded, color: Colors.white, size: 34),
                ),
                const SizedBox(height: 22),
                const Text('Sign in', style: TextStyle(fontSize: 28, fontWeight: FontWeight.w800, letterSpacing: -.6)),
                const SizedBox(height: 6),
                const Text('Use the same work email and password as the web portal.',
                    style: TextStyle(color: Z.textMuted)),
                const SizedBox(height: 26),
                TextField(
                  key: const Key('login-id'),
                  controller: _id,
                  keyboardType: TextInputType.emailAddress,
                  autofillHints: const [AutofillHints.username],
                  textInputAction: TextInputAction.next,
                  decoration: const InputDecoration(labelText: 'Work email or employee ID', prefixIcon: Icon(Icons.person_outline)),
                ),
                const SizedBox(height: 14),
                TextField(
                  key: const Key('login-password'),
                  controller: _password,
                  obscureText: _obscure,
                  autofillHints: const [AutofillHints.password],
                  onSubmitted: (_) => _login(),
                  decoration: InputDecoration(
                    labelText: 'Password',
                    prefixIcon: const Icon(Icons.lock_outline),
                    suffixIcon: IconButton(
                      tooltip: _obscure ? 'Show password' : 'Hide password',
                      onPressed: () => setState(() => _obscure = !_obscure),
                      icon: Icon(_obscure ? Icons.visibility_outlined : Icons.visibility_off_outlined),
                    ),
                  ),
                ),
                if (_error != null) ...[
                  const SizedBox(height: 14),
                  Container(
                    padding: const EdgeInsets.all(12),
                    decoration: BoxDecoration(color: Z.redLight, borderRadius: BorderRadius.circular(12)),
                    child: Row(crossAxisAlignment: CrossAxisAlignment.start, children: [
                      const Icon(Icons.error_outline, color: Z.red, size: 20),
                      const SizedBox(width: 8),
                      Expanded(child: Text(_error!, style: const TextStyle(color: Z.red, height: 1.35))),
                    ]),
                  ),
                ],
                const SizedBox(height: 22),
                FilledButton(
                  key: const Key('login-submit'),
                  onPressed: _busy || _restoring ? null : _login,
                  style: FilledButton.styleFrom(minimumSize: const Size.fromHeight(54)),
                  child: _busy || _restoring
                      ? const SizedBox(width: 20, height: 20, child: CircularProgressIndicator(strokeWidth: 2, color: Colors.white))
                      : const Text('Sign in'),
                ),
                const SizedBox(height: 18),
                Text(
                  AppConfig.faceLoginEnabled ? '' : 'Face recognition sign-in is turned off for now.',
                  textAlign: TextAlign.center,
                  style: const TextStyle(fontSize: 11.5, color: Z.textFaint),
                ),
                const SizedBox(height: 4),
                Text('Server: ${HrmsApi.baseUrl}',
                    textAlign: TextAlign.center, style: const TextStyle(fontSize: 11, color: Z.textFaint)),
              ]),
            ),
          ),
        ),
      ),
    );
  }
}
