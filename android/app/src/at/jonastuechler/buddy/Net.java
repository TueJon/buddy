package at.jonastuechler.buddy;

import android.content.Context;
import android.content.SharedPreferences;
import java.io.*;
import java.net.HttpURLConnection;
import java.net.URL;
import java.nio.charset.StandardCharsets;

final class Net {
    static SharedPreferences settings(Context c) { return c.getSharedPreferences("buddy", Context.MODE_PRIVATE); }

    /** GET without a body, otherwise POST. Throws with a readable reason. */
    static String call(Context c, String path, byte[] body, String type) throws IOException {
        SharedPreferences s = settings(c);
        HttpURLConnection to = (HttpURLConnection) new URL(s.getString("url", "") + path).openConnection();
        try {
            to.setConnectTimeout(4000);
            to.setReadTimeout(30000);
            to.setInstanceFollowRedirects(false);
            to.setRequestProperty("Authorization", "Bearer " + s.getString("token", ""));
            if (body != null) {
                to.setDoOutput(true);
                to.setRequestProperty("Content-Type", type);
                to.setFixedLengthStreamingMode(body.length);
                try (OutputStream out = to.getOutputStream()) { out.write(body); }
            }
            int code = to.getResponseCode();
            if (code == 401) throw new IOException("Schlüssel passt nicht");
            if (code == 409) throw new IOException("Buddy arbeitet noch");
            if (code != 200) throw new IOException("Server meldet " + code);
            try (InputStream in = to.getInputStream()) { return new String(in.readAllBytes(), StandardCharsets.UTF_8); }
        } finally { to.disconnect(); }
    }

    static String json(Context c, String path, org.json.JSONObject body) throws IOException {
        return call(c, path, body.toString().getBytes(StandardCharsets.UTF_8), "application/json");
    }
}
