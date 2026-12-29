import 'dart:async';
import 'dart:convert';

import 'package:flutter/foundation.dart';
import 'package:http/http.dart' as http;
import 'package:shared_preferences/shared_preferences.dart';

import 'app_config.dart';

/// Error from the HRMS backend, with the backend's own message.
class ApiException implements Exception {
  final int status;
  final String message;
  final String? code;
  const ApiException(this.status, this.message, {this.code});
  bool get isAuth => status == 401;
  @override
  String toString() => message;
}

/// The signed-in person, as the backend returns it from /v1/auth/me.
class SessionUser {
  final Map<String, dynamic> raw;
  const SessionUser(this.raw);

  String get userId => s(raw['id']);
  String get employeeId => s(raw['employeeId'] ?? raw['employee_id']);
  String get name => s(raw['name']);
  String get email => s(raw['email']);
  String get role => s(raw['role'], 'EMPLOYEE').toUpperCase().replaceAll(' ', '_').replaceAll('-', '_');
  String get department => s(raw['department']);
  String get designation => s(raw['designation']);
  String get phone => s(raw['phone']);
  String get companyName => s(raw['companyName']);
  String get joiningDate => s(raw['joiningDate']);
  Map<String, dynamic> get profile =>
      raw['profile'] is Map ? Map<String, dynamic>.from(raw['profile'] as Map) : <String, dynamic>{};
  bool get canCheckIn => raw['canCheckIn'] != false;
  bool get canCheckOut => raw['canCheckOut'] != false;

  String get firstName => name.isEmpty ? '' : name.split(RegExp(r'\s+')).first;
  String get initials => initialsOf(name);

  /// Company admins use the Admin side of the app. Everyone else (HR, Manager, Team Lead,
  /// IT Admin and Employee) uses the Employee side. The seven web dashboards stay separate.
  bool get isAdmin => adminRoles.contains(role);
  bool get isSuperAdmin => role == 'SUPER_ADMIN';
  /// Matches the backend: HR and Managers review their team's leave; a Team Lead sees only their own.
  bool get canApproveTeam => const {'HR', 'HR_ADMIN', 'MANAGER'}.contains(role);
  String get roleLabel => roleLabelOf(role);

  /// Per-employee app switches set by the admin (stored in the employee's profile in the database).
  Map<String, dynamic> get appAccess =>
      profile['appAccess'] is Map ? Map<String, dynamic>.from(profile['appAccess'] as Map) : <String, dynamic>{};
  bool moduleEnabled(String key) {
    final modules = appAccess['modules'];
    if (modules is! List) return true;
    return modules.map((e) => '$e').contains(key);
  }
}

const adminRoles = {'ADMIN', 'TENANT_ADMIN', 'ORG_ADMIN', 'ORGANIZATION_ADMIN', 'COMPANY_ADMIN'};

String roleLabelOf(String rawRole) {
  final role = rawRole.toUpperCase().replaceAll(' ', '_').replaceAll('-', '_');
  if (adminRoles.contains(role)) return 'Admin';
  return switch (role) {
    'SUPER_ADMIN' => 'Super Admin',
    'HR' || 'HR_ADMIN' => 'HR',
    'IT_ADMIN' => 'IT Admin',
    'MANAGER' => 'Manager',
    'TEAM_LEAD' => 'Team Lead',
    _ => 'Employee',
  };
}

String initialsOf(String name) {
  final parts = name.split(RegExp(r'\s+')).where((p) => p.isNotEmpty).toList();
  if (parts.isEmpty) return '?';
  return parts.take(2).map((p) => p[0].toUpperCase()).join();
}

/// Client for the shared HRMS backend. Every screen reads and writes through this class.
class HrmsApi {
  static const _tokenKey = 'hrms_access_token';
  static const _refreshKey = 'hrms_refresh_token';
  static String? _token;
  static String? _refresh;
  static SessionUser? _user;
  static final ValueNotifier<SessionUser?> session = ValueNotifier<SessionUser?>(null);

  /// Called when the server ends the session (signed out elsewhere, suspended, password changed).
  static VoidCallback? onSessionExpired;

