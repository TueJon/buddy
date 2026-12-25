package at.jonastuechler.buddy;

import android.Manifest;
import android.app.Activity;
import android.app.AlertDialog;
import android.content.Intent;
import android.content.SharedPreferences;
import android.content.pm.PackageManager;
import android.os.Bundle;
import android.text.InputType;
import android.view.Gravity;
import android.view.View;
import android.view.ViewGroup;
import android.view.WindowInsets;
import android.widget.*;
import java.util.ArrayList;
import java.util.List;
import org.json.JSONArray;
import org.json.JSONObject;

/** One big button to speak, a field to type, and what Buddy is doing. */
public final class Main extends Activity {
    static final String LISTEN = "at.jonastuechler.buddy.LISTEN";
    private Button talk, yes, no, stop;
    private TextView status, detail;
    private EditText typed;
    private Spinner device;
    private View question;
    private final List<String> ids = new ArrayList<>();
    private boolean front;

    @Override protected void onCreate(Bundle saved) {
        super.onCreate(saved);
        int gap = dp(16);
        LinearLayout page = new LinearLayout(this);
        page.setOrientation(LinearLayout.VERTICAL);
        page.setOnApplyWindowInsetsListener((v, insets) -> {
            android.graphics.Insets i = insets.getInsets(WindowInsets.Type.systemBars() | WindowInsets.Type.ime());
            v.setPadding(gap + i.left, gap + i.top, gap + i.right, gap + i.bottom);
            return insets;
        });
        device = new Spinner(this);
        device.setContentDescription("Gerät");
        device.setOnItemSelectedListener(new AdapterView.OnItemSelectedListener() {
            public void onItemSelected(AdapterView<?> a, View v, int at, long id) { if (at < ids.size()) settings().edit().putString("device", ids.get(at)).apply(); }
            public void onNothingSelected(AdapterView<?> a) { }
        });
        LinearLayout top = row(device, 1);
        top.addView(button("Verbindung", v -> connection()));
        page.addView(top);

        status = new TextView(this);
        status.setTextSize(24);
        status.setGravity(Gravity.CENTER);
        status.setAccessibilityLiveRegion(View.ACCESSIBILITY_LIVE_REGION_POLITE);
        detail = new TextView(this);
        detail.setTextSize(16);
        detail.setGravity(Gravity.CENTER);
        detail.setPadding(0, gap, 0, 0);
        LinearLayout middle = new LinearLayout(this);
        middle.setOrientation(LinearLayout.VERTICAL);
        middle.setGravity(Gravity.CENTER);
        middle.addView(status);
        middle.addView(detail);
        ScrollView scroll = new ScrollView(this);
        scroll.setFillViewport(true);
        scroll.addView(middle);
        page.addView(scroll, new LinearLayout.LayoutParams(-1, 0, 1));

        no = button("Nein", v -> answer(Session.NO));
        yes = button("Ja", v -> answer(Session.YES));
        LinearLayout both = row(no, 1);
        both.addView(yes, new LinearLayout.LayoutParams(0, dp(64), 1));
        question = both;
        page.addView(both);
        stop = button("Stopp", v -> send(Session.STOP));
        page.addView(stop, new LinearLayout.LayoutParams(-1, dp(56)));
        talk = button("Sprechen", v -> listen());
        talk.setTextSize(22);
        accent(talk);
        accent(yes);
        page.addView(talk, new LinearLayout.LayoutParams(-1, dp(96)));
        typed = new EditText(this);
        typed.setHint("Oder schreiben");
        typed.setSingleLine(true);
        LinearLayout bottom = row(typed, 1);
        bottom.addView(button("Los", v -> {
            String text = typed.getText().toString().trim();
            if (!text.isEmpty() && ready()) { typed.setText(""); startForegroundService(session(Session.TEXT).putExtra("text", text)); }
        }));
        page.addView(bottom);
        setContentView(page);
        boolean night = (getResources().getConfiguration().uiMode & android.content.res.Configuration.UI_MODE_NIGHT_MASK) == android.content.res.Configuration.UI_MODE_NIGHT_YES;
        int dark = android.view.WindowInsetsController.APPEARANCE_LIGHT_STATUS_BARS | android.view.WindowInsetsController.APPEARANCE_LIGHT_NAVIGATION_BARS;
        getWindow().getInsetsController().setSystemBarsAppearance(night ? 0 : dark, dark);
        List<String> ask = new ArrayList<>();
        for (String p : new String[] {Manifest.permission.RECORD_AUDIO, Manifest.permission.POST_NOTIFICATIONS})
            if (checkSelfPermission(p) != PackageManager.PERMISSION_GRANTED) ask.add(p);
        if (!ask.isEmpty()) requestPermissions(ask.toArray(new String[0]), 1);
        if (saved == null) triggered(getIntent());
    }

    @Override protected void onNewIntent(Intent intent) { super.onNewIntent(intent); triggered(intent); }

    @Override protected void onResume() {
        super.onResume();
        front = true;
        Session.watcher = () -> runOnUiThread(this::show);
        show();
        devices();
    }

