package com.dsoundpro.app;

import android.Manifest;
import android.annotation.SuppressLint;
import android.content.ContentResolver;
import android.content.ContentValues;
import android.content.Context;
import android.content.Intent;
import android.content.SharedPreferences;
import android.content.pm.PackageInfo;
import android.content.pm.PackageManager;
import android.content.res.AssetManager;
import android.graphics.Color;
import android.graphics.Typeface;
import android.media.AudioDeviceCallback;
import android.media.AudioDeviceInfo;
import android.media.AudioManager;
import android.net.Uri;
import android.os.Build;
import android.os.Bundle;
import android.os.Environment;
import android.os.Handler;
import android.os.Looper;
import android.provider.MediaStore;
import android.provider.Settings;
import android.view.Gravity;
import android.view.HapticFeedbackConstants;
import android.view.View;
import android.view.ViewGroup;
import android.webkit.JavascriptInterface;
import android.webkit.PermissionRequest;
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
import java.util.List;

import org.json.JSONArray;
import org.json.JSONObject;

public class MainActivity extends AppCompatActivity {
    private static final int PORT = 8765;
    private static final String BASE_URL = "http://127.0.0.1:" + PORT;

    private WebView webView;
    private LinearLayout splashView;
    private TextView splashStatus;
    private AndroidBridge bridge;
    private ValueCallback<Uri[]> fileUploadCallback;
    private PermissionRequest pendingCameraPermissionRequest;
    private AudioManager audioManager;
    private AudioDeviceCallback audioDeviceCallback;
    private volatile String activeAudioOutputId = "default";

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
            public void onPermissionRequest(final PermissionRequest request) {
                if (request == null) return;
                Uri origin = request.getOrigin();
                boolean isLocal = origin != null && ("127.0.0.1".equals(origin.getHost()) || "localhost".equals(origin.getHost()));
                boolean wantsCamera = false;
                if (request.getResources() != null) {
                    for (String res : request.getResources()) {
                        if (PermissionRequest.RESOURCE_VIDEO_CAPTURE.equals(res)) {
                            wantsCamera = true;
                            break;
                        }
                    }
                }
                if (!isLocal || !wantsCamera) {
                    request.deny();
                    return;
                }
                runOnUiThread(() -> {
                    if (ContextCompat.checkSelfPermission(MainActivity.this, Manifest.permission.CAMERA)
                            == PackageManager.PERMISSION_GRANTED) {
                        request.grant(new String[]{PermissionRequest.RESOURCE_VIDEO_CAPTURE});
                    } else {
                        if (pendingCameraPermissionRequest != null) {
                            try {
                                pendingCameraPermissionRequest.deny();
                            } catch (Exception ignored) {}
                        }
                        pendingCameraPermissionRequest = request;
                        ActivityCompat.requestPermissions(
                                MainActivity.this,
                                new String[]{Manifest.permission.CAMERA},
                                103
                        );
                    }
                });
            }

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
                boolean wantsCsv = false;
                boolean wantsImage = false;
                if (fileChooserParams != null && fileChooserParams.getAcceptTypes() != null) {
                    for (String t : fileChooserParams.getAcceptTypes()) {
                        if (t == null) continue;
                        String tl = t.toLowerCase();
                        if (tl.contains("json")) {
                            wantsJson = true;
                            break;
                        }
                        if (tl.contains("image")) {
                            wantsImage = true;
                            break;
                        }
                        if (tl.contains("csv") || tl.contains("text") || tl.contains("txt")) {
                            wantsCsv = true;
                        }
                    }
                }
                if (wantsJson) {
                    intent.setType("*/*");
                    intent.putExtra(Intent.EXTRA_MIME_TYPES, new String[]{"application/json", "text/plain"});
                } else if (wantsImage) {
                    intent.setType("image/*");
                } else if (wantsCsv) {
                    intent.setType("*/*");
                    intent.putExtra(Intent.EXTRA_MIME_TYPES, new String[]{
                            "text/csv", "text/comma-separated-values", "text/plain",
                            "application/csv", "application/vnd.ms-excel"
                    });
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
        registerAudioDeviceWatcher();
        startKeepAliveService();
        bootEmbeddedPython();
    }

