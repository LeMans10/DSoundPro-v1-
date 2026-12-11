package com.dsoundpro.app;

import android.Manifest;
import android.annotation.SuppressLint;
import android.content.ContentResolver;
import android.content.ContentValues;
import android.content.Intent;
import android.content.SharedPreferences;
import android.content.pm.PackageInfo;
import android.content.pm.PackageManager;
import android.content.res.AssetManager;
import android.graphics.Color;
import android.graphics.Typeface;
import android.net.Uri;
import android.os.Build;
import android.os.Bundle;
import android.os.Environment;
import android.os.Handler;
import android.os.Looper;
import android.provider.MediaStore;
import android.view.Gravity;
import android.view.HapticFeedbackConstants;
import android.view.View;
import android.webkit.JavascriptInterface;
import android.webkit.ValueCallback;
import android.webkit.WebChromeClient;
import android.webkit.WebResourceRequest;
import android.webkit.WebSettings;
import android.webkit.WebView;
import android.webkit.WebViewClient;
import android.widget.FrameLayout;
import android.widget.ImageView;
import android.widget.LinearLayout;
import android.widget.ProgressBar;
import android.widget.TextView;
import android.widget.Toast;

import androidx.activity.result.ActivityResultLauncher;
import androidx.activity.result.contract.ActivityResultContracts;
import androidx.appcompat.app.AppCompatActivity;
import androidx.core.app.ActivityCompat;
import androidx.core.content.ContextCompat;

import com.chaquo.python.PyObject;
import com.chaquo.python.Python;
import com.chaquo.python.android.AndroidPlatform;

import java.io.File;
import java.io.FileOutputStream;
import java.io.InputStream;
import java.net.HttpURLConnection;
import java.net.URL;
import java.net.URLDecoder;

public class MainActivity extends AppCompatActivity {
    private static final int PORT = 8765;
    private static final String BASE_URL = "http://127.0.0.1:" + PORT;

    private WebView webView;
    private LinearLayout splashView;
    private TextView splashStatus;
    private AndroidBridge bridge;
    private ValueCallback<Uri[]> fileUploadCallback;

    private final ActivityResultLauncher<Intent> filePickerLauncher =
            registerForActivityResult(new ActivityResultContracts.StartActivityForResult(), result -> {
                if (fileUploadCallback == null) return;
                Uri[] uris = null;
                if (result.getResultCode() == RESULT_OK && result.getData() != null) {
                    Intent data = result.getData();
                    if (data.getClipData() != null) {
                        int count = data.getClipData().getItemCount();
                        uris = new Uri[count];
                        for (int i = 0; i < count; i++) {
                            uris[i] = data.getClipData().getItemAt(i).getUri();
                        }
                    } else if (data.getData() != null) {
                        uris = new Uri[]{data.getData()};
                    }
                }
                fileUploadCallback.onReceiveValue(uris);
                fileUploadCallback = null;
            });

