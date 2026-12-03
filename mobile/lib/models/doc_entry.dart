import 'package:flutter/material.dart';

class DocEntry {
  final String path;
  final String title;
  final String folder;
  final String ext;
  final String content;
  final int sizeBytes;
  final int wordCount;
  final int modifiedMs;
  final bool isLocalNote;

  const DocEntry({
    required this.path,
    required this.title,
    required this.folder,
    required this.ext,
    required this.content,
    required this.sizeBytes,
    required this.wordCount,
    required this.modifiedMs,
    required this.isLocalNote,
  });

  Map<String, Object?> toMap() => {
        'path': path,
        'title': title,
        'folder': folder,
        'ext': ext,
        'content': content,
        'size_bytes': sizeBytes,
        'word_count': wordCount,
        'modified_ms': modifiedMs,
        'is_local_note': isLocalNote ? 1 : 0,
      };

  factory DocEntry.fromMap(Map<String, Object?> map) => DocEntry(
        path: map['path'] as String,
        title: map['title'] as String,
        folder: map['folder'] as String,
        ext: map['ext'] as String,
        content: map['content'] as String,
        sizeBytes: (map['size_bytes'] as int?) ?? 0,
        wordCount: (map['word_count'] as int?) ?? 0,
        modifiedMs: (map['modified_ms'] as int?) ?? 0,
        isLocalNote: ((map['is_local_note'] as int?) ?? 0) == 1,
      );

  String get categoryLabel {
    switch (ext) {
      case 'pdf':
        return 'PDF';
      case 'docx':
        return 'Word';
      case 'xlsx':
        return 'Excel';
      case 'pptx':
        return 'PPT';
      case 'md':
        return isLocalNote ? 'Catatan' : 'Markdown';
      default:
        return ext.toUpperCase();
    }
  }

  Color categoryColor(Brightness brightness) {
    final isDark = brightness == Brightness.dark;
    switch (ext) {
      case 'pdf':
        return isDark ? const Color(0xFFFF7B72) : const Color(0xFFC92A2A);
      case 'docx':
        return isDark ? const Color(0xFF74C0FC) : const Color(0xFF1864AB);
      case 'xlsx':
        return isDark ? const Color(0xFF69DB7C) : const Color(0xFF2B8A3E);
      case 'pptx':
        return isDark ? const Color(0xFFFFA94D) : const Color(0xFFD9480F);
      default:
        return isDark ? const Color(0xFF91A7FF) : const Color(0xFF3B5BDB);
    }
  }

  IconData get categoryIcon {
    switch (ext) {
      case 'pdf':
        return Icons.picture_as_pdf_outlined;
      case 'docx':
        return Icons.description_outlined;
      case 'xlsx':
        return Icons.table_chart_outlined;
      case 'pptx':
        return Icons.slideshow_outlined;
      case 'md':
        return Icons.edit_note_outlined;
      default:
        return Icons.article_outlined;
    }
  }

  String get formattedSize {
    if (sizeBytes < 1024) return '$sizeBytes B';
    if (sizeBytes < 1024 * 1024) {
      return '${(sizeBytes / 1024).toStringAsFixed(1)} KB';
    }
    return '${(sizeBytes / (1024 * 1024)).toStringAsFixed(1)} MB';
  }

  String snippetFor(String query, {int maxLen = 130}) {
    final clean = content.replaceAll(RegExp(r'\s+'), ' ').trim();
    if (clean.isEmpty) return '(Berkas tanpa teks terbaca)';
    final q = query.trim().toLowerCase();
    if (q.isEmpty) {
      return clean.length <= maxLen ? clean : '${clean.substring(0, maxLen)}…';
    }
    final idx = clean.toLowerCase().indexOf(q);
    if (idx < 0) {
      return clean.length <= maxLen ? clean : '${clean.substring(0, maxLen)}…';
    }
    final start = (idx - 35).clamp(0, clean.length);
    final end = (idx + q.length + 85).clamp(0, clean.length);
    final prefix = start > 0 ? '…' : '';
    final suffix = end < clean.length ? '…' : '';
    return '$prefix${clean.substring(start, end)}$suffix';
  }
}
