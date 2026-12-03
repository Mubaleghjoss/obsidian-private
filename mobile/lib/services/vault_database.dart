import 'dart:io';

import 'package:path/path.dart' as p;
import 'package:path_provider/path_provider.dart';
import 'package:shared_preferences/shared_preferences.dart';
import 'package:sqflite/sqflite.dart';

import '../models/doc_entry.dart';
import 'document_extractor.dart';

class VaultStats {
  final int total;
  final int pdf;
  final int word;
  final int excel;
  final int ppt;
  final int notes;

  const VaultStats({
    this.total = 0,
    this.pdf = 0,
    this.word = 0,
    this.excel = 0,
    this.ppt = 0,
    this.notes = 0,
  });
}

class VaultDatabase {
  VaultDatabase._();
  static final VaultDatabase instance = VaultDatabase._();

  static const String androidInternalRoot = '/storage/emulated/0';
  static const _keyFolders = 'indexed_folders_v1';
  static const _keyTheme = 'theme_mode_v1';

  static bool shouldSkipDir(String dirPath) {
    final norm = dirPath.replaceAll('\\', '/');
    final base = p.basename(norm);
    if (base.isEmpty) return false;
    if (base.startsWith('.')) return true;
    final lower = norm.toLowerCase();
    if (lower.endsWith('/android/data') ||
        lower.endsWith('/android/obb') ||
        lower.endsWith('/android/sandbox')) {
      return true;
    }
    if (base == 'node_modules' || base == 'thumbnails') return true;
    return false;
  }

  Database? _db;
  Directory? _notesDir;

  Future<Database> get db async {
    if (_db != null) return _db!;
    final dir = await getApplicationDocumentsDirectory();
    final dbPath = p.join(dir.path, 'obsidian_saku_index.db');
    _db = await openDatabase(
      dbPath,
      version: 1,
      onCreate: (db, _) async {
        await db.execute('''
          CREATE TABLE docs (
            path TEXT PRIMARY KEY,
            title TEXT NOT NULL,
            folder TEXT NOT NULL,
            ext TEXT NOT NULL,
            content TEXT NOT NULL,
            size_bytes INTEGER NOT NULL,
            word_count INTEGER NOT NULL,
            modified_ms INTEGER NOT NULL,
            is_local_note INTEGER NOT NULL DEFAULT 0
          )
        ''');
        await db.execute('CREATE INDEX idx_docs_ext ON docs(ext)');
        await db.execute('CREATE INDEX idx_docs_mod ON docs(modified_ms DESC)');
      },
    );
    return _db!;
  }

  Future<Directory> get notesDirectory async {
    if (_notesDir != null) return _notesDir!;
    final appDir = await getApplicationDocumentsDirectory();
    final dir = Directory(p.join(appDir.path, 'CatatanSaku'));
    if (!await dir.exists()) {
      await dir.create(recursive: true);
    }
    _notesDir = dir;
    return dir;
  }

  Future<String> loadThemePref() async {
    final sp = await SharedPreferences.getInstance();
    return sp.getString(_keyTheme) ?? 'system';
  }

  Future<void> saveThemePref(String mode) async {
    final sp = await SharedPreferences.getInstance();
    await sp.setString(_keyTheme, mode);
  }

  Future<List<String>> getFolders() async {
    final sp = await SharedPreferences.getInstance();
    return sp.getStringList(_keyFolders) ?? [];
  }

  Future<void> addFolder(String folderPath) async {
    final sp = await SharedPreferences.getInstance();
    final list = sp.getStringList(_keyFolders) ?? [];
    if (!list.contains(folderPath)) {
      list.add(folderPath);
      await sp.setStringList(_keyFolders, list);
    }
  }

  Future<void> removeFolder(String folderPath) async {
    final sp = await SharedPreferences.getInstance();
    final list = sp.getStringList(_keyFolders) ?? [];
    list.remove(folderPath);
    await sp.setStringList(_keyFolders, list);
    final d = await db;
    await d.delete(
      'docs',
      where: 'is_local_note = 0 AND path LIKE ?',
      whereArgs: ['$folderPath%'],
    );
  }

  Future<List<DocEntry>> search({
    String query = '',
    String extFilter = 'all',
    bool notesOnly = false,
    int limit = 200,
  }) async {
    final d = await db;
    final where = <String>[];
    final args = <Object?>[];

    if (notesOnly) {
      where.add('is_local_note = 1');
    }

    if (extFilter != 'all') {
      if (extFilter == 'notes') {
        where.add("(ext = 'md' OR ext = 'txt')");
      } else {
        where.add('ext = ?');
        args.add(extFilter);
      }
    }

    final q = query.trim();
    if (q.isNotEmpty) {
      final like = '%$q%';
      where.add('(title LIKE ? OR content LIKE ? OR folder LIKE ?)');
      args.addAll([like, like, like]);
    }

    final rows = await d.query(
      'docs',
      where: where.isEmpty ? null : where.join(' AND '),
      whereArgs: args.isEmpty ? null : args,
      orderBy: 'modified_ms DESC',
      limit: limit,
    );
    return rows.map(DocEntry.fromMap).toList();
  }

  Future<VaultStats> stats() async {
    final d = await db;
    final rows = await d.rawQuery(
      'SELECT ext, is_local_note, COUNT(*) AS cnt FROM docs GROUP BY ext, is_local_note',
    );
    var total = 0, pdf = 0, word = 0, excel = 0, ppt = 0, notes = 0;
    for (final r in rows) {
      final ext = (r['ext'] as String?) ?? '';
      final isNote = ((r['is_local_note'] as int?) ?? 0) == 1;
      final cnt = (r['cnt'] as int?) ?? 0;
      total += cnt;
      if (ext == 'pdf') pdf += cnt;
      if (ext == 'docx') word += cnt;
      if (ext == 'xlsx') excel += cnt;
      if (ext == 'pptx') ppt += cnt;
      if (isNote || ext == 'md' || ext == 'txt') notes += cnt;
    }
    return VaultStats(
      total: total,
      pdf: pdf,
      word: word,
      excel: excel,
      ppt: ppt,
      notes: notes,
    );
  }