    @SuppressLint("SetJavaScriptEnabled")
    @Override
    protected void onCreate(Bundle savedInstanceState) {
        super.onCreate(savedInstanceState);
        bridge = new AndroidBridge(this);

        FrameLayout root = new FrameLayout(this);
        root.setBackgroundColor(Color.parseColor("#08080A"));

        webView = new WebView(this);
        webView.setBackgroundColor(Color.parseColor("#08080A"));
        webView.setVisibility(View.INVISIBLE);

        WebSettings ws = webView.getSettings();
        ws.setJavaScriptEnabled(true);
        ws.setDomStorageEnabled(true);
        ws.setDatabaseEnabled(true);
        ws.setMediaPlaybackRequiresUserGesture(false);
        ws.setAllowFileAccess(true);
        ws.setMixedContentMode(WebSettings.MIXED_CONTENT_NEVER_ALLOW);
        ws.setCacheMode(WebSettings.LOAD_DEFAULT);

        webView.addJavascriptInterface(new WebMediaInterface(), "DSoundAndroid");

        AudioKeepAliveService.setActionListener((action, value) ->
                new Handler(Looper.getMainLooper()).post(() -> {
                    if (webView != null) {
                        String js = "window.__dsoundMediaAction && window.__dsoundMediaAction('"
                                + action + "', " + value + ");";
                        webView.evaluateJavascript(js, null);
                    }
                })
        );

        webView.setWebViewClient(new WebViewClient() {
            @Override
            public boolean shouldOverrideUrlLoading(WebView view, WebResourceRequest request) {
                String url = request.getUrl().toString();
                if (url.startsWith(BASE_URL)) {
                    return false;
                }
                try {
                    startActivity(new Intent(Intent.ACTION_VIEW, Uri.parse(url)));
                } catch (Exception ignored) {}
                return true;
            }

            @Override
            public void onPageFinished(WebView view, String url) {
                if (splashView.getVisibility() == View.VISIBLE) {
                    webView.setVisibility(View.VISIBLE);
                    splashView.animate().alpha(0f).setDuration(260)
                            .withEndAction(() -> splashView.setVisibility(View.GONE))
                            .start();
                }
            }
        });

        webView.setWebChromeClient(new WebChromeClient() {
            @Override
            public boolean onShowFileChooser(
                    WebView webView,
                    ValueCallback<Uri[]> filePathCallback,
                    FileChooserParams fileChooserParams
            ) {
                if (fileUploadCallback != null) {
                    fileUploadCallback.onReceiveValue(null);
                }
                fileUploadCallback = filePathCallback;
                Intent intent = new Intent(Intent.ACTION_OPEN_DOCUMENT);
                intent.addCategory(Intent.CATEGORY_OPENABLE);
                boolean wantsJson = false;
                if (fileChooserParams != null && fileChooserParams.getAcceptTypes() != null) {
                    for (String t : fileChooserParams.getAcceptTypes()) {
                        if (t != null && t.toLowerCase().contains("json")) {
                            wantsJson = true;
                            break;
                        }
                    }
                }
                if (wantsJson) {
                    intent.setType("*/*");
                    intent.putExtra(Intent.EXTRA_MIME_TYPES, new String[]{"application/json", "text/plain"});
                } else {
                    intent.setType("audio/*");
                    intent.putExtra(Intent.EXTRA_ALLOW_MULTIPLE, true);
                }
                filePickerLauncher.launch(intent);
                return true;
            }
        });

        // Handle direct file export taps from the web UI -> export music or JSON profile backup
        webView.setDownloadListener((url, userAgent, contentDisposition, mimetype, contentLength) -> {
            if ((url != null && url.contains("/api/profiles/export"))
                    || (mimetype != null && mimetype.toLowerCase().contains("json"))) {
                new Thread(() -> exportJsonProfileToDownloads(url, contentDisposition)).start();
            } else {
                new Thread(() -> exportUrlToMusicFolder(url, contentDisposition, mimetype)).start();
            }
        });

        // Sleek dark splash overlay while embedded Python initializes
        splashView = new LinearLayout(this);
        splashView.setOrientation(LinearLayout.VERTICAL);
        splashView.setGravity(Gravity.CENTER);
        splashView.setBackgroundColor(Color.parseColor("#08080A"));
        splashView.setPadding(64, 64, 64, 64);

        ImageView logoImg = new ImageView(this);
        logoImg.setImageResource(R.mipmap.ic_launcher);
        int logoPx = Math.round(96 * getResources().getDisplayMetrics().density);
        LinearLayout.LayoutParams logoLp = new LinearLayout.LayoutParams(logoPx, logoPx);
        logoLp.bottomMargin = Math.round(16 * getResources().getDisplayMetrics().density);
        logoImg.setLayoutParams(logoLp);

        TextView title = new TextView(this);
        title.setText("DSoundPro");
        title.setTextColor(Color.parseColor("#6088FF"));
        title.setTextSize(34f);
        title.setTypeface(Typeface.DEFAULT_BOLD);
        title.setGravity(Gravity.CENTER);

        TextView sub = new TextView(this);
        sub.setText("Tu Música Sin Límites");
        sub.setTextColor(Color.parseColor("#A1A1AA"));
        sub.setTextSize(15f);
        sub.setGravity(Gravity.CENTER);
        sub.setPadding(0, 8, 0, 40);

        ProgressBar pb = new ProgressBar(this);
        splashStatus = new TextView(this);
        splashStatus.setText("Iniciando motor de audio Python...");
        splashStatus.setTextColor(Color.parseColor("#71717A"));
        splashStatus.setTextSize(13f);
        splashStatus.setGravity(Gravity.CENTER);
        splashStatus.setPadding(0, 20, 0, 0);

        splashView.addView(logoImg);
        splashView.addView(title);
        splashView.addView(sub);
        splashView.addView(pb);
        splashView.addView(splashStatus);

        root.addView(webView, new FrameLayout.LayoutParams(
                FrameLayout.LayoutParams.MATCH_PARENT,
                FrameLayout.LayoutParams.MATCH_PARENT
        ));
        root.addView(splashView, new FrameLayout.LayoutParams(
                FrameLayout.LayoutParams.MATCH_PARENT,
                FrameLayout.LayoutParams.MATCH_PARENT
        ));
        setContentView(root);

        requestNeededPermissions();
        startKeepAliveService();
        bootEmbeddedPython();
    }

