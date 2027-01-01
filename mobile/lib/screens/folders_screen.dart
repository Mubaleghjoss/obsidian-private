import 'dart:convert';
import 'dart:io';

import 'package:file_picker/file_picker.dart';
import 'package:flutter/material.dart';
import 'package:http/http.dart' as http;
import 'package:open_filex/open_filex.dart';
import 'package:path/path.dart' as p;
import 'package:path_provider/path_provider.dart';
import 'package:permission_handler/permission_handler.dart';

import '../services/vault_database.dart';

class FoldersScreen extends StatefulWidget {
  final ThemeMode themeMode;
  final ValueChanged<ThemeMode> onThemeChanged;
  final VoidCallback onIndexUpdated;

  const FoldersScreen({
    super.key,
    required this.themeMode,
    required this.onThemeChanged,
    required this.onIndexUpdated,
  });

  @override
  State<FoldersScreen> createState() => _FoldersScreenState();
}

class _FoldersScreenState extends State<FoldersScreen> {
  // Keep this in sync with pubspec.yaml. The updater compares GitHub release tags.
  static const _appVersion = '1.0.16';
  static const _repo = 'Mubaleghjoss/obsidian-private';

  List<String> _folders = [];
  VaultStats _stats = const VaultStats();
  bool _scanning = false;
  String _scanLabel = '';
  String _updateStatus = '';
  String? _pendingApkUrl;
  String? _pendingTag;
  bool _updating = false;

  @override
  void initState() {
    super.initState();
    _load();
    // Check once after the first frame; no dialog is shown when up to date.
    WidgetsBinding.instance.addPostFrameCallback((_) {
      if (mounted) _checkUpdate(showUpdateDialog: true);
    });
  }

  Future<void> _load() async {
    final f = await VaultDatabase.instance.getFolders();
    final s = await VaultDatabase.instance.stats();
    if (!mounted) return;
    setState(() {
      _folders = f;
      _stats = s;
    });
  }

  Future<bool> _ensureStoragePermission() async {
    if (!Platform.isAndroid) return true;
    var status = await Permission.manageExternalStorage.status;
    if (status.isGranted) return true;
    status = await Permission.manageExternalStorage.request();
    if (status.isGranted) return true;
    final legacy = await Permission.storage.request();
    return legacy.isGranted;
  }

  Future<void> _pickFolder() async {
    final granted = await _ensureStoragePermission();
    if (!granted && mounted) {
      ScaffoldMessenger.of(context).showSnackBar(
        const SnackBar(
          content: Text('Izin akses berkas diperlukan agar folder HP bisa dipindai.'),
        ),
      );
      return;
    }
    // ignore: deprecated_member_use
    final selected = await FilePicker.getDirectoryPath(
      dialogTitle: 'Pilih folder dokumen di HP',
    );
    if (selected == null || selected.trim().isEmpty) return;
    await VaultDatabase.instance.addFolder(selected.trim());
    await _rescan();
  }

  Future<void> _addWhatsAppMedia() async {
    final granted = await _ensureStoragePermission();
    if (!granted) {
      if (mounted) {
        ScaffoldMessenger.of(context).showSnackBar(
          const SnackBar(content: Text('Izin akses semua berkas diperlukan untuk membaca media WhatsApp.')),
        );
      }
      return;
    }

    const candidates = <String>[
      '/storage/emulated/0/Android/media/com.whatsapp/WhatsApp/Media',
      '/storage/emulated/0/Android/media/com.whatsapp.w4b/WhatsApp Business/Media',
      '/storage/emulated/0/WhatsApp/Media',
      '/storage/emulated/0/WhatsApp Business/Media',
    ];
    var added = 0;
    for (final path in candidates) {
      if (await Directory(path).exists()) {
        await VaultDatabase.instance.addFolder(path);
        added++;
      }
    }
    if (added == 0) {
      if (mounted) {
        ScaffoldMessenger.of(context).showSnackBar(
          const SnackBar(content: Text('Folder media WhatsApp tidak ditemukan di lokasi umum.')),
        );
      }
      return;
    }
    await _rescan();
  }

