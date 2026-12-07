package com.dsoundpro.app;

import android.content.ContentResolver;
import android.content.ContentValues;
import android.content.Context;
import android.media.MediaScannerConnection;
import android.net.Uri;
import android.os.Build;
import android.os.Environment;
import android.os.Handler;
import android.os.Looper;
import android.provider.MediaStore;
import android.widget.Toast;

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

    public void showToast(final String message) {
        new Handler(Looper.getMainLooper()).post(() ->
                Toast.makeText(context, message, Toast.LENGTH_SHORT).show()
        );
    }
}
