package com.dsoundpro.app;

import android.app.AlarmManager;
import android.app.Notification;
import android.app.NotificationChannel;
import android.app.NotificationManager;
import android.app.PendingIntent;
import android.app.Service;
import android.content.BroadcastReceiver;
import android.content.Context;
import android.content.Intent;
import android.content.IntentFilter;
import android.content.pm.ServiceInfo;
import android.graphics.Bitmap;
import android.graphics.BitmapFactory;
import android.graphics.Canvas;
import android.graphics.drawable.Drawable;
import android.graphics.drawable.Icon;
import android.media.AudioManager;
import android.media.MediaMetadata;
import android.media.session.MediaSession;
import android.media.session.PlaybackState;
import android.os.Build;
import android.os.Bundle;
import android.os.Handler;
import android.os.IBinder;
import android.os.Looper;
import android.os.SystemClock;

import java.io.ByteArrayOutputStream;
import java.io.InputStream;
import java.net.HttpURLConnection;
import java.net.URL;
import java.util.concurrent.ExecutorService;
import java.util.concurrent.Executors;

/**
 * Foreground Media Playback Service for DSoundPro.
 * Keeps audio alive in the background and exposes native Android MediaSession + MediaStyle
 * notification controls (Previous, Play/Pause, Next, Seek Bar, Lock Screen & Bluetooth controls).
 */
public class AudioKeepAliveService extends Service {
    private static final String CHANNEL_ID = "dsoundpro_playback_channel";
    private static final int NOTIF_ID = 8765;
    private static final String LOCAL_BASE = "http://127.0.0.1:8765";

    public static final String ACTION_UPDATE_MEDIA = "com.dsoundpro.app.ACTION_UPDATE_MEDIA";
    public static final String ACTION_PREV = "com.dsoundpro.app.ACTION_PREV";
    public static final String ACTION_PLAY_PAUSE = "com.dsoundpro.app.ACTION_PLAY_PAUSE";
    public static final String ACTION_NEXT = "com.dsoundpro.app.ACTION_NEXT";
    public static final String ACTION_TOGGLE_LIKE = "com.dsoundpro.app.ACTION_TOGGLE_LIKE";
    public static final String ACTION_CYCLE_TIMER = "com.dsoundpro.app.ACTION_CYCLE_TIMER";
    public static final String ACTION_SET_SLEEP_TIMER = "com.dsoundpro.app.ACTION_SET_SLEEP_TIMER";
    public static final String ACTION_SLEEP_TIMER_FIRED = "com.dsoundpro.app.ACTION_SLEEP_TIMER_FIRED";

    public static final String EXTRA_TITLE = "title";
    public static final String EXTRA_ARTIST = "artist";
    public static final String EXTRA_ALBUM = "album";
    public static final String EXTRA_COVER_URL = "cover_url";
    public static final String EXTRA_IS_PLAYING = "is_playing";
    public static final String EXTRA_POSITION_MS = "position_ms";
    public static final String EXTRA_DURATION_MS = "duration_ms";
    public static final String EXTRA_PLAYBACK_RATE = "playback_rate";
    public static final String EXTRA_IS_LIKED = "is_liked";
    public static final String EXTRA_SLEEP_LABEL = "sleep_label";
    public static final String EXTRA_SLEEP_DURATION_MS = "sleep_duration_ms";

    public interface MediaActionListener {
        void onMediaAction(String action, long value);
    }

    private static volatile MediaActionListener actionListener;

    public static void setActionListener(MediaActionListener listener) {
        actionListener = listener;
    }

    private MediaSession mediaSession;
    private boolean noisyRegistered = false;
    private ExecutorService artExecutor;
    private final Handler mainHandler = new Handler(Looper.getMainLooper());
    private boolean isForeground = false;
    private volatile boolean isDestroyed = false;

    // NOTE: Do NOT call AudioManager.requestAudioFocus() here.
    // Chromium WebView already acquires/releases Android AudioFocus natively via
    // AudioFocusDelegateAndroid for <audio> playback. Requesting a second AudioFocus
    // token from this service steals focus away from WebView and causes Chromium to
    // immediately pause playback (~200-300ms after pressing Play).
    // We still listen for ACTION_AUDIO_BECOMING_NOISY so unplugging headphones or
    // disconnecting Bluetooth pauses playback reliably.
    private final BroadcastReceiver noisyReceiver = new BroadcastReceiver() {
        @Override
        public void onReceive(Context context, Intent intent) {
            if (AudioManager.ACTION_AUDIO_BECOMING_NOISY.equals(intent.getAction())) {
                if (AudioKeepAliveService.this.currentIsPlaying) {
                    dispatchAction("pause", 0L);
                }
            }
        }
    };