  Future<void> _addRootStorage() async {
    final granted = await _ensureStoragePermission();
    if (!granted) {
      if (!mounted) return;
      final open = await showDialog<bool>(
        context: context,
        builder: (ctx) => AlertDialog(
          title: const Text('Izin Akses Semua Berkas'),
          content: const Text(
            'Untuk membaca folder root memori HP (/storage/emulated/0), aktifkan izin "Izinkan pengelolaan semua berkas" untuk Obsidian Saku di Pengaturan.',
          ),
          actions: [
            TextButton(
              onPressed: () => Navigator.of(ctx).pop(false),
              child: const Text('Batal'),
            ),
            FilledButton(
              onPressed: () => Navigator.of(ctx).pop(true),
              child: const Text('Buka Pengaturan'),
            ),
          ],
        ),
      );
      if (open == true) {
        await openAppSettings();
      }
      return;
    }

    const root = VaultDatabase.androidInternalRoot;
    if (!await Directory(root).exists()) {
      if (mounted) {
        ScaffoldMessenger.of(context).showSnackBar(
          const SnackBar(content: Text('Folder root memori HP tidak ditemukan.')),
        );
      }
      return;
    }

    await VaultDatabase.instance.addFolder(root);
    await _rescan();
  }

  Future<void> _rescan() async {
    setState(() {
      _scanning = true;
      _scanLabel = 'Menyiapkan pemindaian…';
    });
    final total = await VaultDatabase.instance.rescanAll(
      onProgress: (n, name) {
        if (!mounted) return;
        setState(() => _scanLabel = 'Memindai ($n): $name');
      },
    );
    await _load();
    widget.onIndexUpdated();
    if (!mounted) return;
    setState(() {
      _scanning = false;
      _scanLabel = 'Selesai memindai $total berkas.';
    });
  }

  bool _isNewerVersion(String latestTag, String current) {
    List<int> parse(String s) => s
        .replaceFirst(RegExp(r'^v', caseSensitive: false), '')
        .split('.')
        .map((e) => int.tryParse(e.replaceAll(RegExp(r'[^0-9]'), '')) ?? 0)
        .toList();
    final a = parse(latestTag);
    final b = parse(current);
    final len = a.length > b.length ? a.length : b.length;
    for (var i = 0; i < len; i++) {
      final av = i < a.length ? a[i] : 0;
      final bv = i < b.length ? b[i] : 0;
      if (av != bv) return av > bv;
    }
    return false;
  }

