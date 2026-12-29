import 'package:flutter/material.dart';
import 'package:printing/printing.dart';

import '../core/hrms_api.dart';
import '../core/ui.dart';
import '../theme/zoho_theme.dart';

/// Payslips published by payroll. The PDF is the same file the dashboards download.
class PayslipsPage extends StatelessWidget {
  const PayslipsPage({super.key});

  Future<List<Map<String, dynamic>>> _load() async {
    final user = HrmsApi.user!;
    final rows = await HrmsApi.list('/v1/payroll/payslips', query: {'employeeId': user.employeeId});
    return rows.where((r) => s(r['employeeId']) == user.employeeId).toList();
  }

  @override
  Widget build(BuildContext context) {
    return Loader<List<Map<String, dynamic>>>(
      load: _load,
      builder: (context, rows, reload) => RefreshIndicator(
        onRefresh: reload,
        child: ListView(padding: const EdgeInsets.all(16), children: [
          const PageHeader('Payslips', subtitle: 'Released by payroll each month'),
          if (rows.isEmpty)
            const Padding(
              padding: EdgeInsets.only(top: 40),
              child: EmptyState(
                icon: Icons.receipt_long_outlined,
                title: 'No payslips yet',
                message: 'Your payslips appear here once payroll for the month is approved.',
              ),
            )
          else ...[
            _LatestCard(slip: rows.first),
            const SectionHeader('All payslips'),
            ZCard(
              padding: EdgeInsets.zero,
              child: Column(children: [
                for (final p in rows)
                  ListTile(
                    leading: IconTile(Icons.receipt_long_outlined, Z.green, size: 38),
                    title: Text(s(p['payPeriod']), style: const TextStyle(fontWeight: FontWeight.w700)),
                    subtitle: Text('Net ${fmtMoney(p['netSalary'])} · ${s(p['status'])}'),
                    trailing: const Icon(Icons.chevron_right),
                    onTap: () => Navigator.push(context, MaterialPageRoute(builder: (_) => PayslipDetailPage(slip: p))),
                  ),
              ]),
            ),
          ],
        ]),
      ),
    );
  }
}

class _LatestCard extends StatelessWidget {
  final Map<String, dynamic> slip;
  const _LatestCard({required this.slip});
  @override
  Widget build(BuildContext context) => Container(
        margin: const EdgeInsets.only(bottom: 12),
        padding: const EdgeInsets.all(18),
        decoration: BoxDecoration(gradient: Z.headerGradient, borderRadius: BorderRadius.circular(18)),
        child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
          Text('Latest · ${s(slip['payPeriod'])}', style: const TextStyle(color: Colors.white70)),
          const SizedBox(height: 6),
          Text(fmtMoney(slip['netSalary']),
              style: const TextStyle(color: Colors.white, fontSize: 30, fontWeight: FontWeight.w800)),
          const Text('Net pay', style: TextStyle(color: Colors.white70)),
          const SizedBox(height: 12),
          Row(children: [
            Expanded(child: _kv('Gross', fmtMoney(slip['grossSalary']))),
            Expanded(child: _kv('Deductions', fmtMoney(slip['totalDeductions']))),
          ]),
          const SizedBox(height: 12),
          FilledButton.icon(
            style: FilledButton.styleFrom(backgroundColor: Colors.white, foregroundColor: Z.primary),
            onPressed: () => downloadPayslip(context, slip),
            icon: const Icon(Icons.download_rounded),
            label: const Text('Download PDF'),
          ),
        ]),
      );

  Widget _kv(String k, String v) => Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
        Text(k, style: const TextStyle(color: Colors.white60, fontSize: 12)),
        Text(v, style: const TextStyle(color: Colors.white, fontWeight: FontWeight.w700, fontSize: 16)),
      ]);
}

Future<void> downloadPayslip(BuildContext context, Map<String, dynamic> slip) async {
  try {
    final bytes = await HrmsApi.bytes(s(slip['pdfUrl'], '/v1/payroll/payslips/${s(slip['id'])}/pdf'));
    final name = 'Payslip-${s(slip['payPeriod']).replaceAll(RegExp(r'[^A-Za-z0-9]+'), '-')}.pdf';
    await Printing.sharePdf(bytes: bytes, filename: name);
  } on ApiException catch (e) {
    if (context.mounted) showSnack(context, e.message, error: true);
  } catch (e) {
    if (context.mounted) showSnack(context, 'Could not open the payslip: $e', error: true);
  }
}

class PayslipDetailPage extends StatelessWidget {
  final Map<String, dynamic> slip;
  const PayslipDetailPage({super.key, required this.slip});

  Map<String, dynamic> _section(String key) {
    final b = slip['breakdown'];
    if (b is Map && b[key] is Map) return Map<String, dynamic>.from(b[key] as Map);
    return const {};
  }

  @override
  Widget build(BuildContext context) {
    final earnings = _section('earnings')..removeWhere((k, v) => n(v) == 0);
    final deductions = _section('deductions')..removeWhere((k, v) => n(v) == 0);
    return Scaffold(
      appBar: AppBar(title: Text(s(slip['payPeriod'], 'Payslip'))),
      body: ListView(padding: const EdgeInsets.all(16), children: [
        _LatestCard(slip: slip),
        if (earnings.isNotEmpty) ...[
          const SectionHeader('Earnings'),
          ZCard(child: Column(children: [for (final e in earnings.entries) _line(e.key, fmtMoney(e.value))])),
        ],
        if (deductions.isNotEmpty) ...[
          const SectionHeader('Deductions'),
          ZCard(child: Column(children: [for (final e in deductions.entries) _line(e.key, fmtMoney(e.value))])),
        ],
      ]),
    );
  }

  Widget _line(String k, String v) => Padding(
        padding: const EdgeInsets.symmetric(vertical: 6),
        child: Row(children: [
          Expanded(child: Text(k, style: const TextStyle(color: Z.textMuted))),
          Text(v, style: const TextStyle(fontWeight: FontWeight.w700)),
        ]),
      );
}