    private String currentTitle = "DSoundPro";
    private String currentArtist = "Tu música activa en segundo plano";
    private String currentAlbum = "DSoundPro Hi-Fi";
    private String currentCoverUrl = "";
    private boolean currentIsPlaying = false;
    private long currentPositionMs = 0L;
    private long currentDurationMs = 0L;
    private float currentPlaybackRate = 1.0f;
    private boolean currentIsLiked = false;
    private String currentSleepLabel = "Apagado";

    private volatile String cachedCoverUrl = "";
    private volatile String inFlightCoverUrl = "";
    private volatile Bitmap cachedCoverBitmap = null;
    private Bitmap defaultArtBitmap = null;

    @Override
    public void onCreate() {
        super.onCreate();
        createChannel();
        artExecutor = Executors.newSingleThreadExecutor();
        initMediaSession();
        try {
            IntentFilter noisyFilter = new IntentFilter(AudioManager.ACTION_AUDIO_BECOMING_NOISY);
            if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.TIRAMISU) {
                registerReceiver(noisyReceiver, noisyFilter, Context.RECEIVER_NOT_EXPORTED);
            } else {
                registerReceiver(noisyReceiver, noisyFilter);
            }
            noisyRegistered = true;
        } catch (Exception ignored) {}
    }

    private void initMediaSession() {
        mediaSession = new MediaSession(this, "DSoundProMediaSession");
        mediaSession.setCallback(new MediaSession.Callback() {
            @Override
            public void onPlay() {
                dispatchAction("play", 0L);
            }

            @Override
            public void onPause() {
                dispatchAction("pause", 0L);
            }

            @Override
            public void onSkipToNext() {
                dispatchAction("next", 0L);
            }

            @Override
            public void onSkipToPrevious() {
                dispatchAction("prev", 0L);
            }

            @Override
            public void onSeekTo(long pos) {
                currentPositionMs = Math.max(0L, pos);
                updateSessionState();
                dispatchAction("seek", currentPositionMs);
            }

            @Override
            public void onCustomAction(String action, Bundle extras) {
                if (ACTION_TOGGLE_LIKE.equals(action)) {
                    dispatchAction("toggle_like", 0L);
                } else if (ACTION_CYCLE_TIMER.equals(action)) {
                    dispatchAction("cycle_sleep_timer", 0L);
                }
            }
        });
        mediaSession.setActive(true);
    }

    private void dispatchAction(String action, long value) {
        MediaActionListener listener = actionListener;
        if (listener != null) {
            listener.onMediaAction(action, value);
        } else {
            try {
                Intent launch = new Intent(this, MainActivity.class);
                launch.setFlags(Intent.FLAG_ACTIVITY_NEW_TASK | Intent.FLAG_ACTIVITY_SINGLE_TOP | Intent.FLAG_ACTIVITY_CLEAR_TOP);
                startActivity(launch);
            } catch (Exception ignored) {}
        }
    }

    private PendingIntent sleepTimerAlarmIntent() {
        Intent i = new Intent(this, AudioKeepAliveService.class);
        i.setAction(ACTION_SLEEP_TIMER_FIRED);
        int flags = PendingIntent.FLAG_UPDATE_CURRENT | PendingIntent.FLAG_IMMUTABLE;
        if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.O) {
            return PendingIntent.getForegroundService(this, 8799, i, flags);
        }
        return PendingIntent.getService(this, 8799, i, flags);
    }

    private void scheduleNativeSleepTimer(long durationMs) {
        AlarmManager am = (AlarmManager) getSystemService(Context.ALARM_SERVICE);
        if (am == null) return;
        PendingIntent pi = sleepTimerAlarmIntent();
        try {
            am.cancel(pi);
            if (durationMs > 0L) {
                long triggerAt = SystemClock.elapsedRealtime() + durationMs;
                if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.M) {
                    am.setAndAllowWhileIdle(AlarmManager.ELAPSED_REALTIME_WAKEUP, triggerAt, pi);
                } else {
                    am.set(AlarmManager.ELAPSED_REALTIME_WAKEUP, triggerAt, pi);
                }
            }
        } catch (Exception ignored) {}
    }

    @Override
    public int onStartCommand(Intent intent, int flags, int startId) {
        String action = intent != null ? intent.getAction() : null;
        if (!isForeground && !ACTION_UPDATE_MEDIA.equals(action)) {
            publishNotification();
        }

        if (ACTION_PREV.equals(action)) {
            dispatchAction("prev", 0L);
            return START_STICKY;
        }
        if (ACTION_PLAY_PAUSE.equals(action)) {
            dispatchAction("toggle", 0L);
            return START_STICKY;
        }
        if (ACTION_NEXT.equals(action)) {
            dispatchAction("next", 0L);
            return START_STICKY;
        }
        if (ACTION_TOGGLE_LIKE.equals(action)) {
            dispatchAction("toggle_like", 0L);
            return START_STICKY;
        }
        if (ACTION_CYCLE_TIMER.equals(action)) {
            dispatchAction("cycle_sleep_timer", 0L);
            return START_STICKY;
        }
        if (ACTION_SET_SLEEP_TIMER.equals(action) && intent != null) {
            long durMs = intent.getLongExtra(EXTRA_SLEEP_DURATION_MS, 0L);
            scheduleNativeSleepTimer(durMs);
            return START_STICKY;
        }
        if (ACTION_SLEEP_TIMER_FIRED.equals(action)) {
            currentSleepLabel = "Apagado";
            currentIsPlaying = false;
            dispatchAction("sleep_timer_expired", 0L);
            updateSessionState();
            publishNotification();
            return START_STICKY;
        }

        if (ACTION_UPDATE_MEDIA.equals(action) && intent != null) {
            String title = intent.getStringExtra(EXTRA_TITLE);
            String artist = intent.getStringExtra(EXTRA_ARTIST);
            String album = intent.getStringExtra(EXTRA_ALBUM);
            String coverUrl = intent.getStringExtra(EXTRA_COVER_URL);
            String sleepLabel = intent.getStringExtra(EXTRA_SLEEP_LABEL);

            if (title != null && !title.isEmpty()) currentTitle = title;
            if (artist != null && !artist.isEmpty()) currentArtist = artist;
            if (album != null) currentAlbum = album;
            currentIsPlaying = intent.getBooleanExtra(EXTRA_IS_PLAYING, false);
            currentPositionMs = Math.max(0L, intent.getLongExtra(EXTRA_POSITION_MS, 0L));
            currentDurationMs = Math.max(0L, intent.getLongExtra(EXTRA_DURATION_MS, 0L));
            currentPlaybackRate = intent.getFloatExtra(EXTRA_PLAYBACK_RATE, 1.0f);
            if (intent.hasExtra(EXTRA_IS_LIKED)) {
                currentIsLiked = intent.getBooleanExtra(EXTRA_IS_LIKED, false);
            }
            if (sleepLabel != null && !sleepLabel.isEmpty()) {
                currentSleepLabel = sleepLabel;
            }

            String nextCover = coverUrl != null ? coverUrl.trim() : "";
            currentCoverUrl = nextCover;

            if (nextCover.isEmpty()) {
                cachedCoverUrl = "";
                cachedCoverBitmap = null;
                inFlightCoverUrl = "";
            } else if (!nextCover.equals(cachedCoverUrl) && !nextCover.equals(inFlightCoverUrl)) {
                fetchCoverArtAsync(nextCover);
            }
        }

        updateSessionMetadata();
        updateSessionState();
        publishNotification();
        return START_STICKY;
    }

    private void fetchCoverArtAsync(final String urlStr) {
        if (artExecutor == null || artExecutor.isShutdown() || isDestroyed) return;
        inFlightCoverUrl = urlStr;
        artExecutor.execute(() -> {
            Bitmap downloaded = null;
            try {
                downloaded = downloadBitmap(urlStr);
            } finally {
                final Bitmap bmp = downloaded;
                mainHandler.post(() -> {
                    if (urlStr.equals(inFlightCoverUrl)) {
                        inFlightCoverUrl = "";
                    }
                    if (isDestroyed) return;
                    if (bmp != null && urlStr.equals(currentCoverUrl)) {
                        cachedCoverUrl = urlStr;
                        cachedCoverBitmap = bmp;
                        updateSessionMetadata();
                        publishNotification();
                    }
                });
            }
        });
    }

    private Bitmap downloadBitmap(String rawUrl) {
        HttpURLConnection conn = null;
        try {
            String target;
            if (rawUrl.startsWith("/api/covers/") || (rawUrl.startsWith("/api/tracks/") && rawUrl.endsWith("/cover"))) {
                target = LOCAL_BASE + rawUrl;
            } else if (rawUrl.startsWith(LOCAL_BASE + "/api/covers/")
                    || (rawUrl.startsWith(LOCAL_BASE + "/api/tracks/") && rawUrl.endsWith("/cover"))) {
                target = rawUrl;
            } else if (rawUrl.startsWith("https://")) {
                URL parsed = new URL(rawUrl);
                String host = parsed.getHost() != null ? parsed.getHost().toLowerCase() : "";
                if (host.isEmpty() || host.equals("localhost") || host.equals("127.0.0.1") || host.startsWith("192.168.") || host.startsWith("10.")) {
                    return null;
                }
                target = rawUrl;
            } else {
                return null;
            }
            conn = (HttpURLConnection) new URL(target).openConnection();
            conn.setInstanceFollowRedirects(true);
            conn.setRequestProperty("User-Agent", "Mozilla/5.0 (Linux; Android 14) AppleWebKit/537.36 Chrome/130.0.0.0 Mobile Safari/537.36");
            conn.setConnectTimeout(6000);
            conn.setReadTimeout(8000);
            conn.setDoInput(true);
            conn.connect();
            if (conn.getResponseCode() != 200) return null;
            byte[] data;
            try (InputStream in = conn.getInputStream();
                 ByteArrayOutputStream out = new ByteArrayOutputStream()) {
                byte[] buf = new byte[16384];
                int n;
                int total = 0;
                while ((n = in.read(buf)) > 0) {
                    total += n;
                    if (total > 4 * 1024 * 1024) return null;
                    out.write(buf, 0, n);
                }
                data = out.toByteArray();
            }
            BitmapFactory.Options bounds = new BitmapFactory.Options();
            bounds.inJustDecodeBounds = true;
            BitmapFactory.decodeByteArray(data, 0, data.length, bounds);
            int maxDim = Math.max(bounds.outWidth, bounds.outHeight);
            int sample = 1;
            while (maxDim / sample > 512) {
                sample *= 2;
            }
            BitmapFactory.Options opts = new BitmapFactory.Options();
            opts.inSampleSize = sample;
            opts.inPreferredConfig = Bitmap.Config.ARGB_8888;
            return BitmapFactory.decodeByteArray(data, 0, data.length, opts);
        } catch (Exception ignored) {
            return null;
        } finally {
            if (conn != null) conn.disconnect();
        }
    }

    private Bitmap getArtworkBitmap() {
        if (cachedCoverBitmap != null && !cachedCoverBitmap.isRecycled() && currentCoverUrl.equals(cachedCoverUrl)) {
            return cachedCoverBitmap;
        }
        if (defaultArtBitmap == null || defaultArtBitmap.isRecycled()) {
            Bitmap decoded = BitmapFactory.decodeResource(getResources(), R.mipmap.ic_launcher);
            if (decoded != null) {
                defaultArtBitmap = decoded;
            } else {
                try {
                    Drawable d = getDrawable(R.mipmap.ic_launcher);
                    if (d != null) {
                        Bitmap b = Bitmap.createBitmap(256, 256, Bitmap.Config.ARGB_8888);
                        Canvas c = new Canvas(b);
                        d.setBounds(0, 0, 256, 256);
                        d.draw(c);
                        defaultArtBitmap = b;
                    }
                } catch (Exception ignored) {}
            }
        }
        return defaultArtBitmap;
    }

    private void updateSessionMetadata() {
        if (mediaSession == null) return;
        Bitmap art = getArtworkBitmap();
        MediaMetadata.Builder mb = new MediaMetadata.Builder()
                .putString(MediaMetadata.METADATA_KEY_TITLE, currentTitle)
                .putString(MediaMetadata.METADATA_KEY_ARTIST, currentArtist)
                .putString(MediaMetadata.METADATA_KEY_ALBUM, currentAlbum);
        if (art != null) {
            mb.putBitmap(MediaMetadata.METADATA_KEY_ALBUM_ART, art)
              .putBitmap(MediaMetadata.METADATA_KEY_ART, art)
              .putBitmap(MediaMetadata.METADATA_KEY_DISPLAY_ICON, art);
        }
        if (currentDurationMs > 0L) {
            mb.putLong(MediaMetadata.METADATA_KEY_DURATION, currentDurationMs);
        }
        mediaSession.setMetadata(mb.build());
    }

    private boolean isSleepTimerActive() {
        return currentSleepLabel != null
                && !currentSleepLabel.isEmpty()
                && !"Apagado".equalsIgnoreCase(currentSleepLabel);
    }

    private int getSleepTimerIconRes() {
        if (!isSleepTimerActive()) return R.drawable.ic_notif_timer;
        String lbl = currentSleepLabel.trim().toLowerCase();
        if (lbl.startsWith("15")) return R.drawable.ic_notif_timer_15;
        if (lbl.startsWith("30")) return R.drawable.ic_notif_timer_30;
        if (lbl.startsWith("45")) return R.drawable.ic_notif_timer_45;
        if (lbl.startsWith("60")) return R.drawable.ic_notif_timer_60;
        if (lbl.contains("terminar") || lbl.contains("canc")) return R.drawable.ic_notif_timer_eot;
        return R.drawable.ic_notif_timer_active;
    }

    private String getSleepTimerActionTitle() {
        if (!isSleepTimerActive()) return "Temporizador";
        String lbl = currentSleepLabel.trim().toLowerCase();
        if (lbl.contains("terminar") || lbl.contains("canc")) return "Fin tema";
        return currentSleepLabel.trim();
    }

    private void updateSessionState() {
        if (mediaSession == null) return;
        long actions = PlaybackState.ACTION_PLAY
                | PlaybackState.ACTION_PAUSE
                | PlaybackState.ACTION_PLAY_PAUSE
                | PlaybackState.ACTION_SKIP_TO_PREVIOUS
                | PlaybackState.ACTION_SKIP_TO_NEXT
                | PlaybackState.ACTION_SEEK_TO;
        int state = currentIsPlaying ? PlaybackState.STATE_PLAYING : PlaybackState.STATE_PAUSED;
        float speed = currentIsPlaying ? Math.max(0.25f, currentPlaybackRate) : 0f;

        PlaybackState.CustomAction likeCustomAction = new PlaybackState.CustomAction.Builder(
                ACTION_TOGGLE_LIKE,
                currentIsLiked ? "Quitar Me Gusta" : "Me Gusta",
                currentIsLiked ? R.drawable.ic_notif_heart_filled : R.drawable.ic_notif_heart_outline
        ).build();

        PlaybackState.CustomAction timerCustomAction = new PlaybackState.CustomAction.Builder(
                ACTION_CYCLE_TIMER,
                getSleepTimerActionTitle(),
                getSleepTimerIconRes()
        ).build();

        PlaybackState ps = new PlaybackState.Builder()
                .setActions(actions)
                .setState(state, currentPositionMs, speed)
                .addCustomAction(likeCustomAction)
                .addCustomAction(timerCustomAction)
                .build();
        mediaSession.setPlaybackState(ps);
    }

    private PendingIntent serviceActionIntent(String action, int reqCode) {
        Intent i = new Intent(this, AudioKeepAliveService.class);
        i.setAction(action);
        int flags = PendingIntent.FLAG_UPDATE_CURRENT | PendingIntent.FLAG_IMMUTABLE;
        if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.O) {
            return PendingIntent.getForegroundService(this, reqCode, i, flags);
        }
        return PendingIntent.getService(this, reqCode, i, flags);
    }

    private Notification buildNotification() {
        Intent openIntent = new Intent(this, MainActivity.class);
        openIntent.setFlags(Intent.FLAG_ACTIVITY_SINGLE_TOP | Intent.FLAG_ACTIVITY_CLEAR_TOP);
        PendingIntent contentPi = PendingIntent.getActivity(
                this,
                0,
                openIntent,
                PendingIntent.FLAG_UPDATE_CURRENT | PendingIntent.FLAG_IMMUTABLE
        );

        boolean timerActive = isSleepTimerActive();

        Notification.Action likeAction = new Notification.Action.Builder(
                Icon.createWithResource(
                        this,
                        currentIsLiked ? R.drawable.ic_notif_heart_filled : R.drawable.ic_notif_heart_outline
                ),
                currentIsLiked ? "Quitar Me Gusta" : "Me Gusta",
                serviceActionIntent(ACTION_TOGGLE_LIKE, 4)
        ).build();

        Notification.Action prevAction = new Notification.Action.Builder(
                Icon.createWithResource(this, R.drawable.ic_notif_prev),
                "Anterior",
                serviceActionIntent(ACTION_PREV, 1)
        ).build();

        Notification.Action playPauseAction = new Notification.Action.Builder(
                Icon.createWithResource(
                        this,
                        currentIsPlaying ? R.drawable.ic_notif_pause : R.drawable.ic_notif_play
                ),
                currentIsPlaying ? "Pausar" : "Reproducir",
                serviceActionIntent(ACTION_PLAY_PAUSE, 2)
        ).build();

        Notification.Action nextAction = new Notification.Action.Builder(
                Icon.createWithResource(this, R.drawable.ic_notif_next),
                "Siguiente",
                serviceActionIntent(ACTION_NEXT, 3)
        ).build();

        Notification.Action timerAction = new Notification.Action.Builder(
                Icon.createWithResource(this, getSleepTimerIconRes()),
                getSleepTimerActionTitle(),
                serviceActionIntent(ACTION_CYCLE_TIMER, 5)
        ).build();

        Notification.MediaStyle style = new Notification.MediaStyle()
                .setShowActionsInCompactView(1, 2, 3);
        if (mediaSession != null) {
            style.setMediaSession(mediaSession.getSessionToken());
        }

        Notification.Builder builder = (Build.VERSION.SDK_INT >= Build.VERSION_CODES.O)
                ? new Notification.Builder(this, CHANNEL_ID)
                : new Notification.Builder(this);

        String subText = timerActive
                ? ("\u23F1 " + currentSleepLabel + " \u00B7 " + currentAlbum)
                : currentAlbum;

        builder.setContentTitle(currentTitle)
                .setContentText(currentArtist)
                .setSubText(subText)
                .setSmallIcon(R.drawable.ic_notif_music)
                .setLargeIcon(getArtworkBitmap())
                .setContentIntent(contentPi)
                .setVisibility(Notification.VISIBILITY_PUBLIC)
                .setOnlyAlertOnce(true)
                .setOngoing(currentIsPlaying)
                .setShowWhen(false)
                .addAction(likeAction)
                .addAction(prevAction)
                .addAction(playPauseAction)
                .addAction(nextAction)
                .addAction(timerAction)
                .setStyle(style);

        return builder.build();
    }

    private void publishNotification() {
        Notification notif = buildNotification();
        if (!isForeground) {
            if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.Q) {
                startForeground(NOTIF_ID, notif, ServiceInfo.FOREGROUND_SERVICE_TYPE_MEDIA_PLAYBACK);
            } else {
                startForeground(NOTIF_ID, notif);
            }
            isForeground = true;
        } else {
            NotificationManager nm = (NotificationManager) getSystemService(NOTIFICATION_SERVICE);
            if (nm != null) {
                nm.notify(NOTIF_ID, notif);
            }
        }
        DSoundWidgetProvider.updateAllWidgets(
                this,
                currentTitle,
                currentArtist,
                currentIsPlaying,
                getArtworkBitmap()
        );
    }

    @Override
    public IBinder onBind(Intent intent) {
        return null;
    }

    @Override
    public void onDestroy() {
        isDestroyed = true;
        mainHandler.removeCallbacksAndMessages(null);
        super.onDestroy();
        scheduleNativeSleepTimer(0L);
        if (noisyRegistered) {
            try {
                unregisterReceiver(noisyReceiver);
            } catch (Exception ignored) {}
            noisyRegistered = false;
        }
        if (mediaSession != null) {
            mediaSession.setActive(false);
            mediaSession.release();
            mediaSession = null;
        }
        if (artExecutor != null) {
            artExecutor.shutdownNow();
        }
    }

    private void createChannel() {
        if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.O) {
            NotificationChannel channel = new NotificationChannel(
                    CHANNEL_ID,
                    "Reproducción DSoundPro",
                    NotificationManager.IMPORTANCE_LOW
            );
            channel.setDescription("Controles de reproducción y audio en segundo plano de DSoundPro");
            channel.setShowBadge(false);
            channel.setLockscreenVisibility(Notification.VISIBILITY_PUBLIC);
            NotificationManager nm = getSystemService(NotificationManager.class);
            if (nm != null) {
                nm.createNotificationChannel(channel);
            }
        }
    }
}
