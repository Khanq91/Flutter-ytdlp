// lib/models/playlist_entry.dart

import 'package:flutter_ytdlp/utils/duration_format.dart';

import 'video_info.dart';

class PlaylistEntry {
  final String id;
  final String title;
  final String? thumbnail;
  final int? duration;
  final String url;
  final String? uploader;
  final String? availability;

  /// true = được chọn để tải
  final bool selected;

  const PlaylistEntry({
    required this.id,
    required this.title,
    this.thumbnail,
    this.duration,
    required this.url,
    this.uploader,
    this.availability,
    this.selected = true,
  });

  factory PlaylistEntry.fromJson(Map<String, dynamic> json) {
    final entry = PlaylistEntry(
      id: json['id'] as String? ?? '',
      title: json['title'] as String? ?? 'Không có tiêu đề',
      thumbnail: json['thumbnail'] as String?,
      duration: (json['duration'] as num?)?.toInt(),
      url: json['url'] as String? ?? '',
      uploader: json['uploader'] as String?,
      availability: json['availability'] as String?,
    );
    return entry.copyWith(selected: entry.isPlayable);
  }

  PlaylistEntry copyWith({bool? selected}) {
    return PlaylistEntry(
      id: id,
      title: title,
      thumbnail: thumbnail,
      duration: duration,
      url: url,
      uploader: uploader,
      availability: availability,
      selected: isPlayable && (selected ?? this.selected),
    );
  }

  bool get isPlayable => unavailableLabel == null;

  String? get unavailableLabel {
    final name = title.trim().toLowerCase();
    if (availability == 'deleted' ||
        const {
          '[deleted video]',
          'deleted video',
          '[video đã xóa]',
        }.contains(name)) {
      return 'Video đã bị xóa';
    }
    if (availability == 'private' ||
        const {
          '[private video]',
          'private video',
          '[video riêng tư]',
        }.contains(name)) {
      return 'Video riêng tư';
    }
    if (id.isEmpty ||
        url.isEmpty ||
        const {
          'unavailable',
          'needs_auth',
          'subscriber_only',
          'premium_only',
        }.contains(availability) ||
        const {
          '[unavailable video]',
          'unavailable video',
          '[video không có sẵn]',
        }.contains(name)) {
      return 'Video không khả dụng';
    }
    return null;
  }

  String get formattedDuration =>
      duration == null ? '' : Duration(seconds: duration!).clock;

  /// Single-video [VideoInfo] so this entry can be enqueued on its own.
  /// Formats stay empty: playlist downloads use presets, not per-video formats.
  VideoInfo toVideoInfo({required VideoPlatform platform}) => VideoInfo(
    id: id,
    title: title,
    thumbnail: thumbnail,
    duration: duration,
    platform: platform,
    type: VideoType.video,
    skippedCount: null,
    formats: const [],
    url: url,
    uploader: uploader,
  );

  @override
  bool operator ==(Object other) =>
      identical(this, other) || (other is PlaylistEntry && other.id == id);

  @override
  int get hashCode => id.hashCode;
}
