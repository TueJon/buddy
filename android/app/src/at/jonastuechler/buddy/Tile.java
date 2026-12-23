package at.jonastuechler.buddy;

import android.app.PendingIntent;
import android.content.Intent;
import android.os.Build;
import android.service.quicksettings.TileService;

/** Quick settings: pull down, tap, speak. */
public final class Tile extends TileService {
    @Override public void onClick() {
        Intent open = new Intent(this, Main.class).setAction(Main.LISTEN).addFlags(Intent.FLAG_ACTIVITY_NEW_TASK);
        Runnable go = () -> {
            if (Build.VERSION.SDK_INT >= 34) startActivityAndCollapse(PendingIntent.getActivity(this, 9, open, PendingIntent.FLAG_IMMUTABLE | PendingIntent.FLAG_UPDATE_CURRENT));
            else startActivityAndCollapse(open);
        };
        if (isLocked()) unlockAndRun(go); else go.run();
    }
}
