import 'dart:convert';
import 'dart:io';

import 'package:archive/archive.dart';
import 'package:syncfusion_flutter_pdf/pdf.dart';
import 'package:xml/xml.dart';

class DocumentExtractor {
  static const supportedExtensions = {
    'pdf',
    'docx',
    'xlsx',
    'pptx',
    'md',
    'txt',
    'csv',
    'json',
    'log',
  };

  static bool isSupported(String path) {
    final dot = path.lastIndexOf('.');
    if (dot < 0 || dot == path.length - 1) return false;
    final ext = path.substring(dot + 1).toLowerCase();
    return supportedExtensions.contains(ext);
  }

  static String extensionOf(String path) {
    final dot = path.lastIndexOf('.');
    if (dot < 0 || dot == path.length - 1) return '';
    return path.substring(dot + 1).toLowerCase();
  }

  static Future<String> extract(File file) async {
    final ext = extensionOf(file.path);
    try {
      switch (ext) {
        case 'pdf':
          return await _extractPdf(file);
        case 'docx':
          return await _extractDocx(file);
        case 'xlsx':
          return await _extractXlsx(file);
        case 'pptx':
          return await _extractPptx(file);
        case 'md':
        case 'txt':
        case 'csv':
        case 'json':
        case 'log':
          return await _extractPlainText(file);
        default:
          return '';
      }
    } catch (_) {
      return '';
    }
  }

  static Future<String> _extractPlainText(File file) async {
    final bytes = await file.readAsBytes();
    try {
      return utf8.decode(bytes);
    } catch (_) {
      return latin1.decode(bytes);
    }
  }

  static Future<String> _extractPdf(File file) async {
    final bytes = await file.readAsBytes();
    final document = PdfDocument(inputBytes: bytes);
    try {
      final extractor = PdfTextExtractor(document);
      final buf = StringBuffer();
      final total = document.pages.count;
      for (var i = 0; i < total; i++) {
        final pageText = extractor.extractText(
          startPageIndex: i,
          endPageIndex: i,
        ).trim();
        if (pageText.isNotEmpty) {
          buf.writeln('[Halaman ${i + 1}]');
          buf.writeln(pageText);
          buf.writeln();
        }
      }
      return buf.toString().trim();
    } finally {
      document.dispose();
    }
  }

  static Future<String> _extractDocx(File file) async {
    final bytes = await file.readAsBytes();
    final archive = ZipDecoder().decodeBytes(bytes);
    final docEntry = archive.findFile('word/document.xml');
    if (docEntry == null) return '';
    final xmlStr = utf8.decode(docEntry.content as List<int>, allowMalformed: true);
    final doc = XmlDocument.parse(xmlStr);
    final lines = <String>[];
    for (final p in doc.findAllElements('w:p')) {
      final text = p.findAllElements('w:t').map((e) => e.innerText).join();
      if (text.trim().isNotEmpty) lines.add(text.trim());
    }
    return lines.join('\n');
  }

  static Future<String> _extractXlsx(File file) async {
    final bytes = await file.readAsBytes();
    final archive = ZipDecoder().decodeBytes(bytes);
    final shared = <String>[];
    final sharedEntry = archive.findFile('xl/sharedStrings.xml');
    if (sharedEntry != null) {
      final sXml = XmlDocument.parse(
        utf8.decode(sharedEntry.content as List<int>, allowMalformed: true),
      );
      for (final si in sXml.findAllElements('si')) {
        shared.add(si.findAllElements('t').map((e) => e.innerText).join());
      }
    }

    final sheets = archive.files
        .where((f) => f.name.startsWith('xl/worksheets/sheet') && f.name.endsWith('.xml'))
        .toList()
      ..sort((a, b) => a.name.compareTo(b.name));

    final out = StringBuffer();
    for (var idx = 0; idx < sheets.length; idx++) {
      final sheetXml = XmlDocument.parse(
        utf8.decode(sheets[idx].content as List<int>, allowMalformed: true),
      );
      final rows = <String>[];
      for (final row in sheetXml.findAllElements('row')) {
        final cells = <String>[];
        for (final c in row.findAllElements('c')) {
          final type = c.getAttribute('t');
          final v = c.getElement('v')?.innerText;
          if (v == null || v.isEmpty) continue;
          if (type == 's') {
            final i = int.tryParse(v);
            if (i != null && i >= 0 && i < shared.length) {
              cells.add(shared[i]);
            }
          } else {
            cells.add(v);
          }
        }
        if (cells.isNotEmpty) rows.add(cells.join(' | '));
      }
      if (rows.isNotEmpty) {
        out.writeln('[Sheet ${idx + 1}]');
        out.writeln(rows.join('\n'));
        out.writeln();
      }
    }
    return out.toString().trim();
  }

  static Future<String> _extractPptx(File file) async {
    final bytes = await file.readAsBytes();
    final archive = ZipDecoder().decodeBytes(bytes);
    final slides = archive.files
        .where((f) => f.name.startsWith('ppt/slides/slide') && f.name.endsWith('.xml'))
        .toList()
      ..sort((a, b) => a.name.compareTo(b.name));

    final out = StringBuffer();
    for (var idx = 0; idx < slides.length; idx++) {
      final xmlDoc = XmlDocument.parse(
        utf8.decode(slides[idx].content as List<int>, allowMalformed: true),
      );
      final texts = xmlDoc
          .findAllElements('a:t')
          .map((e) => e.innerText.trim())
          .where((t) => t.isNotEmpty)
          .toList();
      if (texts.isNotEmpty) {
        out.writeln('[Slide ${idx + 1}]');
        out.writeln(texts.join('\n'));
        out.writeln();
      }
    }
    return out.toString().trim();
  }
}
