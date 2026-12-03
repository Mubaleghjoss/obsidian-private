import 'dart:convert';
import 'dart:io';

import 'package:archive/archive.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:obsidian_mobile/models/doc_entry.dart';
import 'package:obsidian_mobile/services/document_extractor.dart';
import 'package:obsidian_mobile/services/vault_database.dart';

void main() {
  test('DocEntry snippetFor centers around matching query', () {
    const entry = DocEntry(
      path: '/tmp/contoh.md',
      title: 'Laporan',
      folder: 'Catatan',
      ext: 'md',
      content: 'Pendahuluan rapat mingguan membahas anggaran operasional sekolah dan jadwal ujian semester genap.',
      sizeBytes: 200,
      wordCount: 12,
      modifiedMs: 1000,
      isLocalNote: true,
    );

    final snippet = entry.snippetFor('anggaran');
    expect(snippet, contains('anggaran'));
    expect(entry.formattedSize, '200 B');
    expect(entry.categoryLabel, 'Catatan');
  });

  test('DocumentExtractor extracts text from docx archive', () async {
    final dir = await Directory.systemTemp.createTemp('obsidian_saku_test_');
    try {
      final archive = Archive();
      const xml = '''<?xml version="1.0" encoding="UTF-8"?>
<w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main">
  <w:body>
    <w:p><w:r><w:t>Halo dari Word</w:t></w:r></w:p>
    <w:p><w:r><w:t>Data penting 2026</w:t></w:r></w:p>
  </w:body>
</w:document>''';
      final bytes = utf8.encode(xml);
      archive.addFile(ArchiveFile('word/document.xml', bytes.length, bytes));
      final zipBytes = ZipEncoder().encode(archive);

      final file = File('${dir.path}/tes.docx');
      await file.writeAsBytes(zipBytes);

      final extracted = await DocumentExtractor.extract(file);
      expect(extracted, contains('Halo dari Word'));
      expect(extracted, contains('Data penting 2026'));
    } finally {
      await dir.delete(recursive: true);
    }
  });

  test('VaultDatabase.shouldSkipDir protects Android system & hidden folders', () {
    expect(VaultDatabase.shouldSkipDir('/storage/emulated/0/Android/data'), isTrue);
    expect(VaultDatabase.shouldSkipDir('/storage/emulated/0/Android/obb'), isTrue);
    expect(VaultDatabase.shouldSkipDir('/storage/emulated/0/.thumbnails'), isTrue);
    expect(VaultDatabase.shouldSkipDir('/storage/emulated/0/Download'), isFalse);
    expect(VaultDatabase.shouldSkipDir('/storage/emulated/0/Documents'), isFalse);
  });
}