    private void registerAudioDeviceWatcher() {
        try {
            audioManager = (AudioManager) getSystemService(Context.AUDIO_SERVICE);
            if (audioManager == null) return;
            audioDeviceCallback = new AudioDeviceCallback() {
                @Override
                public void onAudioDevicesAdded(AudioDeviceInfo[] addedDevices) {
                    notifyWebAudioOutputsChanged();
                }

                @Override
                public void onAudioDevicesRemoved(AudioDeviceInfo[] removedDevices) {
                    notifyWebAudioOutputsChanged();
                }
            };
            audioManager.registerAudioDeviceCallback(audioDeviceCallback, new Handler(Looper.getMainLooper()));
        } catch (Exception ignored) {}
    }

    private void notifyWebAudioOutputsChanged() {
        new Handler(Looper.getMainLooper()).post(() -> {
            if (webView != null) {
                webView.evaluateJavascript(
                        "window.__dsoundAudioOutputsChanged && window.__dsoundAudioOutputsChanged();",
                        null
                );
            }
        });
    }

    private String formatAndroidDeviceLabel(AudioDeviceInfo dev) {
        int type = dev.getType();
        String prod = dev.getProductName() != null ? dev.getProductName().toString().trim() : "";
        boolean hasCustomName = !prod.isEmpty() && !prod.equalsIgnoreCase(Build.MODEL);
        switch (type) {
            case AudioDeviceInfo.TYPE_BUILTIN_SPEAKER:
                return "Altavoz del teléfono";
            case AudioDeviceInfo.TYPE_BUILTIN_EARPIECE:
                return "Auricular interno (oreja)";
            case AudioDeviceInfo.TYPE_WIRED_HEADSET:
            case AudioDeviceInfo.TYPE_WIRED_HEADPHONES:
                return hasCustomName ? ("Auriculares con cable (" + prod + ")") : "Auriculares con cable";
            case AudioDeviceInfo.TYPE_BLUETOOTH_A2DP:
                return hasCustomName ? ("Bluetooth — " + prod) : "Dispositivo Bluetooth";
            case AudioDeviceInfo.TYPE_USB_DEVICE:
                return hasCustomName ? ("Audio USB — " + prod) : "Audio USB";
            case AudioDeviceInfo.TYPE_HDMI:
            case AudioDeviceInfo.TYPE_HDMI_ARC:
            case AudioDeviceInfo.TYPE_LINE_ANALOG:
            case AudioDeviceInfo.TYPE_LINE_DIGITAL:
                return hasCustomName ? ("Salida externa — " + prod) : "Salida externa / HDMI";
            default:
                if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.O && type == AudioDeviceInfo.TYPE_USB_HEADSET) {
                    return hasCustomName ? ("Auriculares USB — " + prod) : "Auriculares USB";
                }
                if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.S
                        && (type == AudioDeviceInfo.TYPE_BLE_HEADSET || type == AudioDeviceInfo.TYPE_BLE_SPEAKER)) {
                    return hasCustomName ? ("Bluetooth LE — " + prod) : "Dispositivo Bluetooth LE";
                }
                if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.P && type == AudioDeviceInfo.TYPE_HEARING_AID) {
                    return hasCustomName ? ("Audífono — " + prod) : "Audífono";
                }
                return null;
        }
    }

    private String mapAndroidDeviceKey(AudioDeviceInfo dev) {
        int type = dev.getType();
        if (type == AudioDeviceInfo.TYPE_BUILTIN_SPEAKER) return "speaker";
        if (type == AudioDeviceInfo.TYPE_BUILTIN_EARPIECE) return "earpiece";
        return "dev_" + dev.getId();
    }

    private void resetAndroidAudioRouting() {
        try {
            if (audioManager == null) {
                audioManager = (AudioManager) getSystemService(Context.AUDIO_SERVICE);
            }
            if (audioManager == null) return;
            if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.S) {
                try {
                    audioManager.clearCommunicationDevice();
                } catch (Exception ignored) {}
            }
            try {
                audioManager.stopBluetoothSco();
                audioManager.setBluetoothScoOn(false);
            } catch (Exception ignored) {}
            try {
                audioManager.setSpeakerphoneOn(false);
            } catch (Exception ignored) {}
            try {
                audioManager.setMode(AudioManager.MODE_NORMAL);
            } catch (Exception ignored) {}
        } catch (Exception ignored) {}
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

    @Override
    public void onRequestPermissionsResult(int requestCode, String[] permissions, int[] grantResults) {
        super.onRequestPermissionsResult(requestCode, permissions, grantResults);
        if (requestCode == 103 && pendingCameraPermissionRequest != null) {
            PermissionRequest req = pendingCameraPermissionRequest;
            pendingCameraPermissionRequest = null;
            boolean granted = grantResults != null
                    && grantResults.length > 0
                    && grantResults[0] == PackageManager.PERMISSION_GRANTED;
            try {
                if (granted) {
                    req.grant(new String[]{PermissionRequest.RESOURCE_VIDEO_CAPTURE});
                } else {
                    req.deny();
                }
            } catch (Exception ignored) {}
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

        @JavascriptInterface
        public String getAudioOutputsJson() {
            JSONObject root = new JSONObject();
            JSONArray arr = new JSONArray();
            try {
                JSONObject defObj = new JSONObject();
                defObj.put("id", "default");
                defObj.put("label", "Predeterminado del sistema");
                defObj.put("kind", "default");
                arr.put(defObj);

                if (audioManager == null) {
                    audioManager = (AudioManager) getSystemService(Context.AUDIO_SERVICE);
                }
                if (audioManager != null) {
                    AudioDeviceInfo[] outs = audioManager.getDevices(AudioManager.GET_DEVICES_OUTPUTS);
                    java.util.HashSet<String> seen = new java.util.HashSet<>();
                    for (AudioDeviceInfo dev : outs) {
                        String label = formatAndroidDeviceLabel(dev);
                        if (label == null) continue;
                        String id = mapAndroidDeviceKey(dev);
                        String dedupKey = id.startsWith("dev_") ? (dev.getType() + ":" + label) : id;
                        if (seen.contains(dedupKey)) continue;
                        seen.add(dedupKey);
                        JSONObject item = new JSONObject();
                        item.put("id", id);
                        item.put("label", label);
                        item.put("type", dev.getType());
                        arr.put(item);
                    }
                }
                root.put("activeId", activeAudioOutputId);
                root.put("devices", arr);
                root.put("canOpenSystemPicker", true);
            } catch (Exception ignored) {}
            return root.toString();
        }

        @JavascriptInterface
        public String setAudioOutput(String deviceId) {
            JSONObject res = new JSONObject();
            try {
                if (audioManager == null) {
                    audioManager = (AudioManager) getSystemService(Context.AUDIO_SERVICE);
                }
                String target = (deviceId == null || deviceId.trim().isEmpty()) ? "default" : deviceId.trim();
                if (audioManager == null) {
                    res.put("ok", false);
                    res.put("error", "AudioManager no disponible");
                    return res.toString();
                }

                if ("default".equals(target)) {
                    resetAndroidAudioRouting();
                    activeAudioOutputId = "default";
                    res.put("ok", true);
                    res.put("id", "default");
                    res.put("label", "Predeterminado del sistema");
                    return res.toString();
                }

                if ("speaker".equals(target) || "earpiece".equals(target)) {
                    boolean wantSpeaker = "speaker".equals(target);
                    int wantType = wantSpeaker
                            ? AudioDeviceInfo.TYPE_BUILTIN_SPEAKER
                            : AudioDeviceInfo.TYPE_BUILTIN_EARPIECE;
                    audioManager.setMode(AudioManager.MODE_IN_COMMUNICATION);
                    boolean routed = false;
                    if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.S) {
                        List<AudioDeviceInfo> avail = audioManager.getAvailableCommunicationDevices();
                        for (AudioDeviceInfo d : avail) {
                            if (d.getType() == wantType) {
                                routed = audioManager.setCommunicationDevice(d);
                                break;
                            }
                        }
                    }
                    if (!routed) {
                        audioManager.stopBluetoothSco();
                        audioManager.setBluetoothScoOn(false);
                        audioManager.setSpeakerphoneOn(wantSpeaker);
                    }
                    activeAudioOutputId = target;
                    res.put("ok", true);
                    res.put("id", target);
                    res.put("label", wantSpeaker ? "Altavoz del teléfono" : "Auricular interno (oreja)");
                    return res.toString();
                }

                // External Hi-Fi output (Bluetooth A2DP, Wired headset, USB, HDMI):
                // Restore clean normal stereo routing so Android streams in full Hi-Fi quality.
                AudioDeviceInfo matched = null;
                int externalCount = 0;
                for (AudioDeviceInfo d : audioManager.getDevices(AudioManager.GET_DEVICES_OUTPUTS)) {
                    String lbl = formatAndroidDeviceLabel(d);
                    if (lbl == null) continue;
                    String key = mapAndroidDeviceKey(d);
                    if (key.startsWith("dev_")) externalCount++;
                    if (key.equals(target)) matched = d;
                }
                resetAndroidAudioRouting();
                if (matched != null) {
                    activeAudioOutputId = target;
                    res.put("ok", true);
                    res.put("id", target);
                    res.put("label", formatAndroidDeviceLabel(matched));
                    res.put("suggestSystemPicker", externalCount > 1);
                } else {
                    activeAudioOutputId = "default";
                    res.put("ok", false);
                    res.put("fallback", true);
                    res.put("id", "default");
                    res.put("error", "El dispositivo seleccionado ya no está conectado");
                }
            } catch (Exception e) {
                try {
                    res.put("ok", false);
                    res.put("error", e.getMessage());
                } catch (Exception ignored) {}
            }
            return res.toString();
        }

        @JavascriptInterface
        public boolean openSystemAudioOutputPicker() {
            new Handler(Looper.getMainLooper()).post(() -> {
                // 1. Android 11+ SystemUI Media Output Switcher dialog
                if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.R) {
                    try {
                        Intent mediaOut = new Intent("com.android.systemui.action.LAUNCH_MEDIA_OUTPUT_DIALOG");
                        mediaOut.setPackage("com.android.systemui");
                        mediaOut.putExtra("package_name", getPackageName());
                        mediaOut.addFlags(Intent.FLAG_ACTIVITY_NEW_TASK);
                        startActivity(mediaOut);
                        return;
                    } catch (Exception ignored) {}
                }
                // 2. Android 10+ Volume & Output floating panel
                if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.Q) {
                    try {
                        Intent volPanel = new Intent(Settings.Panel.ACTION_VOLUME);
                        startActivity(volPanel);
                        return;
                    } catch (Exception ignored) {}
                }
                // 3. Fallback: Sound / Audio settings
                try {
                    startActivity(new Intent(Settings.ACTION_SOUND_SETTINGS));
                } catch (Exception ignored) {}
            });
            return true;
        }
    }

    @Override
    protected void onDestroy() {
        resetAndroidAudioRouting();
        try {
            if (audioManager != null && audioDeviceCallback != null) {
                audioManager.unregisterAudioDeviceCallback(audioDeviceCallback);
            }
        } catch (Exception ignored) {}
        AudioKeepAliveService.setActionListener(null);
        if (webView != null) {
            try {
                webView.removeJavascriptInterface("DSoundAndroid");
                webView.stopLoading();
                if (webView.getParent() instanceof ViewGroup) {
                    ((ViewGroup) webView.getParent()).removeView(webView);
                }
                webView.destroy();
            } catch (Exception ignored) {}
            webView = null;
        }
        if (isFinishing()) {
            try {
                stopService(new Intent(this, AudioKeepAliveService.class));
            } catch (Exception ignored) {}
        }
        super.onDestroy();
    }
}
