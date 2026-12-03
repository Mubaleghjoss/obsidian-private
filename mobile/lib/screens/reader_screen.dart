import 'package:flutter/material.dart';
import 'package:flutter/services.dart';
import 'package:open_filex/open_filex.dart';
import 'package:share_plus/share_plus.dart';

import '../models/doc_entry.dart';
import 'note_editor_screen.dart';

class ReaderScreen extends StatefulWidget {
  final DocEntry entry;
  final String initialQuery;
  final VoidCallback? onChanged;

  const ReaderScreen({
    super.key,
    required this.entry,
    this.initialQuery = '',
    this.onChanged,
  });

  @override
  State<ReaderScreen> createState() => _ReaderScreenState();
}

class _ReaderScreenState extends State<ReaderScreen> {
  late DocEntry _entry;
  bool _showFind = false;
  late TextEditingController _findCtrl;
  String _findQuery = '';

  @override
  void initState() {
    super.initState();
    _entry = widget.entry;
    _findQuery = widget.initialQuery.trim();
    _findCtrl = TextEditingController(text: _findQuery);
  }

  @override
  void dispose() {
    _findCtrl.dispose();
    super.dispose();
  }

  Future<void> _shareFile() async {
    await SharePlus.instance.share(
      ShareParams(
        files: [XFile(_entry.path)],
        text: _entry.title,
      ),
    );
  }

  Future<void> _openNative() async {
    final res = await OpenFilex.open(_entry.path);
    if (!mounted) return;
    if (res.type != ResultType.done) {
      ScaffoldMessenger.of(context).showSnackBar(
        SnackBar(content: Text('Tidak dapat membuka berkas: ${res.message}')),
      );
    }
  }

  Future<void> _copyText() async {
    await Clipboard.setData(ClipboardData(text: _entry.content));
    if (!mounted) return;
    ScaffoldMessenger.of(context).showSnackBar(
      const SnackBar(content: Text('Isi teks disalin ke clipboard')),
    );
  }

  Future<void> _editNote() async {
    final updated = await Navigator.of(context).push<DocEntry>(
      MaterialPageRoute(builder: (_) => NoteEditorScreen(existing: _entry)),
    );
    if (updated != null && mounted) {
      setState(() => _entry = updated);
      widget.onChanged?.call();
    }
  }

  @override
  Widget build(BuildContext context) {
    final theme = Theme.of(context);
    final cs = theme.colorScheme;
    final catColor = _entry.categoryColor(theme.brightness);

    return Scaffold(
      appBar: AppBar(
        titleSpacing: 0,
        title: Column(
          crossAxisAlignment: CrossAxisAlignment.start,
          children: [
            Text(
              _entry.title,
              maxLines: 1,
              overflow: TextOverflow.ellipsis,
              style: theme.textTheme.titleMedium?.copyWith(fontWeight: FontWeight.w600),
            ),
            Text(
              '${_entry.categoryLabel} · ${_entry.folder} · ${_entry.formattedSize}',
              maxLines: 1,
              overflow: TextOverflow.ellipsis,
              style: theme.textTheme.bodySmall?.copyWith(color: cs.onSurfaceVariant),
            ),
          ],
        ),
        actions: [
          IconButton(
            tooltip: 'Cari di dokumen',
            icon: Icon(_showFind ? Icons.search_off : Icons.search),
            onPressed: () => setState(() => _showFind = !_showFind),
          ),
          if (_entry.isLocalNote)
            IconButton(
              tooltip: 'Edit catatan',
              icon: const Icon(Icons.edit_outlined),
              onPressed: _editNote,
            ),
          IconButton(
            tooltip: 'Bagikan berkas',
            icon: const Icon(Icons.share_outlined),
            onPressed: _shareFile,
          ),
          PopupMenuButton<String>(
            onSelected: (v) {
              if (v == 'open') _openNative();
              if (v == 'copy') _copyText();
            },
            itemBuilder: (_) => const [
              PopupMenuItem(value: 'open', child: Text('Buka di aplikasi asli')),
              PopupMenuItem(value: 'copy', child: Text('Salin semua teks')),
            ],
          ),
        ],
      ),
      body: Column(
        children: [
          if (_showFind)
            Padding(
              padding: const EdgeInsets.fromLTRB(16, 4, 16, 10),
              child: TextField(
                controller: _findCtrl,
                autofocus: true,
                decoration: InputDecoration(
                  hintText: 'Cari kata di dalam dokumen…',
                  prefixIcon: const Icon(Icons.search, size: 20),
                  suffixIcon: _findQuery.isEmpty
                      ? null
                      : IconButton(
                          icon: const Icon(Icons.close, size: 18),
                          onPressed: () {
                            _findCtrl.clear();
                            setState(() => _findQuery = '');
                          },
                        ),
                ),
                onChanged: (v) => setState(() => _findQuery = v.trim()),
              ),
            ),
          const Divider(),
          Expanded(
            child: _entry.content.trim().isEmpty
                ? Center(
                    child: Padding(
                      padding: const EdgeInsets.all(24),
                      child: Column(
                        mainAxisSize: MainAxisSize.min,
                        children: [
                          Icon(_entry.categoryIcon, size: 44, color: catColor),
                          const SizedBox(height: 12),
                          Text(
                            'Teks tidak dapat diekstrak dari berkas ini (mungkin PDF hasil scan gambar).',
                            textAlign: TextAlign.center,
                            style: theme.textTheme.bodyMedium?.copyWith(
                              color: cs.onSurfaceVariant,
                            ),
                          ),
                          const SizedBox(height: 16),
                          FilledButton.icon(
                            onPressed: _openNative,
                            icon: const Icon(Icons.open_in_new),
                            label: const Text('Buka di Aplikasi Bawaan'),
                          ),
                        ],
                      ),
                    ),
                  )
                : SelectionArea(
                    child: SingleChildScrollView(
                      padding: const EdgeInsets.fromLTRB(18, 16, 18, 32),
                      child: _HighlightedText(
                        text: _entry.content,
                        query: _findQuery,
                        baseStyle: theme.textTheme.bodyLarge?.copyWith(
                          height: 1.6,
                          fontSize: 15.5,
                        ),
                        highlightColor: cs.primaryContainer,
                      ),
                    ),
                  ),
          ),
        ],
      ),
    );
  }
}

class _HighlightedText extends StatelessWidget {
  final String text;
  final String query;
  final TextStyle? baseStyle;
  final Color highlightColor;

  const _HighlightedText({
    required this.text,
    required this.query,
    required this.baseStyle,
    required this.highlightColor,
  });

  @override
  Widget build(BuildContext context) {
    if (query.isEmpty) {
      return Text(text, style: baseStyle);
    }
    final lower = text.toLowerCase();
    final qLower = query.toLowerCase();
    final spans = <TextSpan>[];
    var start = 0;
    while (true) {
      final idx = lower.indexOf(qLower, start);
      if (idx < 0) {
        if (start < text.length) {
          spans.add(TextSpan(text: text.substring(start)));
        }
        break;
      }
      if (idx > start) {
        spans.add(TextSpan(text: text.substring(start, idx)));
      }
      spans.add(
        TextSpan(
          text: text.substring(idx, idx + query.length),
          style: TextStyle(
            backgroundColor: highlightColor,
            fontWeight: FontWeight.w600,
          ),
        ),
      );
      start = idx + query.length;
    }
    return Text.rich(TextSpan(style: baseStyle, children: spans));
  }
}