  static SessionUser? get user => _user;
  static bool get signedIn => _token != null && _user != null;
  static String get baseUrl => AppConfig.apiBaseUrl;

  /// Paths are written like the web app's: "/v1/attendance", "/me/attendance-status", "/admin/...".
  static Uri _uri(String path, [Map<String, dynamic>? query]) {
    var clean = path.startsWith('/') ? path : '/$path';
    if (clean.startsWith('/api/')) clean = clean.substring(4);
    final full = Uri.parse('$baseUrl$clean');
    if (query == null || query.isEmpty) return full;
    return full.replace(queryParameters: {
      ...full.queryParameters,
      for (final e in query.entries)
        if (e.value != null && '${e.value}'.isNotEmpty) e.key: '${e.value}',
    });
  }

  static Map<String, String> _headers({bool json = true}) => {
        if (json) 'Content-Type': 'application/json',
        'Accept': 'application/json',
        if (_token != null) 'Authorization': 'Bearer $_token',
      };

  static Future<http.Response> _send(String method, Uri uri, {Object? body}) async {
    final request = http.Request(method, uri)..headers.addAll(_headers());
    if (body != null) request.body = jsonEncode(body);
    try {
      final streamed = await request.send().timeout(const Duration(seconds: 25));
      return await http.Response.fromStream(streamed);
    } on TimeoutException {
      throw const ApiException(0, 'The server did not answer in time. Check your connection and try again.');
    } catch (_) {
      throw ApiException(0, 'Cannot reach the HRMS server at $baseUrl. Check the server address and your network.');
    }
  }

  static dynamic _decode(http.Response res) {
    if (res.bodyBytes.isEmpty) return <String, dynamic>{};
    try {
      return jsonDecode(utf8.decode(res.bodyBytes));
    } catch (_) {
      return <String, dynamic>{'message': res.body};
    }
  }

  static String _messageOf(dynamic data, int status) {
    if (data is Map) {
      final m = data['message'] ?? data['error'] ?? data['detail'];
      if (m is String && m.trim().isNotEmpty) return m;
      if (m is List && m.isNotEmpty && m.first is Map) return '${(m.first as Map)['msg'] ?? 'Request failed.'}';
    }
    return 'Request failed ($status).';
  }

  static Future<dynamic> _request(String method, String path,
      {Map<String, dynamic>? query, Object? body, bool retry = true}) async {
    final res = await _send(method, _uri(path, query), body: body);
    if (res.statusCode == 401 && retry && _refresh != null && !path.contains('/auth/')) {
      if (await _tryRefresh()) return _request(method, path, query: query, body: body, retry: false);
    }
    final data = _decode(res);
    if (res.statusCode >= 400) {
      if (res.statusCode == 401 && !path.contains('/auth/login')) {
        await _clear();
        onSessionExpired?.call();
      }
      throw ApiException(res.statusCode, _messageOf(data, res.statusCode),
          code: data is Map ? data['code']?.toString() : null);
    }
    return data;
  }

  static Future<bool> _tryRefresh() async {
    try {
      final res = await _send('POST', _uri('/v1/auth/refresh'), body: {'refreshToken': _refresh});
      if (res.statusCode >= 400) return false;
      final data = _decode(res);
      if (data is! Map || data['accessToken'] == null) return false;
      _token = '${data['accessToken']}';
      if (data['refreshToken'] != null) _refresh = '${data['refreshToken']}';
      final prefs = await SharedPreferences.getInstance();
      await prefs.setString(_tokenKey, _token!);
      if (_refresh != null) await prefs.setString(_refreshKey, _refresh!);
      return true;
    } catch (_) {
      return false;
    }
  }

  // ---- generic calls -----------------------------------------------------------------------

  static Future<dynamic> get(String path, {Map<String, dynamic>? query}) => _request('GET', path, query: query);
  static Future<dynamic> post(String path, [Object? body]) => _request('POST', path, body: body ?? const {});
  static Future<dynamic> put(String path, [Object? body]) => _request('PUT', path, body: body ?? const {});
  static Future<dynamic> patch(String path, [Object? body]) => _request('PATCH', path, body: body ?? const {});
  static Future<dynamic> delete(String path) => _request('DELETE', path);