    private void requestNeededPermissions() {
        if (Build.VERSION.SDK_INT >= 33) {
            if (ContextCompat.checkSelfPermission(this, Manifest.permission.POST_NOTIFICATIONS)
                    != PackageManager.PERMISSION_GRANTED) {
                ActivityCompat.requestPermissions(this,
                        new String[]{Manifest.permission.POST_NOTIFICATIONS, Manifest.permission.READ_MEDIA_AUDIO},
                        101);
            }
        } else if (Build.VERSION.SDK_INT <= 28) {
            if (ContextCompat.checkSelfPermission(this, Manifest.permission.WRITE_EXTERNAL_STORAGE)
                    != PackageManager.PERMISSION_GRANTED) {
                ActivityCompat.requestPermissions(this,
                        new String[]{Manifest.permission.WRITE_EXTERNAL_STORAGE, Manifest.permission.READ_EXTERNAL_STORAGE},
                        102);
            }
        }
    }

    private void startKeepAliveService() {
        try {
            Intent svc = new Intent(this, AudioKeepAliveService.class);
            if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.O) {
                startForegroundService(svc);
            } else {
                startService(svc);
            }
        } catch (Exception ignored) {}
    }

    private void bootEmbeddedPython() {
        new Thread(() -> {
            try {
                File staticDir = new File(getFilesDir(), "static");
                syncStaticAssetsIfNeeded(staticDir);

                if (!Python.isStarted()) {
                    Python.start(new AndroidPlatform(this));
                }
                Python py = Python.getInstance();
                PyObject mod = py.getModule("mobile_backend");
                mod.callAttr("start_server", getFilesDir().getAbsolutePath(), staticDir.getAbsolutePath(), PORT, bridge);

                // Wait until localhost responds
                for (int i = 0; i < 40; i++) {
                    if (isServerHealthy()) break;
                    Thread.sleep(150);
                }

                new Handler(Looper.getMainLooper()).post(() -> webView.loadUrl(BASE_URL));
            } catch (Exception e) {
                new Handler(Looper.getMainLooper()).post(() ->
                        splashStatus.setText("Error al iniciar: " + e.getMessage())
                );
            }
        }).start();
    }

    private boolean isServerHealthy() {
        try {
            HttpURLConnection conn = (HttpURLConnection) new URL(BASE_URL + "/api/health").openConnection();
            conn.setConnectTimeout(500);
            conn.setReadTimeout(500);
            int code = conn.getResponseCode();
            conn.disconnect();
            return code == 200;
        } catch (Exception e) {
            return false;
        }
    }

    private void syncStaticAssetsIfNeeded(File staticDir) throws Exception {
        SharedPreferences prefs = getSharedPreferences("dsoundpro_assets", MODE_PRIVATE);
        long currentStamp = 0L;
        try {
            PackageInfo pi = getPackageManager().getPackageInfo(getPackageName(), 0);
            currentStamp = pi.lastUpdateTime;
        } catch (Exception ignored) {}
        long savedStamp = prefs.getLong("static_stamp", -1L);
        File marker = new File(staticDir, "index.html");
        File faMarker = new File(staticDir, "vendor/fontawesome/css/fontawesome.min.css");
        if (currentStamp > 0L && savedStamp == currentStamp && marker.isFile() && faMarker.isFile()) {
            return;
        }
        copyAssetsFolder("static", staticDir);
        if (currentStamp > 0L) {
            prefs.edit().putLong("static_stamp", currentStamp).apply();
        }
    }

    private void copyAssetsFolder(String assetPath, File destDir) throws Exception {
        AssetManager am = getAssets();
        String[] entries = am.list(assetPath);
        if (entries == null || entries.length == 0) {
            File parent = destDir.getParentFile();
            if (parent != null && !parent.exists()) parent.mkdirs();
            try (InputStream in = am.open(assetPath);
                 FileOutputStream out = new FileOutputStream(destDir)) {
                byte[] buf = new byte[16384];
                int n;
                while ((n = in.read(buf)) > 0) {
                    out.write(buf, 0, n);
                }
            }
        } else {
            if (!destDir.exists()) destDir.mkdirs();
            for (String entry : entries) {
                copyAssetsFolder(assetPath + "/" + entry, new File(destDir, entry));
            }
        }
    }

    private void exportJsonProfileToDownloads(String fileUrl, String contentDisposition) {
        try {
            HttpURLConnection conn = (HttpURLConnection) new URL(fileUrl).openConnection();
            conn.setConnectTimeout(10000);
            conn.setReadTimeout(15000);
            String filename = "dsoundpro_perfil.json";
            String cd = conn.getHeaderField("Content-Disposition");
            if (cd == null) cd = contentDisposition;
            if (cd != null && cd.contains("filename=\"")) {
                int s = cd.indexOf("filename=\"") + 10;
                int e = cd.indexOf("\"", s);
                if (e > s) filename = cd.substring(s, e);
            }
            byte[] data;
            try (InputStream in = conn.getInputStream();
                 java.io.ByteArrayOutputStream bos = new java.io.ByteArrayOutputStream()) {
                byte[] buf = new byte[16384];
                int n;
                while ((n = in.read(buf)) > 0) bos.write(buf, 0, n);
                data = bos.toByteArray();
            }
            conn.disconnect();

            if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.Q) {
                ContentResolver resolver = getContentResolver();
                ContentValues values = new ContentValues();
                values.put(MediaStore.Downloads.DISPLAY_NAME, filename);
                values.put(MediaStore.Downloads.MIME_TYPE, "application/json");
                values.put(MediaStore.Downloads.RELATIVE_PATH, Environment.DIRECTORY_DOWNLOADS + "/DSoundPro");
                Uri itemUri = resolver.insert(MediaStore.Downloads.EXTERNAL_CONTENT_URI, values);
                if (itemUri != null) {
                    try (java.io.OutputStream out = resolver.openOutputStream(itemUri)) {
                        if (out != null) out.write(data);
                    }
                }
            } else {
                File dlDir = new File(
                        Environment.getExternalStoragePublicDirectory(Environment.DIRECTORY_DOWNLOADS),
                        "DSoundPro"
                );
                if (!dlDir.exists()) dlDir.mkdirs();
                try (FileOutputStream out = new FileOutputStream(new File(dlDir, filename))) {
                    out.write(data);
                }
            }
            bridge.showToast("Perfil guardado en Descargas/DSoundPro: " + filename);
        } catch (Exception e) {
            bridge.showToast("No se pudo exportar el perfil");
        }
    }

    private void exportUrlToMusicFolder(String fileUrl, String contentDisposition, String mime) {
        try {
            HttpURLConnection conn = (HttpURLConnection) new URL(fileUrl).openConnection();
            conn.setConnectTimeout(10000);
            conn.setReadTimeout(20000);
            String filename = "DSoundPro_track.m4a";
            String cd = conn.getHeaderField("Content-Disposition");
            if (cd == null) cd = contentDisposition;
            if (cd != null && cd.contains("filename*=UTF-8''")) {
                filename = URLDecoder.decode(cd.substring(cd.indexOf("filename*=UTF-8''") + 17).trim(), "UTF-8");
            } else if (cd != null && cd.contains("filename=\"")) {
                int s = cd.indexOf("filename=\"") + 10;
                int e = cd.indexOf("\"", s);
                if (e > s) filename = cd.substring(s, e);
            }
            File tmp = new File(getCacheDir(), filename);
            try (InputStream in = conn.getInputStream();
                 FileOutputStream out = new FileOutputStream(tmp)) {
                byte[] buf = new byte[65536];
                int n;
                while ((n = in.read(buf)) > 0) out.write(buf, 0, n);
            }
            conn.disconnect();
            bridge.exportToPublicMusic(tmp.getAbsolutePath(), filename, mime != null ? mime : "audio/mp4");
            tmp.delete();
        } catch (Exception e) {
            new Handler(Looper.getMainLooper()).post(() ->
                    Toast.makeText(this, "No se pudo exportar el archivo", Toast.LENGTH_SHORT).show()
            );
        }
    }

    @Override
    public void onBackPressed() {
        webView.evaluateJavascript(
                "(function(){ return window.__dsoundHandleBack ? window.__dsoundHandleBack() : 'exit'; })()",
                res -> {
                    if (res != null && res.contains("handled")) return;
                    if (webView.canGoBack()) {
                        webView.goBack();
                    } else {
                        moveTaskToBack(true);
                    }
                }
        );
    }

    private class WebMediaInterface {
        @JavascriptInterface
        public void updatePlaybackState(
                String title,
                String artist,
                String album,
                String coverUrl,
                boolean isPlaying,
                long positionMs,
                long durationMs,
                float playbackRate
        ) {
            updatePlaybackStateEx(
                    title, artist, album, coverUrl, isPlaying,
                    positionMs, durationMs, playbackRate, false, "Apagado"
            );
        }

        @JavascriptInterface
        public void updatePlaybackStateEx(
                String title,
                String artist,
                String album,
                String coverUrl,
                boolean isPlaying,
                long positionMs,
                long durationMs,
                float playbackRate,
                boolean isLiked,
                String sleepLabel
        ) {
            try {
                Intent svc = new Intent(MainActivity.this, AudioKeepAliveService.class);
                svc.setAction(AudioKeepAliveService.ACTION_UPDATE_MEDIA);
                svc.putExtra(AudioKeepAliveService.EXTRA_TITLE, title != null ? title : "DSoundPro");
                svc.putExtra(AudioKeepAliveService.EXTRA_ARTIST, artist != null ? artist : "DSoundPro");
                svc.putExtra(AudioKeepAliveService.EXTRA_ALBUM, album != null ? album : "DSoundPro");
                svc.putExtra(AudioKeepAliveService.EXTRA_COVER_URL, coverUrl != null ? coverUrl : "");
                svc.putExtra(AudioKeepAliveService.EXTRA_IS_PLAYING, isPlaying);
                svc.putExtra(AudioKeepAliveService.EXTRA_POSITION_MS, positionMs);
                svc.putExtra(AudioKeepAliveService.EXTRA_DURATION_MS, durationMs);
                svc.putExtra(AudioKeepAliveService.EXTRA_PLAYBACK_RATE, playbackRate);
                svc.putExtra(AudioKeepAliveService.EXTRA_IS_LIKED, isLiked);
                svc.putExtra(AudioKeepAliveService.EXTRA_SLEEP_LABEL, sleepLabel != null ? sleepLabel : "Apagado");
                try {
                    startService(svc);
                } catch (Exception e) {
                    if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.O) {
                        startForegroundService(svc);
                    }
                }
            } catch (Exception ignored) {}
        }

        @JavascriptInterface
        public void setNativeSleepTimer(long durationMs) {
            try {
                Intent svc = new Intent(MainActivity.this, AudioKeepAliveService.class);
                svc.setAction(AudioKeepAliveService.ACTION_SET_SLEEP_TIMER);
                svc.putExtra(AudioKeepAliveService.EXTRA_SLEEP_DURATION_MS, Math.max(0L, durationMs));
                try {
                    startService(svc);
                } catch (Exception e) {
                    if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.O) {
                        startForegroundService(svc);
                    }
                }
            } catch (Exception ignored) {}
        }

        @JavascriptInterface
        public void haptic(String style) {
            new Handler(Looper.getMainLooper()).post(() -> {
                if (webView == null) return;
                int code = HapticFeedbackConstants.CLOCK_TICK;
                if ("confirm".equals(style) && Build.VERSION.SDK_INT >= Build.VERSION_CODES.R) {
                    code = HapticFeedbackConstants.CONFIRM;
                } else if ("tap".equals(style)) {
                    code = HapticFeedbackConstants.CONTEXT_CLICK;
                }
                webView.performHapticFeedback(code);
            });
        }

        @JavascriptInterface
        public void showNativeToast(String message) {
            if (message == null || message.trim().isEmpty()) return;
            new Handler(Looper.getMainLooper()).post(() ->
                    Toast.makeText(MainActivity.this, message, Toast.LENGTH_SHORT).show()
            );
        }
    }

    @Override
    protected void onDestroy() {
        super.onDestroy();
        AudioKeepAliveService.setActionListener(null);
        try {
            stopService(new Intent(this, AudioKeepAliveService.class));
        } catch (Exception ignored) {}
    }
}