    @Override protected void onPause() { front = false; Session.watcher = null; super.onPause(); }

    private void triggered(Intent intent) { if (LISTEN.equals(intent.getAction())) talk.post(this::listen); }

    private void listen() {
        if (Session.recording) { send(Session.DONE); return; }
        if (checkSelfPermission(Manifest.permission.RECORD_AUDIO) != PackageManager.PERMISSION_GRANTED) {
            requestPermissions(new String[] {Manifest.permission.RECORD_AUDIO}, 1);
            return;
        }
        if (ready()) startForegroundService(session(Session.LISTEN));
    }

    private boolean ready() {
        if (settings().getString("url", "").isEmpty()) { connection(); return false; }
        return true;
    }

    private void show() {
        String phase = Session.phase;
        boolean busy = !phase.equals("idle") && !phase.equals("done");
        status.setText(Session.title());
        detail.setText(Session.detail());
        question.setVisibility(phase.equals("asking") ? View.VISIBLE : View.GONE);
        stop.setVisibility(busy && !Session.recording ? View.VISIBLE : View.GONE);
        talk.setVisibility(!busy || Session.recording ? View.VISIBLE : View.GONE);
        talk.setText(Session.recording ? "Fertig" : "Sprechen");
        typed.setEnabled(!busy);
        // The work happens in other apps. Step aside once it was understood.
        if (front && phase.equals("working") && Session.stepAside) { Session.stepAside = false; moveTaskToBack(true); }
    }

    private void devices() {
        if (settings().getString("url", "").isEmpty()) return;
        new Thread(() -> {
            try {
                JSONArray list = new JSONArray(Net.call(this, "/devices", null, null));
                List<String> names = new ArrayList<>(), keys = new ArrayList<>();
                for (int i = 0; i < list.length(); i++) { JSONObject d = list.getJSONObject(i); keys.add(d.getString("id")); names.add(d.getString("name")); }
                runOnUiThread(() -> {
                    ids.clear();
                    ids.addAll(keys);
                    ArrayAdapter<String> items = new ArrayAdapter<>(this, android.R.layout.simple_spinner_dropdown_item, names);
                    device.setAdapter(items);
                    int at = keys.indexOf(settings().getString("device", ""));
                    device.setSelection(Math.max(at, 0));
                });
            } catch (Exception e) { runOnUiThread(() -> { if (Session.phase.equals("idle")) detail.setText("Keine Verbindung: " + e.getMessage()); }); }
        }).start();
    }

    private void connection() {
        EditText url = new EditText(this), token = new EditText(this);
        url.setHint("http://100.x.y.z:8791");
        url.setInputType(InputType.TYPE_CLASS_TEXT | InputType.TYPE_TEXT_VARIATION_URI);
        url.setText(settings().getString("url", ""));
        token.setHint("Schlüssel");
        token.setInputType(InputType.TYPE_CLASS_TEXT | InputType.TYPE_TEXT_VARIATION_PASSWORD);
        LinearLayout box = new LinearLayout(this);
        box.setOrientation(LinearLayout.VERTICAL);
        box.setPadding(dp(24), dp(8), dp(24), 0);
        box.addView(url);
        box.addView(token);
        new AlertDialog.Builder(this).setTitle("Verbindung").setView(box).setNegativeButton("Abbrechen", null)
            .setPositiveButton("Speichern", (d, w) -> {
                SharedPreferences.Editor edit = settings().edit().putString("url", url.getText().toString().trim().replaceAll("/+$", ""));
                if (token.length() > 0) edit.putString("token", token.getText().toString().trim());
                edit.apply();
                devices();
            }).show();
    }

    private SharedPreferences settings() { return Net.settings(this); }
    private Intent session(String action) { return new Intent(this, Session.class).setAction(action); }
    /** The app that waits for the answer has to be in front again. */
    private void answer(String action) { send(action); moveTaskToBack(true); }
    private void send(String action) { startService(session(action)); }
    private int dp(int n) { return Math.round(n * getResources().getDisplayMetrics().density); }

    private void accent(Button b) {
        android.graphics.drawable.GradientDrawable shape = new android.graphics.drawable.GradientDrawable();
        shape.setColor(0xFF2F5BEA);
        shape.setCornerRadius(dp(24));
        b.setBackground(new android.graphics.drawable.RippleDrawable(android.content.res.ColorStateList.valueOf(0x40FFFFFF), shape, null));
        b.setTextColor(0xFFFFFFFF);
    }

    private Button button(String text, View.OnClickListener click) {
        Button b = new Button(this);
        b.setText(text);
        b.setAllCaps(false);
        b.setOnClickListener(click);
        return b;
    }

    private LinearLayout row(View first, float weight) {
        LinearLayout row = new LinearLayout(this);
        row.setGravity(Gravity.CENTER_VERTICAL);
        row.addView(first, new LinearLayout.LayoutParams(0, first instanceof Button ? dp(64) : ViewGroup.LayoutParams.WRAP_CONTENT, weight));
        return row;
    }
}