  /// Returns the list in `data` of a list endpoint (empty list when there is none).
  static Future<List<Map<String, dynamic>>> list(String path, {Map<String, dynamic>? query}) async {
    final res = await get(path, query: query);
    final data = res is Map ? (res['data'] ?? res['items'] ?? res['rows']) : res;
    if (data is List) return data.whereType<Map>().map((e) => Map<String, dynamic>.from(e)).toList();
    return <Map<String, dynamic>>[];
  }

  /// Returns the object in `data` (or the whole body when it has no `data`).
  static Future<Map<String, dynamic>> object(String path, {Map<String, dynamic>? query}) async {
    final res = await get(path, query: query);
    if (res is Map && res['data'] is Map) return Map<String, dynamic>.from(res['data'] as Map);
    if (res is Map) return Map<String, dynamic>.from(res);
    return <String, dynamic>{};
  }

  /// Downloads a file (payslip PDF, document) with the signed-in session.
  static Future<Uint8List> bytes(String path) async {
    final res = await http.get(_uri(path), headers: _headers(json: false)).timeout(const Duration(seconds: 40));
    if (res.statusCode >= 400) throw ApiException(res.statusCode, _messageOf(_decode(res), res.statusCode));
    return res.bodyBytes;
  }

  // ---- session -----------------------------------------------------------------------------

  static Future<SessionUser> login(String identifier, String password) async {
    final data = await _request('POST', '/v1/auth/login',
        body: {'identifier': identifier.trim(), 'password': password}, retry: false);
    final map = data is Map ? data : const {};
    final access = map['accessToken'] ?? map['token'];
    if (access == null) throw const ApiException(500, 'The server did not return a session.');
    _token = '$access';
    _refresh = map['refreshToken']?.toString();
    final prefs = await SharedPreferences.getInstance();
    await prefs.setString(_tokenKey, _token!);
    if (_refresh != null) await prefs.setString(_refreshKey, _refresh!);
    return loadProfile();
  }

  static Future<SessionUser> loadProfile() async {
    final data = await get('/v1/auth/me');
    final raw = data is Map && data['user'] is Map ? Map<String, dynamic>.from(data['user'] as Map) : <String, dynamic>{};
    _user = SessionUser(raw);
    session.value = _user;
    return _user!;
  }

  static Future<bool> restoreSession() async {
    final prefs = await SharedPreferences.getInstance();
    _token = prefs.getString(_tokenKey);
    _refresh = prefs.getString(_refreshKey);
    if (_token == null) return false;
    try {
      await loadProfile();
      return true;
    } catch (_) {
      await _clear();
      return false;
    }
  }

  static Future<void> logout() async {
    try {
      if (_token != null) {
        await _request('POST', '/v1/auth/logout', body: {'refreshToken': _refresh}, retry: false);
      }
    } catch (_) {
      // Signing out on the phone still works when the server cannot be reached.
    }
    await _clear();
  }

  static Future<void> _clear() async {
    _token = null;
    _refresh = null;
    _user = null;
    session.value = null;
    final prefs = await SharedPreferences.getInstance();
    await prefs.remove(_tokenKey);
    await prefs.remove(_refreshKey);
  }
}

/// Reads a backend value as text ('' when missing).
String s(dynamic v, [String fallback = '']) {
  if (v == null) return fallback;
  final text = '$v'.trim();
  return text.isEmpty || text == 'null' ? fallback : text;
}

/// Reads a backend value as a number (0 when missing).
double n(dynamic v) {
  if (v is num) return v.toDouble();
  return double.tryParse('${v ?? ''}') ?? 0;
}

/// Reads a backend date or date-time (null when missing).
DateTime? dt(dynamic v) {
  final text = s(v);
  if (text.isEmpty) return null;
  return DateTime.tryParse(text.contains(' ') && !text.contains('T') ? text.replaceFirst(' ', 'T') : text);
}

String isoDate(DateTime d) =>
    '${d.year.toString().padLeft(4, '0')}-${d.month.toString().padLeft(2, '0')}-${d.day.toString().padLeft(2, '0')}';