  Future<void> _checkUpdate({bool showUpdateDialog = false}) async {
    setState(() {
      _updateStatus = 'Memeriksa rilis terbaru…';
      _pendingApkUrl = null;
      _pendingTag = null;
    });
    try {
      final resp = await http
          .get(
            Uri.parse('https://api.github.com/repos/$_repo/releases/latest'),
            headers: {'Accept': 'application/vnd.github+json'},
          )
          .timeout(const Duration(seconds: 10));
      if (!mounted) return;
      if (resp.statusCode == 200) {
        final data = jsonDecode(resp.body) as Map<String, dynamic>;
        final tag = (data['tag_name'] as String?) ?? '';
        final assets = (data['assets'] as List<dynamic>?) ?? const [];
        String? apkUrl;
        for (final a in assets) {
          if (a is Map<String, dynamic> && (a['name'] as String?) == 'ObsidianSaku.apk') {
            apkUrl = a['browser_download_url'] as String?;
            break;
          }
        }
        final hasNewer = tag.isNotEmpty && _isNewerVersion(tag, _appVersion);
        setState(() {
          if (hasNewer && apkUrl != null) {
            _pendingApkUrl = apkUrl;
            _pendingTag = tag;
            _updateStatus = 'Versi baru tersedia: $tag (saat ini v$_appVersion)';
          } else {
            _updateStatus = tag.isEmpty
                ? 'Versi terpasang: v$_appVersion'
                : 'Sudah versi terbaru (v$_appVersion)';
          }
        });
        if (showUpdateDialog && hasNewer && apkUrl != null && mounted) {
          await showDialog<void>(
            context: context,
            builder: (ctx) => AlertDialog(
              title: const Text('Pembaruan tersedia'),
              content: Text(
                'Obsidian Saku versi $tag sudah tersedia. Perbarui sekarang?',
              ),
              actions: [
                TextButton(
                  onPressed: () => Navigator.of(ctx).pop(),
                  child: const Text('Nanti'),
                ),
                FilledButton(
                  onPressed: () {
                    Navigator.of(ctx).pop();
                    _downloadAndInstallUpdate();
                  },
                  child: const Text('Pasang Sekarang'),
                ),
              ],
            ),
          );
        }
      } else {
        setState(() => _updateStatus = 'Gagal memeriksa update (HTTP ${resp.statusCode})');
      }
    } catch (_) {
      if (mounted) setState(() => _updateStatus = 'Tidak terhubung ke internet.');
    }
  }

  Future<void> _downloadAndInstallUpdate() async {
    final url = _pendingApkUrl;
    if (url == null || _updating) return;
    setState(() {
      _updating = true;
      _updateStatus = 'Mengunduh ObsidianSaku.apk ($_pendingTag)…';
    });
    try {
      final resp = await http.get(Uri.parse(url)).timeout(const Duration(minutes: 3));
      if (resp.statusCode != 200) {
        if (mounted) {
          setState(() {
            _updating = false;
            _updateStatus = 'Gagal mengunduh APK (HTTP ${resp.statusCode})';
          });
        }
        return;
      }
      final tmp = await getTemporaryDirectory();
      final apkFile = File(p.join(tmp.path, 'ObsidianSaku-update.apk'));
      await apkFile.writeAsBytes(resp.bodyBytes, flush: true);
      if (!mounted) return;
      setState(() {
        _updating = false;
        _updateStatus = 'Membuka pemasang pembaruan…';
      });
      await OpenFilex.open(apkFile.path);
    } catch (e) {
      if (mounted) {
        setState(() {
          _updating = false;
          _updateStatus = 'Gagal mengunduh pembaruan: $e';
        });
      }
    }
  }

