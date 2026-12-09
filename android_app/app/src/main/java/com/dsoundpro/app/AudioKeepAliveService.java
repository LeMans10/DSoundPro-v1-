package com.dsoundpro.app;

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
import android.graphics.drawable.Icon;
import android.media.AudioAttributes;
import android.media.AudioFocusRequest;
import android.media.AudioManager;
import android.media.MediaMetadata;
import android.media.session.MediaSession;
import android.media.session.PlaybackState;
import android.os.Build;
import android.os.IBinder;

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

    public static final String EXTRA_TITLE = "title";
    public static final String EXTRA_ARTIST = "artist";
    public static final String EXTRA_ALBUM = "album";
    public static final String EXTRA_COVER_URL = "cover_url";
    public static final String EXTRA_IS_PLAYING = "is_playing";
    public static final String EXTRA_POSITION_MS = "position_ms";
    public static final String EXTRA_DURATION_MS = "duration_ms";
    public static final String EXTRA_PLAYBACK_RATE = "playback_rate";

    public interface MediaActionListener {
        void onMediaAction(String action, long value);
    }

    private static volatile MediaActionListener actionListener;

    public static void setActionListener(MediaActionListener listener) {
        actionListener = listener;
    }

    private MediaSession mediaSession;
    private AudioManager audioManager;
    private AudioFocusRequest focusRequest;
    private boolean hasAudioFocus = false;
    private boolean resumeOnFocusGain = false;
    private boolean noisyRegistered = false;
    private ExecutorService artExecutor;
    private boolean isForeground = false;

    private final BroadcastReceiver noisyReceiver = new BroadcastReceiver() {
        @Override
        public void onReceive(Context context, Intent intent) {
            if (AudioManager.ACTION_AUDIO_BECOMING_NOISY.equals(intent.getAction())) {
                resumeOnFocusGain = false;
                if (AudioKeepAliveService.this.currentIsPlaying) {
                    dispatchAction("pause", 0L);
                }
            }
        }
    };

    private final AudioManager.OnAudioFocusChangeListener focusChangeListener = focusChange -> {
        switch (focusChange) {
            case AudioManager.AUDIOFOCUS_LOSS:
                hasAudioFocus = false;
                resumeOnFocusGain = false;
                if (this.currentIsPlaying) {
                    dispatchAction("pause", 0L);
                }
                break;
            case AudioManager.AUDIOFOCUS_LOSS_TRANSIENT:
                resumeOnFocusGain = this.currentIsPlaying;
                if (this.currentIsPlaying) {
                    dispatchAction("pause", 0L);
                }
                break;
            case AudioManager.AUDIOFOCUS_LOSS_TRANSIENT_CAN_DUCK:
                dispatchAction("duck", 25L);
                break;
            case AudioManager.AUDIOFOCUS_GAIN:
                hasAudioFocus = true;
                dispatchAction("unduck", 100L);
                if (resumeOnFocusGain) {
                    resumeOnFocusGain = false;
                    dispatchAction("play", 0L);
                }
                break;
            default:
                break;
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

    private volatile String cachedCoverUrl = "";
    private volatile Bitmap cachedCoverBitmap = null;

    @Override
    public void onCreate() {
        super.onCreate();
        createChannel();
        audioManager = (AudioManager) getSystemService(Context.AUDIO_SERVICE);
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

    private void requestAudioFocus() {
        if (audioManager == null || hasAudioFocus) return;
        try {
            int res;
            if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.O) {
                if (focusRequest == null) {
                    AudioAttributes attrs = new AudioAttributes.Builder()
                            .setUsage(AudioAttributes.USAGE_MEDIA)
                            .setContentType(AudioAttributes.CONTENT_TYPE_MUSIC)
                            .build();
                    focusRequest = new AudioFocusRequest.Builder(AudioManager.AUDIOFOCUS_GAIN)
                            .setAudioAttributes(attrs)
                            .setAcceptsDelayedFocusGain(true)
                            .setWillPauseWhenDucked(false)
                            .setOnAudioFocusChangeListener(focusChangeListener)
                            .build();
                }
                res = audioManager.requestAudioFocus(focusRequest);
            } else {
                res = audioManager.requestAudioFocus(
                        focusChangeListener,
                        AudioManager.STREAM_MUSIC,
                        AudioManager.AUDIOFOCUS_GAIN
                );
            }
            hasAudioFocus = (res == AudioManager.AUDIOFOCUS_REQUEST_GRANTED);
        } catch (Exception ignored) {}
    }

    private void abandonAudioFocus() {
        if (audioManager == null) return;
        try {
            if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.O && focusRequest != null) {
                audioManager.abandonAudioFocusRequest(focusRequest);
            } else {
                audioManager.abandonAudioFocus(focusChangeListener);
            }
        } catch (Exception ignored) {}
        hasAudioFocus = false;
        resumeOnFocusGain = false;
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
        });
        mediaSession.setActive(true);
    }

    private void dispatchAction(String action, long value) {
        MediaActionListener listener = actionListener;
        if (listener != null) {
            listener.onMediaAction(action, value);
        }
    }

    @Override
    public int onStartCommand(Intent intent, int flags, int startId) {
        String action = intent != null ? intent.getAction() : null;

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

        if (ACTION_UPDATE_MEDIA.equals(action) && intent != null) {
            String title = intent.getStringExtra(EXTRA_TITLE);
            String artist = intent.getStringExtra(EXTRA_ARTIST);
            String album = intent.getStringExtra(EXTRA_ALBUM);
            String coverUrl = intent.getStringExtra(EXTRA_COVER_URL);

            if (title != null && !title.isEmpty()) currentTitle = title;
            if (artist != null && !artist.isEmpty()) currentArtist = artist;
            if (album != null) currentAlbum = album;
            boolean wasPlaying = currentIsPlaying;
            currentIsPlaying = intent.getBooleanExtra(EXTRA_IS_PLAYING, false);
            if (currentIsPlaying && !wasPlaying) {
                requestAudioFocus();
            }
            currentPositionMs = Math.max(0L, intent.getLongExtra(EXTRA_POSITION_MS, 0L));
            currentDurationMs = Math.max(0L, intent.getLongExtra(EXTRA_DURATION_MS, 0L));
            currentPlaybackRate = intent.getFloatExtra(EXTRA_PLAYBACK_RATE, 1.0f);

            String nextCover = coverUrl != null ? coverUrl.trim() : "";
            boolean coverChanged = !nextCover.equals(currentCoverUrl);
            currentCoverUrl = nextCover;

            if (coverChanged) {
                if (nextCover.isEmpty()) {
                    cachedCoverUrl = "";
                    cachedCoverBitmap = null;
                } else if (!nextCover.equals(cachedCoverUrl)) {
                    fetchCoverArtAsync(nextCover);
                }
            }
        }

        updateSessionMetadata();
        updateSessionState();
        publishNotification();
        return START_STICKY;
    }

    private void fetchCoverArtAsync(final String urlStr) {
        if (artExecutor == null || artExecutor.isShutdown()) return;
        artExecutor.execute(() -> {
            Bitmap bmp = downloadBitmap(urlStr);
            if (bmp != null && urlStr.equals(currentCoverUrl)) {
                cachedCoverUrl = urlStr;
                cachedCoverBitmap = bmp;
                updateSessionMetadata();
                publishNotification();
            }
        });
    }

    private Bitmap downloadBitmap(String rawUrl) {
        HttpURLConnection conn = null;
        try {
            String target;
            if (rawUrl.startsWith("/api/covers/")) {
                target = LOCAL_BASE + rawUrl;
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
            conn.setConnectTimeout(6000);
            conn.setReadTimeout(8000);
            conn.setDoInput(true);
            conn.connect();
            if (conn.getResponseCode() != 200) return null;
            try (InputStream in = conn.getInputStream()) {
                return BitmapFactory.decodeStream(in);
            }
        } catch (Exception ignored) {
            return null;
        } finally {
            if (conn != null) conn.disconnect();
        }
    }

    private Bitmap getArtworkBitmap() {
        if (cachedCoverBitmap != null && currentCoverUrl.equals(cachedCoverUrl)) {
            return cachedCoverBitmap;
        }
        return BitmapFactory.decodeResource(getResources(), R.mipmap.ic_launcher);
    }

    private void updateSessionMetadata() {
        if (mediaSession == null) return;
        MediaMetadata.Builder mb = new MediaMetadata.Builder()
                .putString(MediaMetadata.METADATA_KEY_TITLE, currentTitle)
                .putString(MediaMetadata.METADATA_KEY_ARTIST, currentArtist)
                .putString(MediaMetadata.METADATA_KEY_ALBUM, currentAlbum)
                .putBitmap(MediaMetadata.METADATA_KEY_ALBUM_ART, getArtworkBitmap());
        if (currentDurationMs > 0L) {
            mb.putLong(MediaMetadata.METADATA_KEY_DURATION, currentDurationMs);
        }
        mediaSession.setMetadata(mb.build());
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
        PlaybackState ps = new PlaybackState.Builder()
                .setActions(actions)
                .setState(state, currentPositionMs, speed)
                .build();
        mediaSession.setPlaybackState(ps);
    }

    private PendingIntent serviceActionIntent(String action, int reqCode) {
        Intent i = new Intent(this, AudioKeepAliveService.class);
        i.setAction(action);
        return PendingIntent.getService(
                this,
                reqCode,
                i,
                PendingIntent.FLAG_UPDATE_CURRENT | PendingIntent.FLAG_IMMUTABLE
        );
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

        Notification.MediaStyle style = new Notification.MediaStyle()
                .setShowActionsInCompactView(0, 1, 2);
        if (mediaSession != null) {
            style.setMediaSession(mediaSession.getSessionToken());
        }

        Notification.Builder builder = (Build.VERSION.SDK_INT >= Build.VERSION_CODES.O)
                ? new Notification.Builder(this, CHANNEL_ID)
                : new Notification.Builder(this);

        builder.setContentTitle(currentTitle)
                .setContentText(currentArtist)
                .setSubText(currentAlbum)
                .setSmallIcon(R.drawable.ic_notif_music)
                .setLargeIcon(getArtworkBitmap())
                .setContentIntent(contentPi)
                .setVisibility(Notification.VISIBILITY_PUBLIC)
                .setOnlyAlertOnce(true)
                .setOngoing(currentIsPlaying)
                .setShowWhen(false)
                .addAction(prevAction)
                .addAction(playPauseAction)
                .addAction(nextAction)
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
        super.onDestroy();
        if (noisyRegistered) {
            try {
                unregisterReceiver(noisyReceiver);
            } catch (Exception ignored) {}
            noisyRegistered = false;
        }
        abandonAudioFocus();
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
