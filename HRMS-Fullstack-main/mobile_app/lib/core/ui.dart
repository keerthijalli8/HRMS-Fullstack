import 'dart:async';

import 'package:flutter/material.dart';
import 'package:intl/intl.dart';

import '../theme/zoho_theme.dart';
import 'app_config.dart';
import 'app_state.dart';
import 'hrms_api.dart';

final _dateFmt = DateFormat('d MMM yyyy');
final _shortFmt = DateFormat('d MMM');
final _dateTimeFmt = DateFormat('d MMM, h:mm a');
final _money = NumberFormat.currency(locale: 'en_IN', symbol: '₹', decimalDigits: 0);

String fmtDate(dynamic v) {
  final d = dt(v);
  return d == null ? s(v, '—') : _dateFmt.format(d);
}

String fmtShort(dynamic v) {
  final d = dt(v);
  return d == null ? s(v, '—') : _shortFmt.format(d);
}

String fmtDateTime(dynamic v) {
  final d = dt(v);
  return d == null ? s(v, '—') : _dateTimeFmt.format(d.isUtc ? d.toLocal() : d);
}

String fmtMoney(dynamic v) => _money.format(n(v));

String fmtDays(dynamic v) {
  final d = n(v);
  final text = d == d.roundToDouble() ? d.toInt().toString() : d.toStringAsFixed(1);
  return '$text ${d == 1 ? 'day' : 'days'}';
}

String dateRange(dynamic from, dynamic to) {
  if (s(from) == s(to) || s(to).isEmpty) return fmtDate(from);
  return '${fmtShort(from)} – ${fmtDate(to)}';
}

Color statusColor(String status) {
  final v = status.toLowerCase();
  if (v.contains('approv') || v.contains('present') || v.contains('paid') || v.contains('verified') ||
      v.contains('resolved') || v.contains('closed') || v.contains('published') || v.contains('active')) {
    return Z.green;
  }
  if (v.contains('reject') || v.contains('absent') || v.contains('cancel') || v.contains('revok') || v.contains('suspend')) {
    return Z.red;
  }
  if (v.contains('late') || v.contains('half')) return Z.orange;
  if (v.contains('leave') || v.contains('withdraw')) return Z.purple;
  if (v.contains('remote') || v.contains('wfh') || v.contains('progress')) return Z.primary;
  return Z.orange;
}

void showSnack(BuildContext context, String message, {bool error = false}) {
  ScaffoldMessenger.of(context)
    ..hideCurrentSnackBar()
    ..showSnackBar(SnackBar(content: Text(message), backgroundColor: error ? Z.red : null));
}

/// Runs a save against the backend, shows the result, and refreshes open screens.
Future<bool> runAction(BuildContext context, Future<void> Function() action, {String? success}) async {
  try {
    await action();
    notifyDataChanged();
    if (context.mounted && success != null) showSnack(context, success);
    return true;
  } on ApiException catch (e) {
    if (context.mounted) showSnack(context, e.message, error: true);
    return false;
  } catch (e) {
    if (context.mounted) showSnack(context, 'Something went wrong: $e', error: true);
    return false;
  }
}

/// Loads data from the backend and rebuilds when it arrives. Reloads after any saved change,
/// on pull-to-refresh, and every [AppConfig.liveRefresh] while visible, so the app shows what
/// the dashboards show.
class Loader<T> extends StatefulWidget {
  final Future<T> Function() load;
  final Widget Function(BuildContext context, T data, Future<void> Function() reload) builder;
  final bool live;
  const Loader({super.key, required this.load, required this.builder, this.live = true});
  @override
  State<Loader<T>> createState() => _LoaderState<T>();
}

class _LoaderState<T> extends State<Loader<T>> {
  T? _data;
  Object? _error;
  bool _loading = true;
  Timer? _timer;

  @override
  void initState() {
    super.initState();
    dataVersion.addListener(_reload);
    _reload();
    if (widget.live) _timer = Timer.periodic(AppConfig.liveRefresh, (_) => _reload(quiet: true));
  }

  @override
  void dispose() {
    dataVersion.removeListener(_reload);
    _timer?.cancel();
    super.dispose();
  }

  Future<void> _reload({bool quiet = false}) async {
    if (!mounted) return;
    if (!quiet && _data == null) setState(() => _loading = true);
    try {
      final value = await widget.load();
      if (!mounted) return;
      setState(() {
        _data = value;
        _error = null;
        _loading = false;
      });
    } catch (e) {
      if (!mounted) return;
      setState(() {
        if (!quiet || _data == null) _error = e;
        _loading = false;
      });
    }
  }

