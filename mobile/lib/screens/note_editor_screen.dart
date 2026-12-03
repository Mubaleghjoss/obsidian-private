import 'dart:async';

import 'package:flutter/material.dart';
import 'package:share_plus/share_plus.dart';

import '../models/doc_entry.dart';
import '../services/vault_database.dart';

class NoteEditorScreen extends StatefulWidget {
  final DocEntry? existing;

  const NoteEditorScreen({super.key, this.existing});

  @override
  State<NoteEditorScreen> createState() => _NoteEditorScreenState();
}

class _NoteEditorScreenState extends State<NoteEditorScreen> {
  late TextEditingController _titleCtrl;
  late TextEditingController _bodyCtrl;
  String? _currentPath;
  DocEntry? _lastSavedEntry;
  Timer? _autoSaveTimer;
  String _saveState = 'Tersimpan';
  bool _dirty = false;

  @override
  void initState() {
    super.initState();
    final ex = widget.existing;
    _currentPath = ex?.path;
    _lastSavedEntry = ex;
    _titleCtrl = TextEditingController(text: ex?.title ?? '');
    _bodyCtrl = TextEditingController(text: _stripHeading(ex?.content ?? '', ex?.title ?? ''));
  }

  String _stripHeading(String content, String title) {
    final trimmed = content.trimLeft();
    final prefix = '# $title';
    if (title.isNotEmpty && trimmed.startsWith(prefix)) {
      return trimmed.substring(prefix.length).trimLeft();
    }
    return content;
  }

  @override
  void dispose() {
    _autoSaveTimer?.cancel();
    _titleCtrl.dispose();
    _bodyCtrl.dispose();
    super.dispose();
  }

  void _scheduleSave() {
    _dirty = true;
    setState(() => _saveState = 'Menyimpan…');
    _autoSaveTimer?.cancel();
    _autoSaveTimer = Timer(const Duration(milliseconds: 650), _saveNow);
  }

  Future<DocEntry?> _saveNow() async {
    final title = _titleCtrl.text.trim();
    final body = _bodyCtrl.text;
    if (title.isEmpty && body.trim().isEmpty && _currentPath == null) {
      if (mounted) setState(() => _saveState = 'Draft kosong');
      return null;
    }
    final saved = await VaultDatabase.instance.saveLocalNote(
      existingPath: _currentPath,
      title: title.isEmpty ? 'Catatan Cepat' : title,
      body: body,
    );
    _currentPath = saved.path;
    _lastSavedEntry = saved;
    _dirty = false;
    if (mounted) setState(() => _saveState = 'Tersimpan otomatis');
    return saved;
  }

  void _insertSnippet(String snippet) {
    final sel = _bodyCtrl.selection;
    final text = _bodyCtrl.text;
    final start = sel.isValid ? sel.start : text.length;
    final end = sel.isValid ? sel.end : text.length;
    final next = text.replaceRange(start, end, snippet);
    _bodyCtrl.value = TextEditingValue(
      text: next,
      selection: TextSelection.collapsed(offset: start + snippet.length),
    );
    _scheduleSave();
  }

  Future<void> _shareNote() async {
    final saved = await _saveNow();
    if (saved == null) return;
    await SharePlus.instance.share(
      ShareParams(files: [XFile(saved.path)], text: saved.title),
    );
  }

  @override
  Widget build(BuildContext context) {
    final theme = Theme.of(context);
    final cs = theme.colorScheme;

    return PopScope(
      canPop: false,
      onPopInvokedWithResult: (didPop, _) async {
        if (didPop) return;
        _autoSaveTimer?.cancel();
        if (_dirty) {
          await _saveNow();
        }
        if (context.mounted) {
          Navigator.of(context).pop(_lastSavedEntry);
        }
      },
      child: Scaffold(
        appBar: AppBar(
          title: Text(
            _saveState,
            style: theme.textTheme.bodyMedium?.copyWith(color: cs.onSurfaceVariant),
          ),
          actions: [
            IconButton(
              tooltip: 'Bagikan catatan (.md)',
              icon: const Icon(Icons.share_outlined),
              onPressed: _shareNote,
            ),
            TextButton(
              onPressed: () async {
                _autoSaveTimer?.cancel();
                final saved = await _saveNow();
                if (context.mounted) Navigator.of(context).pop(saved ?? _lastSavedEntry);
              },
              child: const Text('Selesai'),
            ),
          ],
        ),
        body: Column(
          children: [
            Padding(
              padding: const EdgeInsets.fromLTRB(18, 6, 18, 8),
              child: TextField(
                controller: _titleCtrl,
                onChanged: (_) => _scheduleSave(),
                style: theme.textTheme.titleLarge?.copyWith(fontWeight: FontWeight.w600),
                decoration: const InputDecoration(
                  hintText: 'Judul catatan…',
                  filled: false,
                  border: InputBorder.none,
                  enabledBorder: InputBorder.none,
                  focusedBorder: InputBorder.none,
                  contentPadding: EdgeInsets.zero,
                ),
              ),
            ),
            const Divider(),
            Expanded(
              child: Padding(
                padding: const EdgeInsets.fromLTRB(18, 10, 18, 8),
                child: TextField(
                  controller: _bodyCtrl,
                  onChanged: (_) => _scheduleSave(),
                  maxLines: null,
                  expands: true,
                  textAlignVertical: TextAlignVertical.top,
                  style: theme.textTheme.bodyLarge?.copyWith(height: 1.55),
                  decoration: const InputDecoration(
                    hintText: 'Tulis catatan aman & terstruktur di sini…',
                    filled: false,
                    border: InputBorder.none,
                    enabledBorder: InputBorder.none,
                    focusedBorder: InputBorder.none,
                    contentPadding: EdgeInsets.zero,
                  ),
                ),
              ),
            ),
            Container(
              decoration: BoxDecoration(
                color: cs.surface,
                border: Border(top: BorderSide(color: cs.outlineVariant.withValues(alpha: 0.4))),
              ),
              padding: const EdgeInsets.symmetric(horizontal: 10, vertical: 6),
              child: SafeArea(
                top: false,
                child: SingleChildScrollView(
                  scrollDirection: Axis.horizontal,
                  child: Row(
                    children: [
                      _ToolChip(label: '# Judul', onTap: () => _insertSnippet('\n## ')),
                      _ToolChip(label: 'Tebal', onTap: () => _insertSnippet('**teks**')),
                      _ToolChip(label: '• Daftar', onTap: () => _insertSnippet('\n- ')),
                      _ToolChip(label: '☑ Tugas', onTap: () => _insertSnippet('\n- [ ] ')),
                      _ToolChip(label: 'Garis', onTap: () => _insertSnippet('\n---\n')),
                    ],
                  ),
                ),
              ),
            ),
          ],
        ),
      ),
    );
  }
}

class _ToolChip extends StatelessWidget {
  final String label;
  final VoidCallback onTap;

  const _ToolChip({required this.label, required this.onTap});

  @override
  Widget build(BuildContext context) {
    return Padding(
      padding: const EdgeInsets.only(right: 6),
      child: ActionChip(
        label: Text(label, style: const TextStyle(fontSize: 12.5)),
        visualDensity: VisualDensity.compact,
        onPressed: onTap,
      ),
    );
  }
}
