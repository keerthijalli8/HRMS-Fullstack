import 'package:flutter/material.dart';
import 'package:printing/printing.dart';

import '../core/hrms_api.dart';
import '../core/ui.dart';
import '../theme/zoho_theme.dart';

/// Documents HR has shared with the person, and the ones they uploaded on the web portal.
class DocumentsPage extends StatelessWidget {
  const DocumentsPage({super.key});

  Future<List<Map<String, dynamic>>> _load() async {
    final user = HrmsApi.user!;
    final rows = await HrmsApi.list('/v1/documents', query: {'employeeId': user.employeeId});
    return rows.where((r) => s(r['employeeId']) == user.employeeId).toList()
      ..sort((a, b) => s(b['createdAt']).compareTo(s(a['createdAt'])));
  }

  Future<void> _open(BuildContext context, Map<String, dynamic> doc) async {
    try {
      final bytes = await HrmsApi.bytes('/v1/documents/${s(doc['id'])}/file');
      await Printing.sharePdf(bytes: bytes, filename: s(doc['fileName'], 'document.pdf'));
    } on ApiException catch (e) {
      if (context.mounted) showSnack(context, e.message, error: true);
    } catch (e) {
      if (context.mounted) showSnack(context, 'Could not open the document: $e', error: true);
    }
  }

  @override
  Widget build(BuildContext context) {
    return Loader<List<Map<String, dynamic>>>(
      load: _load,
      builder: (context, rows, reload) => RefreshIndicator(
        onRefresh: reload,
        child: ListView(padding: const EdgeInsets.all(16), children: [
          const PageHeader('Documents', subtitle: 'Letters, policies and your uploads'),
          if (rows.isEmpty)
            const Padding(
              padding: EdgeInsets.only(top: 40),
              child: EmptyState(
                icon: Icons.folder_open_outlined,
                title: 'No documents yet',
                message: 'Documents shared by HR, and the ones you upload on the web portal, appear here.',
              ),
            )
          else
            ZCard(
              padding: EdgeInsets.zero,
              child: Column(children: [
                for (final d in rows)
                  ListTile(
                    leading: IconTile(Icons.description_outlined, Z.primary, size: 38),
                    title: Text(s(d['name'], s(d['fileName'])), style: const TextStyle(fontWeight: FontWeight.w700)),
                    subtitle: Text([s(d['category']), fmtDate(d['uploadDate']), s(d['formattedSize'])]
                        .where((e) => e.isNotEmpty && e != '—')
                        .join(' · ')),
                    trailing: Row(mainAxisSize: MainAxisSize.min, children: [
                      StatusPill(s(d['status'], 'Uploaded'), statusColor(s(d['status'], 'Uploaded'))),
                      if (d['hasFileContent'] == true)
                        IconButton(
                          tooltip: 'Open',
                          onPressed: () => _open(context, d),
                          icon: const Icon(Icons.download_rounded),
                        ),
                    ]),
                  ),
              ]),
            ),
        ]),
      ),
    );
  }
}