  @override
  Widget build(BuildContext context) {
    if (_loading && _data == null) return const Center(child: CircularProgressIndicator());
    if (_error != null && _data == null) {
      return ErrorPanel(message: '$_error', onRetry: _reload);
    }
    return widget.builder(context, _data as T, _reload);
  }
}

class ErrorPanel extends StatelessWidget {
  final String message;
  final VoidCallback onRetry;
  const ErrorPanel({super.key, required this.message, required this.onRetry});
  @override
  Widget build(BuildContext context) => Center(
        child: Padding(
          padding: const EdgeInsets.all(28),
          child: Column(mainAxisSize: MainAxisSize.min, children: [
            IconTile(Icons.cloud_off_rounded, Z.red, size: 60),
            const SizedBox(height: 14),
            const Text('Could not load', style: TextStyle(fontSize: 17, fontWeight: FontWeight.w800)),
            const SizedBox(height: 6),
            Text(message, textAlign: TextAlign.center, style: const TextStyle(color: Z.textMuted, height: 1.4)),
            const SizedBox(height: 16),
            OutlinedButton.icon(onPressed: onRetry, icon: const Icon(Icons.refresh), label: const Text('Try again')),
          ]),
        ),
      );
}

class PageHeader extends StatelessWidget {
  final String title;
  final String? subtitle;
  final Widget? trailing;
  const PageHeader(this.title, {super.key, this.subtitle, this.trailing});
  @override
  Widget build(BuildContext context) => Padding(
        padding: const EdgeInsets.fromLTRB(4, 4, 4, 14),
        child: Row(children: [
          Expanded(
            child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
              Text(title, style: const TextStyle(fontSize: 24, fontWeight: FontWeight.w800, letterSpacing: -.5)),
              if (subtitle != null) ...[
                const SizedBox(height: 3),
                Text(subtitle!, style: const TextStyle(color: Z.textMuted)),
              ],
            ]),
          ),
          if (trailing != null) trailing!,
        ]),
      );
}

class BalanceTile extends StatelessWidget {
  final String label;
  final double available;
  final double total;
  final Color color;
  const BalanceTile(this.label, this.available, this.total, this.color, {super.key});
  @override
  Widget build(BuildContext context) => Expanded(
        child: Container(
          padding: const EdgeInsets.all(12),
          decoration: BoxDecoration(color: Z.tint(color, .08), borderRadius: BorderRadius.circular(12)),
          child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
            Text(label, style: TextStyle(color: color, fontWeight: FontWeight.w700, fontSize: 12)),
            const SizedBox(height: 6),
            Text(available == available.roundToDouble() ? '${available.toInt()}' : available.toStringAsFixed(1),
                style: const TextStyle(fontSize: 22, fontWeight: FontWeight.w800)),
            Text('of ${total == total.roundToDouble() ? total.toInt() : total} left',
                style: const TextStyle(color: Z.textMuted, fontSize: 11.5)),
          ]),
        ),
      );
}

Future<String?> askText(BuildContext context,
    {required String title, String label = 'Comment', String? hint, int minLength = 0, String action = 'Submit'}) {
  final controller = TextEditingController();
  return showDialog<String>(
    context: context,
    builder: (ctx) => StatefulBuilder(
      builder: (ctx, setLocal) => AlertDialog(
        title: Text(title),
        content: TextField(
          controller: controller,
          autofocus: true,
          maxLines: 3,
          onChanged: (_) => setLocal(() {}),
          decoration: InputDecoration(labelText: label, hintText: hint),
        ),
        actions: [
          TextButton(onPressed: () => Navigator.pop(ctx), child: const Text('Cancel')),
          FilledButton(
            onPressed: controller.text.trim().length < minLength ? null : () => Navigator.pop(ctx, controller.text.trim()),
            child: Text(action),
          ),
        ],
      ),
    ),
  );
}

Future<bool> confirm(BuildContext context, String title, String message, {String action = 'Confirm', bool danger = false}) async {
  final ok = await showDialog<bool>(
    context: context,
    builder: (ctx) => AlertDialog(
      title: Text(title),
      content: Text(message),
      actions: [
        TextButton(onPressed: () => Navigator.pop(ctx, false), child: const Text('Cancel')),
        FilledButton(
          style: danger ? FilledButton.styleFrom(backgroundColor: Z.red) : null,
          onPressed: () => Navigator.pop(ctx, true),
          child: Text(action),
        ),
      ],
    ),
  );
  return ok ?? false;
}
