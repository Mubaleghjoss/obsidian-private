import 'dart:async';

import 'package:flutter/material.dart';
import 'package:share_plus/share_plus.dart';

import '../models/doc_entry.dart';
import '../services/vault_database.dart';
import 'reader_screen.dart';

class SearchScreen extends StatefulWidget {
  final VoidCallback onPickFolderRequested;
  final VoidCallback onCreateNoteRequested;
  final int refreshToken;

  const SearchScreen({
    super.key,
    required this.onPickFolderRequested,
    required this.onCreateNoteRequested,
    required this.refreshToken,
  });

  @override
  State<SearchScreen> createState() => _SearchScreenState();
}

class _SearchScreenState extends State<SearchScreen> {
  final _searchCtrl = TextEditingController();
  Timer? _debounce;
  String _query = '';
  String _extFilter = 'all';
  List<DocEntry> _items = [];
  bool _loading = true;

  static const _filters = [
    ('all', 'Semua'),
    ('pdf', 'PDF'),
    ('docx', 'Word'),
    ('xlsx', 'Excel'),
    ('pptx', 'PPT'),
    ('notes', 'Catatan'),
  ];

  @override
  void initState() {
    super.initState();
    _load();
  }

  @override
  void didUpdateWidget(covariant SearchScreen oldWidget) {
    super.didUpdateWidget(oldWidget);
    if (oldWidget.refreshToken != widget.refreshToken) {
      _load();
    }
  }

  @override
  void dispose() {
    _debounce?.cancel();
    _searchCtrl.dispose();
    super.dispose();
  }

  Future<void> _load() async {
    final res = await VaultDatabase.instance.search(
      query: _query,
      extFilter: _extFilter,
    );
    if (!mounted) return;
    setState(() {
      _items = res;
      _loading = false;
    });
  }

  void _onQueryChanged(String val) {
    setState(() => _query = val);
    _debounce?.cancel();
    _debounce = Timer(const Duration(milliseconds: 180), _load);
  }

  Future<void> _shareEntry(DocEntry e) async {
    await SharePlus.instance.share(
      ShareParams(files: [XFile(e.path)], text: e.title),
    );
  }

