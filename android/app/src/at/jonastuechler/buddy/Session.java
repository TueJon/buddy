package at.jonastuechler.buddy;

import android.app.*;
import android.content.Intent;
import android.content.pm.ServiceInfo;
import android.media.*;
import android.os.IBinder;
import android.speech.tts.TextToSpeech;
import java.io.ByteArrayOutputStream;
import java.nio.ByteBuffer;
import java.nio.ByteOrder;
import java.util.Locale;
import org.json.JSONObject;

/** Records one request, hands it to the server and shows its progress until it is done. */
public final class Session extends Service {
    static final String LISTEN = "listen", DONE = "done", TEXT = "text", YES = "yes", NO = "no", STOP = "stop";
    private static final int RATE = 16000;
    static volatile String phase = "idle", heard = "", note = "", asked = "", say = "";
    static volatile boolean recording, stepAside;
    static volatile Runnable watcher;
    private volatile boolean finish, stopped, alive = true;
    private volatile int id, number;
    private Thread work;
    private TextToSpeech voice;
    private boolean speaks;
    private String shown = "";

    static String title() {
        if (recording) return "Ich höre zu";
        switch (phase) {
            case "hearing": return "Ich verstehe gerade";
            case "working": return "Ich bin dran";
            case "asking": return "Darf ich?";
            case "done": return say.isEmpty() ? "Fertig" : say;
            default: return "Was soll ich tun?";
        }
    }

    static String detail() {
        if (phase.equals("asking")) return asked;
        if (phase.equals("working") && !note.isEmpty()) return "„" + heard + "“\n\n" + note;
        return heard.isEmpty() ? "" : "„" + heard + "“";
    }

    @Override public void onCreate() {
        super.onCreate();
        NotificationManager all = getSystemService(NotificationManager.class);
        all.createNotificationChannel(new NotificationChannel("work", "Fortschritt", NotificationManager.IMPORTANCE_LOW));
        all.createNotificationChannel(new NotificationChannel("ask", "Rückfragen und Antworten", NotificationManager.IMPORTANCE_HIGH));
        voice = new TextToSpeech(this, status -> { speaks = status == TextToSpeech.SUCCESS; if (speaks) voice.setLanguage(Locale.getDefault().getLanguage().equals("de") ? Locale.GERMAN : Locale.GERMANY); });
    }

    @Override public int onStartCommand(Intent intent, int flags, int start) {
        String action = intent == null ? "" : String.valueOf(intent.getAction());
        switch (action) {
            case LISTEN: case TEXT:
                front();
                if (work != null && work.isAlive()) break;
                finish = stopped = false;
                String text = intent.getStringExtra("text");
                work = new Thread(() -> session(text));
                work.start();
                break;
            case DONE: finish = true; break;
            case YES: case NO: answer(intent.getIntExtra("number", number), action.equals(YES)); break;
            case STOP:
                stopped = finish = true;
                post("/stop", new JSONObject());
                break;
            default:
        }
        if (work == null || !work.isAlive()) { stopSelf(); }
        return START_NOT_STICKY;
    }

    private void session(String text) {
        try {
            heard = text == null ? "" : text; note = asked = say = ""; phase = "hearing";
            String path = "/say?device=" + android.net.Uri.encode(Net.settings(this).getString("device", ""));
            String reply;
            if (text == null) {
                byte[] sound = record();
                if (stopped || sound == null) { phase = "idle"; return; }
                changed();
                reply = Net.call(this, path, sound, "audio/wav");
            } else {
                changed();
                reply = Net.json(this, path, new JSONObject().put("text", text));
            }
            id = new JSONObject(reply).getInt("id");
            stepAside = true;
            int lost = 0;
            while (alive) {
                try {
                    JSONObject s = new JSONObject(Net.call(this, "/state", null, null));
                    lost = 0;
                    if (s.getInt("id") != id) throw new IllegalStateException("Ein anderer Auftrag läuft");
                    heard = s.getString("heard"); note = s.getString("note"); asked = s.getString("question"); number = s.getInt("number"); say = s.getString("say");
                    phase = s.getString("phase");
                    changed();
                    if (phase.equals("done")) break;
                } catch (java.io.IOException e) { if (++lost > 20) throw e; }
                Thread.sleep(500);
            }
            if (!say.isEmpty()) { result(say); if (speaks) { voice.speak(say, TextToSpeech.QUEUE_FLUSH, null, "say"); while (alive && voice.isSpeaking()) Thread.sleep(200); } }
        } catch (Exception e) {
            say = String.valueOf(e.getMessage()); phase = "done";
            result(say);
        } finally {
            recording = false;
            changed();
            stopForeground(STOP_FOREGROUND_REMOVE);
            stopSelf();
        }
    }

