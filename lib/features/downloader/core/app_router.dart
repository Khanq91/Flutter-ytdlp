import 'package:flutter/material.dart';

import '../models/playlist_entry.dart';
import '../models/video_info.dart';
import '../screens/analyze/analyze_screen.dart';
import '../screens/download/download_screen.dart';
import '../screens/format/format_screen.dart';
import '../screens/playlist_picker/playlist_picker_screen.dart';
import '../screens/summary/summary_screen.dart';

class AppRoutes {
  static const String analyze        = '/dl/analyze';
  static const String playlistPicker = '/dl/playlist-picker';
  static const String format = '/dl/format';
  static const String download = '/dl/download';
  static const String summary = '/dl/summary';
}

class PlaylistPickerArgs {
  final VideoInfo info;
  final bool skipExistingFiles;

  const PlaylistPickerArgs(this.info, {required this.skipExistingFiles});
}

class FormatScreenArgs {
  final VideoInfo videoInfo;
  final List<PlaylistEntry>? selectedEntries;
  final bool skipExistingPlaylistFiles;

  const FormatScreenArgs({
    required this.videoInfo,
    this.selectedEntries,
    this.skipExistingPlaylistFiles = false,
  });
}

class AppRouter {
  static Route<dynamic> onGenerateRoute(RouteSettings settings) {
    switch (settings.name) {
      case AppRoutes.analyze:
        return _slide(const AnalyzeScreen(), settings);

      case AppRoutes.playlistPicker:
        final args = settings.arguments as PlaylistPickerArgs;
        return _slide(
          PlaylistPickerScreen(
            playlistInfo: args.info,
            skipExistingFiles: args.skipExistingFiles,
          ),
          settings,
        );

      case AppRoutes.format:
        final args = settings.arguments as FormatScreenArgs;
        return _slide(
          FormatScreen(
            videoInfo: args.videoInfo,
            selectedEntries: args.selectedEntries,
            skipExistingPlaylistFiles: args.skipExistingPlaylistFiles,
          ),
          settings,
        );

      case AppRoutes.download:
        return _slide(const DownloadScreen(), settings);

      case AppRoutes.summary:
        return _slide(const SummaryScreen(), settings);

      default:
        return _slide(const AnalyzeScreen(), settings);
    }
  }

  static PageRouteBuilder _slide(Widget page, RouteSettings settings) {
    return PageRouteBuilder(
      settings: settings,
      pageBuilder: (_, __, ___) => page,
      transitionsBuilder: (_, animation, __, child) {
        final curved = CurvedAnimation(
          parent: animation,
          curve: Curves.easeOutCubic,
        );
        return SlideTransition(
          position: Tween<Offset>(
            begin: const Offset(1.0, 0.0),
            end: Offset.zero,
          ).animate(curved),
          child: child,
        );
      },
      transitionDuration: const Duration(milliseconds: 320),
    );
  }
}