  @override
  Widget build(BuildContext context) {
    final theme = Theme.of(context);
    final cs = theme.colorScheme;

    return Scaffold(
      appBar: AppBar(
        title: const Text('Folder & Pengaturan'),
      ),
      body: ListView(
        padding: const EdgeInsets.fromLTRB(16, 8, 16, 32),
        children: [
          Container(
            padding: const EdgeInsets.all(14),
            decoration: BoxDecoration(
              color: cs.surfaceContainerLow,
              borderRadius: BorderRadius.circular(12),
              border: Border.all(color: cs.outlineVariant.withValues(alpha: 0.45)),
            ),
            child: Column(
              crossAxisAlignment: CrossAxisAlignment.start,
              children: [
                Text(
                  'Ringkasan Indeks HP',
                  style: theme.textTheme.titleSmall?.copyWith(fontWeight: FontWeight.w600),
                ),
                const SizedBox(height: 8),
                Text(
                  '${_stats.total} total berkas · ${_stats.pdf} PDF · ${_stats.word} Word · ${_stats.excel} Excel · ${_stats.ppt} PPT · ${_stats.notes} Catatan',
                  style: theme.textTheme.bodyMedium?.copyWith(color: cs.onSurfaceVariant),
                ),
                if (_scanning || _scanLabel.isNotEmpty) ...[
                  const SizedBox(height: 10),
                  if (_scanning) const LinearProgressIndicator(),
                  const SizedBox(height: 6),
                  Text(
                    _scanLabel,
                    maxLines: 1,
                    overflow: TextOverflow.ellipsis,
                    style: theme.textTheme.bodySmall?.copyWith(color: cs.primary),
                  ),
                ],
                const SizedBox(height: 12),
                Wrap(
                  spacing: 8,
                  runSpacing: 8,
                  children: [
                    FilledButton.icon(
                      onPressed: _scanning ? null : _addRootStorage,
                      icon: const Icon(Icons.smartphone_outlined, size: 18),
                      label: const Text('Root Memori HP'),
                    ),
                    OutlinedButton.icon(
                      onPressed: _scanning ? null : _addWhatsAppMedia,
                      icon: const Icon(Icons.chat_outlined, size: 18),
                      label: const Text('Media WhatsApp'),
                    ),
                    OutlinedButton.icon(
                      onPressed: _scanning ? null : _pickFolder,
                      icon: const Icon(Icons.create_new_folder_outlined, size: 18),
                      label: const Text('Pilih Folder'),
                    ),
                    OutlinedButton.icon(
                      onPressed: _scanning ? null : _rescan,
                      icon: const Icon(Icons.refresh, size: 18),
                      label: const Text('Pindai Ulang'),
                    ),
                  ],
                ),
              ],
            ),
          ),
          const SizedBox(height: 18),
          Text(
            'Folder Terdaftar',
            style: theme.textTheme.titleSmall?.copyWith(fontWeight: FontWeight.w600),
          ),
          const SizedBox(height: 6),
          if (_folders.isEmpty)
            Padding(
              padding: const EdgeInsets.symmetric(vertical: 10),
              child: Text(
                'Belum ada folder HP dipilih. Tekan "Pilih Folder HP" untuk memindai Download, Documents, atau folder WhatsApp.',
                style: theme.textTheme.bodyMedium?.copyWith(color: cs.onSurfaceVariant),
              ),
            )
          else
            ..._folders.map(
              (f) => ListTile(
                contentPadding: EdgeInsets.zero,
                leading: const Icon(Icons.folder_outlined),
                title: Text(f, maxLines: 2, overflow: TextOverflow.ellipsis),
                trailing: IconButton(
                  tooltip: 'Hapus dari daftar',
                  icon: const Icon(Icons.delete_outline),
                  onPressed: _scanning
                      ? null
                      : () async {
                          await VaultDatabase.instance.removeFolder(f);
                          await _load();
                          widget.onIndexUpdated();
                        },
                ),
              ),
            ),
          const Divider(height: 28),
          Text(
            'Tampilan',
            style: theme.textTheme.titleSmall?.copyWith(fontWeight: FontWeight.w600),
          ),
          const SizedBox(height: 8),
          SegmentedButton<ThemeMode>(
            segments: const [
              ButtonSegment(value: ThemeMode.system, label: Text('Sistem')),
              ButtonSegment(value: ThemeMode.light, label: Text('Terang')),
              ButtonSegment(value: ThemeMode.dark, label: Text('Gelap')),
            ],
            selected: {widget.themeMode},
            onSelectionChanged: (s) => widget.onThemeChanged(s.first),
          ),
          const Divider(height: 28),
          ListTile(
            contentPadding: EdgeInsets.zero,
            title: const Text('Obsidian Saku v$_appVersion'),
            subtitle: Text(
              _updateStatus.isEmpty
                  ? 'Sinkron rilis: github.com/$_repo'
                  : _updateStatus,
            ),
            trailing: _pendingApkUrl != null
                ? FilledButton(
                    onPressed: _updating ? null : _downloadAndInstallUpdate,
                    child: Text(_updating ? 'Mengunduh…' : 'Pasang'),
                  )
                : TextButton(
                    onPressed: _updating ? null : _checkUpdate,
                    child: const Text('Cek Update'),
                  ),
          ),
        ],
      ),
    );
  }
}