    /** 16 kHz mono until "Fertig", a pause after speech, or 60 seconds. */
    private byte[] record() throws Exception {
        int size = Math.max(AudioRecord.getMinBufferSize(RATE, AudioFormat.CHANNEL_IN_MONO, AudioFormat.ENCODING_PCM_16BIT), RATE);
        AudioRecord mic = new AudioRecord(MediaRecorder.AudioSource.VOICE_RECOGNITION, RATE, AudioFormat.CHANNEL_IN_MONO, AudioFormat.ENCODING_PCM_16BIT, size);
        ByteArrayOutputStream all = new ByteArrayOutputStream();
        Pause pause = new Pause();
        try {
            mic.startRecording();
            recording = true;
            changed();
            short[] part = new short[RATE / 10];
            for (int n = 0; n < 600 && !finish; n++) {
                int got = mic.read(part, 0, part.length);
                if (got <= 0) throw new IllegalStateException("Mikrofon liefert nichts");
                ByteBuffer bytes = ByteBuffer.allocate(got * 2).order(ByteOrder.LITTLE_ENDIAN);
                double sum = 0;
                for (int i = 0; i < got; i++) { bytes.putShort(part[i]); sum += (double) part[i] * part[i]; }
                all.write(bytes.array());
                if (pause.over(Math.sqrt(sum / got))) break;
            }
        } finally { recording = false; mic.release(); }
        return pause.spoken || finish ? wav(all.toByteArray()) : null;
    }

    static byte[] wav(byte[] pcm) {
        ByteBuffer b = ByteBuffer.allocate(44 + pcm.length).order(ByteOrder.LITTLE_ENDIAN);
        b.put("RIFF".getBytes()).putInt(36 + pcm.length).put("WAVEfmt ".getBytes()).putInt(16).putShort((short) 1).putShort((short) 1)
            .putInt(RATE).putInt(RATE * 2).putShort((short) 2).putShort((short) 16).put("data".getBytes()).putInt(pcm.length).put(pcm);
        return b.array();
    }

    private void answer(int which, boolean good) {
        try { post("/answer?id=" + id + "&number=" + which, new JSONObject().put("yes", good)); } catch (org.json.JSONException impossible) { }
    }

    private void post(String path, JSONObject body) {
        new Thread(() -> { try { Net.json(this, path, body); } catch (Exception e) { note = "Keine Verbindung"; changed(); } }).start();
    }

    private void changed() {
        Runnable w = watcher;
        if (w != null) w.run();
        String now = title() + detail();
        if (!alive || now.equals(shown)) return;
        shown = now;
        NotificationManager all = getSystemService(NotificationManager.class);
        if (phase.equals("asking")) all.notify(2, ask()); else if (!phase.equals("done")) all.cancel(2);
        if (!phase.equals("done") && !phase.equals("idle")) all.notify(1, progress());
    }

    private void front() { startForeground(1, progress(), ServiceInfo.FOREGROUND_SERVICE_TYPE_MICROPHONE); }

    private Notification.Builder base(String channel) {
        PendingIntent open = PendingIntent.getActivity(this, 0, new Intent(this, Main.class), PendingIntent.FLAG_IMMUTABLE);
        return new Notification.Builder(this, channel).setSmallIcon(R.drawable.mic).setContentTitle(title()).setContentText(detail())
            .setStyle(new Notification.BigTextStyle().bigText(detail())).setContentIntent(open).setVisibility(Notification.VISIBILITY_PRIVATE);
    }

    private Notification progress() {
        return base("work").setOngoing(true).setForegroundServiceBehavior(Notification.FOREGROUND_SERVICE_IMMEDIATE).addAction(action("Stopp", STOP, false)).build();
    }

    private Notification ask() { return base("ask").setOngoing(true).addAction(action("Nein", NO, false)).addAction(action("Ja", YES, true)).build(); }

    private void result(String text) {
        getSystemService(NotificationManager.class).notify(2, base("ask").setContentTitle("Buddy").setContentText(text).setStyle(new Notification.BigTextStyle().bigText(text)).setAutoCancel(true).build());
    }

    /** A yes from the lock screen needs the phone unlocked first. */
    private Notification.Action action(String name, String what, boolean unlocked) {
        PendingIntent to = PendingIntent.getService(this, what.hashCode(), new Intent(this, Session.class).setAction(what).putExtra("number", number), PendingIntent.FLAG_IMMUTABLE | PendingIntent.FLAG_UPDATE_CURRENT);
        return new Notification.Action.Builder(null, name, to).setAuthenticationRequired(unlocked).build();
    }

    @Override public void onDestroy() { alive = false; finish = true; if (voice != null) voice.shutdown(); super.onDestroy(); }
    @Override public IBinder onBind(Intent intent) { return null; }
}