  Future<DocEntry> saveLocalNote({
    String? existingPath,
    required String title,
    required String body,
    String folderLabel = 'Catatan',
  }) async {
    final dir = await notesDirectory;
    final cleanTitle = title.trim().isEmpty ? 'Catatan Tanpa Judul' : title.trim();
    final safeName = cleanTitle
        .replaceAll(RegExp(r'[\\/:*?"<>|]+'), ' ')
        .replaceAll(RegExp(r'\s+'), ' ')
        .trim();
    final now = DateTime.now();
    final targetPath = existingPath != null && existingPath.isNotEmpty
        ? existingPath
        : p.join(
            dir.path,
            '${now.year}-${now.month.toString().padLeft(2, '0')}-${now.day.toString().padLeft(2, '0')} - $safeName.md',
          );

    final file = File(targetPath);
    final tmp = File('$targetPath.tmp');
    final markdown = '# $cleanTitle\n\n${body.trimRight()}\n';
    await tmp.writeAsString(markdown, flush: true);
    if (await file.exists()) {
      await file.delete();
    }
    await tmp.rename(targetPath);

    final stat = await file.stat();
    final words = markdown.split(RegExp(r'\s+')).where((w) => w.isNotEmpty).length;
    final entry = DocEntry(
      path: targetPath,
      title: cleanTitle,
      folder: folderLabel.trim().isEmpty ? 'Catatan' : folderLabel.trim(),
      ext: 'md',
      content: markdown,
      sizeBytes: stat.size,
      wordCount: words,
      modifiedMs: stat.modified.millisecondsSinceEpoch,
      isLocalNote: true,
    );

    final d = await db;
    await d.insert(
      'docs',
      entry.toMap(),
      conflictAlgorithm: ConflictAlgorithm.replace,
    );
    return entry;
  }

  Future<void> deleteLocalNote(String path) async {
    final f = File(path);
    if (await f.exists()) {
      await f.delete();
    }
    final d = await db;
    await d.delete('docs', where: 'path = ?', whereArgs: [path]);
  }

  Future<int> rescanAll({
    void Function(int scanned, String currentName)? onProgress,
  }) async {
    final d = await db;
    var count = 0;

    // 1. Indeks ulang catatan lokal
    final nDir = await notesDirectory;
    await for (final entity in nDir.list(recursive: true, followLinks: false)) {
      if (entity is File && entity.path.toLowerCase().endsWith('.md')) {
        count++;
        onProgress?.call(count, p.basename(entity.path));
        await _indexSingleFile(d, entity, rootPath: nDir.path, isLocalNote: true);
      }
    }

    // 2. Indeks ulang folder HP yang dipilih pengguna (termasuk root /storage/emulated/0)
    final folders = await getFolders();
    for (final folder in folders) {
      final rootDir = Directory(folder);
      if (!await rootDir.exists()) continue;

      final queue = <Directory>[rootDir];
      while (queue.isNotEmpty) {
        final current = queue.removeAt(0);
        try {
          await for (final entity in current.list(recursive: false, followLinks: false)) {
            if (entity is Directory) {
              if (!shouldSkipDir(entity.path)) {
                queue.add(entity);
              }
              continue;
            }
            if (entity is! File) continue;
            final base = p.basename(entity.path);
            if (base.startsWith('.')) continue;
            if (!DocumentExtractor.isSupported(entity.path)) continue;
            count++;
            onProgress?.call(count, base);
            await _indexSingleFile(d, entity, rootPath: folder, isLocalNote: false);
          }
        } catch (_) {
          // Lewati folder yang dibatasi sistem Android (misal Android/data) tanpa menghentikan scan
        }
      }
    }
    return count;
  }

  Future<void> _indexSingleFile(
    Database d,
    File file, {
    required String rootPath,
    required bool isLocalNote,
  }) async {
    try {
      final stat = await file.stat();
      final modMs = stat.modified.millisecondsSinceEpoch;
      final existing = await d.query(
        'docs',
        columns: ['modified_ms', 'size_bytes'],
        where: 'path = ?',
        whereArgs: [file.path],
        limit: 1,
      );
      if (existing.isNotEmpty &&
          existing.first['modified_ms'] == modMs &&
          existing.first['size_bytes'] == stat.size) {
        return;
      }

      final text = await DocumentExtractor.extract(file);
      final ext = DocumentExtractor.extensionOf(file.path);
      final rel = p.relative(file.path, from: rootPath);
      final folderName = p.dirname(rel) == '.'
          ? (isLocalNote ? 'Catatan' : p.basename(rootPath))
          : p.dirname(rel);
      final title = p.basenameWithoutExtension(file.path);
      final words = text.split(RegExp(r'\s+')).where((w) => w.isNotEmpty).length;

      final entry = DocEntry(
        path: file.path,
        title: title,
        folder: folderName,
        ext: ext,
        content: text,
        sizeBytes: stat.size,
        wordCount: words,
        modifiedMs: modMs,
        isLocalNote: isLocalNote,
      );
      await d.insert(
        'docs',
        entry.toMap(),
        conflictAlgorithm: ConflictAlgorithm.replace,
      );
    } catch (_) {}
  }
}
