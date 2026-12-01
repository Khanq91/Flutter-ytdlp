package com.example.flutter_ytdlp

import android.content.Context
import java.io.File
import java.security.MessageDigest
import org.json.JSONArray

internal object PlaylistDownloadIndex {
    private const val PREFERENCES_NAME = "playlist_download_files"

    fun existingVideoIds(
        context: Context,
        outputDirectory: String,
        formatId: String,
        extension: String,
        videoIds: List<String>,
    ): List<String> {
        val directory = File(outputDirectory).canonicalFile
        val preferences = context.getSharedPreferences(PREFERENCES_NAME, Context.MODE_PRIVATE)
        return videoIds.filter { videoId ->
            val filename = preferences.getString(key(directory, formatId, extension, videoId), null)
                ?: return@filter false
            val file = File(directory, filename)
            file.canonicalFile.parentFile == directory && file.isFile && file.length() > 0
        }
    }

    fun record(
        context: Context,
        outputDirectory: String,
        formatId: String,
        extension: String,
        videoId: String,
        outputPath: String,
    ) {
        val directory = File(outputDirectory).canonicalFile
        val file = File(outputPath).canonicalFile
        if (file.parentFile != directory || !file.isFile || file.length() <= 0) return
        val saved = context.getSharedPreferences(PREFERENCES_NAME, Context.MODE_PRIVATE).edit()
            .putString(key(directory, formatId, extension, videoId), file.name)
            .commit()
        check(saved) { "Could not save playlist download file" }
    }

    fun filenameProfile(formatId: String, extension: String): String =
        MessageDigest.getInstance("SHA-256")
            .digest(JSONArray(listOf(formatId, extension)).toString().toByteArray(Charsets.UTF_8))
            .take(8)
            .joinToString("") { "%02x".format(it) }

    private fun key(directory: File, formatId: String, extension: String, videoId: String): String =
        JSONArray(listOf(directory.path, formatId, extension, videoId)).toString()
}
