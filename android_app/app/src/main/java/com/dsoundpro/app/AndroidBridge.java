package com.dsoundpro.app;

import android.content.ContentResolver;
import android.content.ContentValues;
import android.content.Context;
import android.database.Cursor;
import android.media.MediaScannerConnection;
import android.net.Uri;
import android.os.Build;
import android.os.Environment;
import android.os.Handler;
import android.os.Looper;
import android.provider.MediaStore;
import android.widget.Toast;

import org.json.JSONArray;
import org.json.JSONObject;

import java.io.File;
import java.io.FileInputStream;
import java.io.FileOutputStream;
import java.io.InputStream;
import java.io.OutputStream;

/**
 * Bridge invoked from embedded Python (Chaquopy) to export downloaded music files
 * straight into Android's public Music/DSoundPro/ folder so ALL external players see them.
 */
public class AndroidBridge {
    private final Context context;

    public AndroidBridge(Context context) {
        this.context = context.getApplicationContext();
    }

    public String exportToPublicMusic(String sourcePath, String displayName, String mimeType) {
        File src = new File(sourcePath);
        if (!src.exists()) {
            return "";
        }
        String safeMime = (mimeType == null || mimeType.isEmpty()) ? "audio/mp4" : mimeType;

        try {
            if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.Q) {
                ContentResolver resolver = context.getContentResolver();
                ContentValues values = new ContentValues();
                values.put(MediaStore.Audio.Media.DISPLAY_NAME, displayName);
                values.put(MediaStore.Audio.Media.MIME_TYPE, safeMime);
                values.put(MediaStore.Audio.Media.RELATIVE_PATH, Environment.DIRECTORY_MUSIC + "/DSoundPro");
                values.put(MediaStore.Audio.Media.IS_MUSIC, 1);
                values.put(MediaStore.Audio.Media.IS_PENDING, 1);

                Uri collection = MediaStore.Audio.Media.getContentUri(MediaStore.VOLUME_EXTERNAL_PRIMARY);
                Uri itemUri = resolver.insert(collection, values);
                if (itemUri == null) {
                    return "";
                }

                try (InputStream in = new FileInputStream(src);
                     OutputStream out = resolver.openOutputStream(itemUri)) {
                    if (out != null) {
                        byte[] buf = new byte[65536];
                        int n;
                        while ((n = in.read(buf)) > 0) {
                            out.write(buf, 0, n);
                        }
                    }
                }

                ContentValues done = new ContentValues();
                done.put(MediaStore.Audio.Media.IS_PENDING, 0);
                resolver.update(itemUri, done, null, null);
                showToast("Guardado en Música/DSoundPro: " + displayName);
                return "Music/DSoundPro/" + displayName;
            } else {
                File musicDir = new File(
                        Environment.getExternalStoragePublicDirectory(Environment.DIRECTORY_MUSIC),
                        "DSoundPro"
                );
                if (!musicDir.exists()) {
                    musicDir.mkdirs();
                }
                File dest = new File(musicDir, displayName);
                try (InputStream in = new FileInputStream(src);
                     OutputStream out = new FileOutputStream(dest)) {
                    byte[] buf = new byte[65536];
                    int n;
                    while ((n = in.read(buf)) > 0) {
                        out.write(buf, 0, n);
                    }
                }
                MediaScannerConnection.scanFile(
                        context,
                        new String[]{dest.getAbsolutePath()},
                        new String[]{safeMime},
                        null
                );
                showToast("Guardado en Música/DSoundPro: " + displayName);
                return dest.getAbsolutePath();
            }
        } catch (Exception e) {
            return "";
        }
    }

    public String scanDeviceMusic() {
        JSONArray results = new JSONArray();
        String[] projection = new String[]{
                MediaStore.Audio.Media.DATA,
                MediaStore.Audio.Media.TITLE,
                MediaStore.Audio.Media.ARTIST,
                MediaStore.Audio.Media.ALBUM,
                MediaStore.Audio.Media.DURATION,
                MediaStore.Audio.Media.SIZE
        };
        String selection = MediaStore.Audio.Media.IS_MUSIC + " != 0 AND "
                + MediaStore.Audio.Media.DURATION + " >= 15000";
        String sortOrder = MediaStore.Audio.Media.DATE_ADDED + " DESC";

        try (Cursor cursor = context.getContentResolver().query(
                MediaStore.Audio.Media.EXTERNAL_CONTENT_URI,
                projection,
                selection,
                null,
                sortOrder
        )) {
            if (cursor == null) {
                return "[]";
            }
            int idxData = cursor.getColumnIndex(MediaStore.Audio.Media.DATA);
            int idxTitle = cursor.getColumnIndex(MediaStore.Audio.Media.TITLE);
            int idxArtist = cursor.getColumnIndex(MediaStore.Audio.Media.ARTIST);
            int idxAlbum = cursor.getColumnIndex(MediaStore.Audio.Media.ALBUM);
            int idxDur = cursor.getColumnIndex(MediaStore.Audio.Media.DURATION);
            int idxSize = cursor.getColumnIndex(MediaStore.Audio.Media.SIZE);

            int count = 0;
            while (cursor.moveToNext() && count < 400) {
                String path = idxData >= 0 ? cursor.getString(idxData) : null;
                if (path == null || path.isEmpty()) continue;
                File f = new File(path);
                if (!f.isFile() || !f.canRead()) continue;

                String lower = path.toLowerCase();
                if (!(lower.endsWith(".mp3") || lower.endsWith(".m4a") || lower.endsWith(".flac")
                        || lower.endsWith(".wav") || lower.endsWith(".ogg") || lower.endsWith(".opus")
                        || lower.endsWith(".aac"))) {
                    continue;
                }

                String ext = lower.substring(lower.lastIndexOf('.') + 1);
                String title = idxTitle >= 0 ? cursor.getString(idxTitle) : f.getName();
                String artist = idxArtist >= 0 ? cursor.getString(idxArtist) : "Artista desconocido";
                if (artist == null || artist.isEmpty() || "<unknown>".equalsIgnoreCase(artist)) {
                    artist = "Artista desconocido";
                }
                String album = idxAlbum >= 0 ? cursor.getString(idxAlbum) : "Música local";
                if (album == null || "<unknown>".equalsIgnoreCase(album)) {
                    album = "Música local";
                }
                long durMs = idxDur >= 0 ? cursor.getLong(idxDur) : 0L;
                long size = idxSize >= 0 ? cursor.getLong(idxSize) : f.length();

                JSONObject obj = new JSONObject();
                obj.put("path", path);
                obj.put("title", title != null ? title : f.getName());
                obj.put("artist", artist);
                obj.put("album", album);
                obj.put("duration", (int) (durMs / 1000L));
                obj.put("size", size);
                obj.put("format", ext);
                results.put(obj);
                count++;
            }
        } catch (Exception ignored) {
            return "[]";
        }
        return results.toString();
    }

    public void showToast(final String message) {
        new Handler(Looper.getMainLooper()).post(() ->
                Toast.makeText(context, message, Toast.LENGTH_SHORT).show()
        );
    }
}