  @override
  Widget build(BuildContext context) {
    final theme = Theme.of(context);
    final cs = theme.colorScheme;

    return SafeArea(
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.stretch,
        children: [
          Padding(
            padding: const EdgeInsets.fromLTRB(16, 12, 16, 8),
            child: TextField(
              controller: _searchCtrl,
              onChanged: _onQueryChanged,
              textInputAction: TextInputAction.search,
              decoration: InputDecoration(
                hintText: 'Cari isi PDF, Word, Excel, PPT, catatan…',
                prefixIcon: const Icon(Icons.search),
                suffixIcon: _query.isEmpty
                    ? null
                    : IconButton(
                        tooltip: 'Bersihkan pencarian',
                        icon: const Icon(Icons.close),
                        onPressed: () {
                          _searchCtrl.clear();
                          _onQueryChanged('');
                        },
                      ),
              ),
            ),
          ),
          SizedBox(
            height: 44,
            child: ListView.separated(
              scrollDirection: Axis.horizontal,
              padding: const EdgeInsets.symmetric(horizontal: 16),
              itemCount: _filters.length,
              separatorBuilder: (_, _) => const SizedBox(width: 8),
              itemBuilder: (context, idx) {
                final (key, label) = _filters[idx];
                final selected = _extFilter == key;
                return ChoiceChip(
                  label: Text(label),
                  selected: selected,
                  showCheckmark: false,
                  onSelected: (_) {
                    setState(() => _extFilter = key);
                    _load();
                  },
                );
              },
            ),
          ),
          const SizedBox(height: 6),
          const Divider(),
          Expanded(
            child: _loading
                ? const Center(child: CircularProgressIndicator())
                : _items.isEmpty
                    ? _EmptySearchState(
                        hasQuery: _query.trim().isNotEmpty || _extFilter != 'all',
                        onPickFolder: widget.onPickFolderRequested,
                        onCreateNote: widget.onCreateNoteRequested,
                      )
                    : RefreshIndicator(
                        onRefresh: _load,
                        child: ListView.separated(
                          padding: const EdgeInsets.only(bottom: 24),
                          itemCount: _items.length,
                          separatorBuilder: (_, _) => const Divider(indent: 64),
                          itemBuilder: (context, idx) {
                            final item = _items[idx];
                            final catColor = item.categoryColor(theme.brightness);
                            return InkWell(
                              onTap: () async {
                                await Navigator.of(context).push(
                                  MaterialPageRoute(
                                    builder: (_) => ReaderScreen(
                                      entry: item,
                                      initialQuery: _query,
                                      onChanged: _load,
                                    ),
                                  ),
                                );
                                _load();
                              },
                              child: Padding(
                                padding: const EdgeInsets.symmetric(
                                  horizontal: 16,
                                  vertical: 12,
                                ),
                                child: Row(
                                  crossAxisAlignment: CrossAxisAlignment.start,
                                  children: [
                                    Container(
                                      width: 38,
                                      height: 38,
                                      decoration: BoxDecoration(
                                        color: catColor.withValues(alpha: 0.12),
                                        borderRadius: BorderRadius.circular(10),
                                      ),
                                      child: Icon(
                                        item.categoryIcon,
                                        color: catColor,
                                        size: 20,
                                      ),
                                    ),
                                    const SizedBox(width: 12),
                                    Expanded(
                                      child: Column(
                                        crossAxisAlignment: CrossAxisAlignment.start,
                                        children: [
                                          Text(
                                            item.title,
                                            maxLines: 1,
                                            overflow: TextOverflow.ellipsis,
                                            style: theme.textTheme.titleSmall?.copyWith(
                                              fontWeight: FontWeight.w600,
                                            ),
                                          ),
                                          const SizedBox(height: 3),
                                          Text(
                                            item.snippetFor(_query),
                                            maxLines: 2,
                                            overflow: TextOverflow.ellipsis,
                                            style: theme.textTheme.bodySmall?.copyWith(
                                              color: cs.onSurfaceVariant,
                                              height: 1.4,
                                            ),
                                          ),
                                          const SizedBox(height: 5),
                                          Text(
                                            '${item.categoryLabel} · ${item.folder} · ${item.formattedSize}',
                                            maxLines: 1,
                                            overflow: TextOverflow.ellipsis,
                                            style: theme.textTheme.labelSmall?.copyWith(
                                              color: cs.onSurfaceVariant.withValues(alpha: 0.8),
                                            ),
                                          ),
                                        ],
                                      ),
                                    ),
                                    IconButton(
                                      tooltip: 'Bagikan berkas',
                                      icon: Icon(
                                        Icons.share_outlined,
                                        size: 20,
                                        color: cs.onSurfaceVariant,
                                      ),
                                      onPressed: () => _shareEntry(item),
                                    ),
                                  ],
                                ),
                              ),
                            );
                          },
                        ),
                      ),
          ),
        ],
      ),
    );
  }
}

class _EmptySearchState extends StatelessWidget {
  final bool hasQuery;
  final VoidCallback onPickFolder;
  final VoidCallback onCreateNote;

  const _EmptySearchState({
    required this.hasQuery,
    required this.onPickFolder,
    required this.onCreateNote,
  });

  @override
  Widget build(BuildContext context) {
    final theme = Theme.of(context);
    final cs = theme.colorScheme;
    return Center(
      child: SingleChildScrollView(
        padding: const EdgeInsets.all(28),
        child: Column(
          mainAxisSize: MainAxisSize.min,
          children: [
            Icon(
              hasQuery ? Icons.search_off_outlined : Icons.folder_open_outlined,
              size: 46,
              color: cs.onSurfaceVariant,
            ),
            const SizedBox(height: 14),
            Text(
              hasQuery ? 'Tidak ada hasil yang cocok' : 'Belum ada dokumen terindeks',
              style: theme.textTheme.titleMedium?.copyWith(fontWeight: FontWeight.w600),
              textAlign: TextAlign.center,
            ),
            const SizedBox(height: 6),
            Text(
              hasQuery
                  ? 'Coba kata kunci lain atau ubah filter tipe berkas di atas.'
                  : 'Pilih folder dokumen di HP Anda (Download/Documents) agar isinya bisa langsung dicari, atau mulai tulis catatan baru.',
              style: theme.textTheme.bodyMedium?.copyWith(color: cs.onSurfaceVariant),
              textAlign: TextAlign.center,
            ),
            if (!hasQuery) ...[
              const SizedBox(height: 18),
              FilledButton.icon(
                onPressed: onPickFolder,
                icon: const Icon(Icons.create_new_folder_outlined),
                label: const Text('Pilih Folder HP'),
              ),
              const SizedBox(height: 8),
              TextButton.icon(
                onPressed: onCreateNote,
                icon: const Icon(Icons.edit_note),
                label: const Text('Tulis Catatan Pertama'),
              ),
            ],
          ],
        ),
      ),
    );
  }
}
