package com.example.flutter_ytdlp

import android.media.MediaExtractor
import android.media.MediaFormat
import android.os.Build
import java.io.File
import java.nio.ByteBuffer
import kotlin.math.abs

object MediaFileValidator {
    fun matches(path: String, expectedSeconds: Double, needsVideo: Boolean, needsAudio: Boolean): Boolean {
        val file = File(path)
        if (!file.isFile || !file.canRead() || file.length() == 0L ||
            !expectedSeconds.isFinite() || expectedSeconds <= 0
        ) return false

        val extractor = MediaExtractor()
        return try {
            extractor.setDataSource(path)
            val tracks = (0 until extractor.trackCount).associateWith(extractor::getTrackFormat)
            val video = tracks.entries.firstOrNull { it.value.getString(MediaFormat.KEY_MIME)?.startsWith("video/") == true }
            val audio = tracks.entries.firstOrNull { it.value.getString(MediaFormat.KEY_MIME)?.startsWith("audio/") == true }
            if ((needsVideo && video == null) || (needsAudio && audio == null)) return false
            val selected = listOfNotNull(
                video?.takeIf { needsVideo || !needsAudio },
                audio?.takeIf { needsAudio || !needsVideo },
            )
            val durations = selected.map { track ->
                track.value.takeIf { it.containsKey(MediaFormat.KEY_DURATION) }
                    ?.getLong(MediaFormat.KEY_DURATION)?.takeIf { it > 0 } ?: return false
            }
            val actualDuration = durations.maxOrNull() ?: return false
            val expectedDuration = (expectedSeconds * 1_000_000).toLong()
            val tolerance = (expectedDuration / 50).coerceIn(1_000_000L, 2_000_000L)
            abs(actualDuration - expectedDuration) <= tolerance &&
                selected.zip(durations).all { (track, duration) -> readable(extractor, track.key, duration) }
        } catch (_: Exception) {
            false
        } finally {
            extractor.release()
        }
    }

    private fun readable(extractor: MediaExtractor, index: Int, duration: Long): Boolean {
        extractor.selectTrack(index)
        return try {
            extractor.seekTo(0, MediaExtractor.SEEK_TO_CLOSEST_SYNC)
            if (!readSample(extractor)) return false

            // A readable header can describe a complete video even when the end is missing.
            val nearEnd = duration - minOf(1_000_000L, duration / 2)
            extractor.seekTo(nearEnd, MediaExtractor.SEEK_TO_PREVIOUS_SYNC)
            while (extractor.sampleTime in 0 until nearEnd && extractor.advance()) {
                // Advance past earlier keyframes until a sample near the end is available.
            }
            extractor.sampleTime >= nearEnd && readSample(extractor)
        } finally {
            extractor.unselectTrack(index)
        }
    }

    private fun readSample(extractor: MediaExtractor): Boolean {
        val size = if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.P) {
            extractor.sampleSize.takeIf { it in 1..(16L * 1024 * 1024) }?.toInt() ?: return false
        } else {
            2 * 1024 * 1024
        }
        return extractor.readSampleData(ByteBuffer.allocateDirect(size), 0) > 0
    }
}
