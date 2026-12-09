package com.dsoundpro.app;

import android.app.PendingIntent;
import android.appwidget.AppWidgetManager;
import android.appwidget.AppWidgetProvider;
import android.content.ComponentName;
import android.content.Context;
import android.content.Intent;
import android.graphics.Bitmap;
import android.widget.RemoteViews;

/**
 * Home-screen playback widget for DSoundPro (4x1 compact player).
 */
public class DSoundWidgetProvider extends AppWidgetProvider {

    private static volatile String lastTitle = "DSoundPro";
    private static volatile String lastArtist = "Toca para escuchar música";
    private static volatile boolean lastPlaying = false;
    private static volatile Bitmap lastArtwork = null;

    @Override
    public void onUpdate(Context context, AppWidgetManager appWidgetManager, int[] appWidgetIds) {
        for (int widgetId : appWidgetIds) {
            RemoteViews views = buildViews(context, lastTitle, lastArtist, lastPlaying, lastArtwork);
            appWidgetManager.updateAppWidget(widgetId, views);
        }
    }

    public static void updateAllWidgets(
            Context context,
            String title,
            String artist,
            boolean isPlaying,
            Bitmap artwork
    ) {
        if (title != null && !title.isEmpty()) lastTitle = title;
        if (artist != null && !artist.isEmpty()) lastArtist = artist;
        lastPlaying = isPlaying;
        lastArtwork = artwork;

        try {
            AppWidgetManager mgr = AppWidgetManager.getInstance(context);
            ComponentName cn = new ComponentName(context, DSoundWidgetProvider.class);
            int[] ids = mgr.getAppWidgetIds(cn);
            if (ids == null || ids.length == 0) return;
            RemoteViews views = buildViews(context, lastTitle, lastArtist, lastPlaying, lastArtwork);
            mgr.updateAppWidget(ids, views);
        } catch (Exception ignored) {}
    }

    private static RemoteViews buildViews(
            Context context,
            String title,
            String artist,
            boolean isPlaying,
            Bitmap artwork
    ) {
        RemoteViews views = new RemoteViews(context.getPackageName(), R.layout.widget_dsoundpro);
        views.setTextViewText(R.id.widget_title, title != null ? title : "DSoundPro");
        views.setTextViewText(R.id.widget_artist, artist != null ? artist : "DSoundPro Hi-Fi");
        views.setImageViewResource(
                R.id.widget_play_pause,
                isPlaying ? R.drawable.ic_notif_pause : R.drawable.ic_notif_play
        );
        if (artwork != null && !artwork.isRecycled()) {
            views.setImageViewBitmap(R.id.widget_art, artwork);
        } else {
            views.setImageViewResource(R.id.widget_art, R.mipmap.ic_launcher);
        }

        int piFlags = PendingIntent.FLAG_UPDATE_CURRENT | PendingIntent.FLAG_IMMUTABLE;

        Intent openIntent = new Intent(context, MainActivity.class);
        openIntent.setFlags(Intent.FLAG_ACTIVITY_SINGLE_TOP | Intent.FLAG_ACTIVITY_CLEAR_TOP);
        PendingIntent openPi = PendingIntent.getActivity(context, 400, openIntent, piFlags);
        views.setOnClickPendingIntent(R.id.widget_art, openPi);
        views.setOnClickPendingIntent(R.id.widget_meta, openPi);

        views.setOnClickPendingIntent(
                R.id.widget_prev,
                servicePi(context, AudioKeepAliveService.ACTION_PREV, 401, piFlags)
        );
        views.setOnClickPendingIntent(
                R.id.widget_play_pause,
                servicePi(context, AudioKeepAliveService.ACTION_PLAY_PAUSE, 402, piFlags)
        );
        views.setOnClickPendingIntent(
                R.id.widget_next,
                servicePi(context, AudioKeepAliveService.ACTION_NEXT, 403, piFlags)
        );

        return views;
    }

    private static PendingIntent servicePi(Context context, String action, int reqCode, int flags) {
        Intent i = new Intent(context, AudioKeepAliveService.class);
        i.setAction(action);
        return PendingIntent.getService(context, reqCode, i, flags);
    }
}
