import 'package:flutter/material.dart';
import 'package:share_plus/share_plus.dart';

import '../models/doc_entry.dart';
import '../services/vault_database.dart';
import 'note_editor_screen.dart';
import 'reader_screen.dart';

class NotesScreen extends StatefulWidget {
  final int refreshToken;
  final VoidCallback onChanged;

  const NotesScreen({
    super.key,
    required this.refreshToken,
    required this.onChanged,
  });

  @override
  State<NotesScreen> createState() => _NotesScreenState();
}

class _NotesScreenState extends State<NotesScreen> {
  List<DocEntry> _notes = [];
  bool _loading = true;

  @override
  void initState() {
    super.initState();
    _load();
  }

  @override
  void didUpdateWidget(covariant NotesScreen oldWidget) {
    super.didUpdateWidget(oldWidget);
    if (oldWidget.refreshToken != widget.refreshToken) {
      _load();
    }
  }

  Future<void> _load() async {
    final res = await VaultDatabase.instance.search(notesOnly: true);
    if (!mounted) return;
    setState(() {
      _notes = res;
      _loading = false;
    });
  }

  Future<void> _createNew() async {
    final created = await Navigator.of(context).push<DocEntry>(
      MaterialPageRoute(builder: (_) => const NoteEditorScreen()),
    );
    if (created != null) {
      await _load();
      widget.onChanged();
    }
  }

  Future<void> _confirmDelete(DocEntry note) async {
    final ok = await showDialog<bool>(
      context: context,
      builder: (ctx) => AlertDialog(
        title: const Text('Hapus catatan?'),
        content: Text('Catatan "${note.title}" akan dihapus dari penyimpanan lokal.'),
        actions: [
          TextButton(
            onPressed: () => Navigator.of(ctx).pop(false),
            child: const Text('Batal'),
          ),
          FilledButton(
            onPressed: () => Navigator.of(ctx).pop(true),
            child: const Text('Hapus'),
          ),
        ],
      ),
    );
    if (ok == true) {
      await VaultDatabase.instance.deleteLocalNote(note.path);
      await _load();
      widget.onChanged();
    }
  }

  String _formatDate(int ms) {
    final d = DateTime.fromMillisecondsSinceEpoch(ms);
    return '${d.day.toString().padLeft(2, '0')}/${d.month.toString().padLeft(2, '0')}/${d.year}';
  }

  @override
  Widget build(BuildContext context) {
    final theme = Theme.of(context);
    final cs = theme.colorScheme;

    return Scaffold(
      appBar: AppBar(
        title: const Text('Catatan Aman'),
        actions: [
          Padding(
            padding: const EdgeInsets.only(right: 12),
            child: FilledButton.icon(
              onPressed: _createNew,
              icon: const Icon(Icons.add, size: 18),
              label: const Text('Catatan'),
            ),
          ),
        ],
      ),
      body: _loading
          ? const Center(child: CircularProgressIndicator())
          : _notes.isEmpty
              ? Center(
                  child: Padding(
                    padding: const EdgeInsets.all(28),
                    child: Column(
                      mainAxisSize: MainAxisSize.min,
                      children: [
                        Icon(Icons.edit_note_outlined, size: 48, color: cs.onSurfaceVariant),
                        const SizedBox(height: 12),
                        Text(
                          'Belum ada catatan',
                          style: theme.textTheme.titleMedium?.copyWith(fontWeight: FontWeight.w600),
                        ),
                        const SizedBox(height: 6),
                        Text(
                          'Tulis catatan cepat seperti Notepad. Tersimpan otomatis sebagai Markdown aman di HP.',
                          textAlign: TextAlign.center,
                          style: theme.textTheme.bodyMedium?.copyWith(color: cs.onSurfaceVariant),
                        ),
                        const SizedBox(height: 16),
                        FilledButton.icon(
                          onPressed: _createNew,
                          icon: const Icon(Icons.add),
                          label: const Text('Buat Catatan Baru'),
                        ),
                      ],
                    ),
                  ),
                )
              : ListView.separated(
                  padding: const EdgeInsets.only(bottom: 24),
                  itemCount: _notes.length,
                  separatorBuilder: (_, _) => const Divider(indent: 16),
                  itemBuilder: (context, idx) {
                    final note = _notes[idx];
                    return ListTile(
                      contentPadding: const EdgeInsets.symmetric(horizontal: 16, vertical: 6),
                      title: Text(
                        note.title,
                        maxLines: 1,
                        overflow: TextOverflow.ellipsis,
                        style: const TextStyle(fontWeight: FontWeight.w600),
                      ),
                      subtitle: Padding(
                        padding: const EdgeInsets.only(top: 4),
                        child: Text(
                          '${_formatDate(note.modifiedMs)} · ${note.snippetFor('', maxLen: 90)}',
                          maxLines: 2,
                          overflow: TextOverflow.ellipsis,
                        ),
                      ),
                      trailing: PopupMenuButton<String>(
                        onSelected: (v) async {
                          if (v == 'edit') {
                            await Navigator.of(context).push(
                              MaterialPageRoute(builder: (_) => NoteEditorScreen(existing: note)),
                            );
                            await _load();
                            widget.onChanged();
                          } else if (v == 'share') {
                            await SharePlus.instance.share(
                              ShareParams(files: [XFile(note.path)], text: note.title),
                            );
                          } else if (v == 'delete') {
                            await _confirmDelete(note);
                          }
                        },
                        itemBuilder: (_) => const [
                          PopupMenuItem(value: 'edit', child: Text('Edit catatan')),
                          PopupMenuItem(value: 'share', child: Text('Bagikan (.md)')),
                          PopupMenuItem(value: 'delete', child: Text('Hapus')),
                        ],
                      ),
                      onTap: () async {
                        await Navigator.of(context).push(
                          MaterialPageRoute(
                            builder: (_) => ReaderScreen(
                              entry: note,
                              onChanged: () {
                                _load();
                                widget.onChanged();
                              },
                            ),
                          ),
                        );
                        await _load();
                      },
                    );
                  },
                ),
    );
  }
}
