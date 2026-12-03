import 'package:flutter/material.dart';

import 'models/doc_entry.dart';
import 'screens/folders_screen.dart';
import 'screens/note_editor_screen.dart';
import 'screens/notes_screen.dart';
import 'screens/search_screen.dart';
import 'services/vault_database.dart';
import 'theme/app_theme.dart';

void main() {
  WidgetsFlutterBinding.ensureInitialized();
  runApp(const ObsidianSakuApp());
}

class ObsidianSakuApp extends StatefulWidget {
  const ObsidianSakuApp({super.key});

  @override
  State<ObsidianSakuApp> createState() => _ObsidianSakuAppState();
}

class _ObsidianSakuAppState extends State<ObsidianSakuApp> {
  ThemeMode _themeMode = ThemeMode.system;

  @override
  void initState() {
    super.initState();
    _loadTheme();
  }

  Future<void> _loadTheme() async {
    final pref = await VaultDatabase.instance.loadThemePref();
    if (!mounted) return;
    setState(() {
      _themeMode = switch (pref) {
        'light' => ThemeMode.light,
        'dark' => ThemeMode.dark,
        _ => ThemeMode.system,
      };
    });
  }

  void _setTheme(ThemeMode mode) {
    setState(() => _themeMode = mode);
    final str = switch (mode) {
      ThemeMode.light => 'light',
      ThemeMode.dark => 'dark',
      ThemeMode.system => 'system',
    };
    VaultDatabase.instance.saveThemePref(str);
  }

  @override
  Widget build(BuildContext context) {
    return MaterialApp(
      title: 'Obsidian Saku',
      debugShowCheckedModeBanner: false,
      theme: AppTheme.light(),
      darkTheme: AppTheme.dark(),
      themeMode: _themeMode,
      home: HomeShell(
        themeMode: _themeMode,
        onThemeChanged: _setTheme,
      ),
    );
  }
}

class HomeShell extends StatefulWidget {
  final ThemeMode themeMode;
  final ValueChanged<ThemeMode> onThemeChanged;

  const HomeShell({
    super.key,
    required this.themeMode,
    required this.onThemeChanged,
  });

  @override
  State<HomeShell> createState() => _HomeShellState();
}

class _HomeShellState extends State<HomeShell> {
  int _tabIndex = 0;
  int _refreshToken = 0;

  void _bumpRefresh() => setState(() => _refreshToken++);

  Future<void> _openNewNote() async {
    final created = await Navigator.of(context).push<DocEntry>(
      MaterialPageRoute(builder: (_) => const NoteEditorScreen()),
    );
    if (created != null) {
      _bumpRefresh();
      setState(() => _tabIndex = 1);
    }
  }

  @override
  Widget build(BuildContext context) {
    final pages = [
      SearchScreen(
        refreshToken: _refreshToken,
        onPickFolderRequested: () => setState(() => _tabIndex = 2),
        onCreateNoteRequested: _openNewNote,
      ),
      NotesScreen(
        refreshToken: _refreshToken,
        onChanged: _bumpRefresh,
      ),
      FoldersScreen(
        themeMode: widget.themeMode,
        onThemeChanged: widget.onThemeChanged,
        onIndexUpdated: _bumpRefresh,
      ),
    ];

    return Scaffold(
      body: IndexedStack(
        index: _tabIndex,
        children: pages,
      ),
      bottomNavigationBar: NavigationBar(
        selectedIndex: _tabIndex,
        onDestinationSelected: (i) => setState(() => _tabIndex = i),
        destinations: const [
          NavigationDestination(
            icon: Icon(Icons.search_outlined),
            selectedIcon: Icon(Icons.search),
            label: 'Cari',
          ),
          NavigationDestination(
            icon: Icon(Icons.edit_note_outlined),
            selectedIcon: Icon(Icons.edit_note),
            label: 'Catatan',
          ),
          NavigationDestination(
            icon: Icon(Icons.folder_outlined),
            selectedIcon: Icon(Icons.folder),
            label: 'Folder',
          ),
        ],
      ),
    );
  }
}
