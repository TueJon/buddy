import android.app.UiAutomation;
import android.util.Xml;
import android.view.accessibility.AccessibilityNodeInfo;
import java.io.*;
import java.nio.charset.StandardCharsets;
import org.xmlpull.v1.XmlSerializer;

/**
 * An empty line prints the active window as one line of XML once it rests, "now" prints it at once. "tap X Y" taps. "text BASE64" puts UTF-8 text into the focused
 * field, which also covers umlauts that "input text" cannot type. "enter" presses the enter key of the keyboard there. Runs as shell, nothing is installed.
 */
public final class Reader {
    public static void main(String[] args) throws Exception {
        Class<?> type = Class.forName("com.android.uiautomator.core.UiAutomationShellWrapper");
        Object shell = type.getConstructor().newInstance();
        type.getMethod("connect").invoke(shell);
        UiAutomation ui = (UiAutomation) type.getMethod("getUiAutomation").invoke(shell);
        BufferedReader in = new BufferedReader(new InputStreamReader(System.in));
        PrintStream out = new PrintStream(new FileOutputStream(FileDescriptor.out), true, "UTF-8");
        out.println("ready");
        for (String line; (line = in.readLine()) != null; ) {
            if (line.startsWith("text ")) {
                out.println(fill(ui, line.substring(5)) ? "ok" : "no");
                continue;
            }
            if (line.equals("enter")) {
                AccessibilityNodeInfo field = ui.findFocus(AccessibilityNodeInfo.FOCUS_INPUT);
                boolean sent = field != null && field.isEditable()
                    && field.performAction(AccessibilityNodeInfo.AccessibilityAction.ACTION_IME_ENTER.getId());
                out.println(sent ? "ok" : "no");
                continue;
            }
            if (line.startsWith("tap ")) {
                String[] at = line.split(" ");
                out.println(tap(ui, Float.parseFloat(at[1]), Float.parseFloat(at[2])) ? "ok" : "no");
                continue;
            }
            if (!line.equals("now")) try { ui.waitForIdle(200, 1500); } catch (java.util.concurrent.TimeoutException busy) { }
            ui.clearCache();
            AccessibilityNodeInfo root = ui.getRootInActiveWindow();
            StringWriter text = new StringWriter();
            XmlSerializer xml = Xml.newSerializer();
            xml.setOutput(text);
            xml.startTag("", "hierarchy");
            if (root != null) node(xml, root);
            xml.endTag("", "hierarchy");
            xml.flush();
            out.println(text.toString().replace('\n', ' ').replace('\r', ' '));
        }
        type.getMethod("disconnect").invoke(shell);
        System.exit(0);
    }

    static boolean tap(UiAutomation ui, float x, float y) {
        long down = android.os.SystemClock.uptimeMillis();
        boolean ok = true;
        for (int action : new int[] {android.view.MotionEvent.ACTION_DOWN, android.view.MotionEvent.ACTION_UP}) {
            if (action == android.view.MotionEvent.ACTION_UP) android.os.SystemClock.sleep(40);
            android.view.MotionEvent e = android.view.MotionEvent.obtain(down, android.os.SystemClock.uptimeMillis(), action, x, y, 0);
            e.setSource(android.view.InputDevice.SOURCE_TOUCHSCREEN);
            ok &= ui.injectInputEvent(e, true);
            e.recycle();
        }
        return ok;
    }

    static boolean fill(UiAutomation ui, String code) {
        String text = new String(android.util.Base64.decode(code, 0), StandardCharsets.UTF_8);
        for (int attempt = 0; attempt < 25; attempt++) {
            AccessibilityNodeInfo field = ui.findFocus(AccessibilityNodeInfo.FOCUS_INPUT);
            if (field != null && field.isEditable() && !field.isPassword()) {
                android.os.Bundle value = new android.os.Bundle();
                value.putCharSequence(AccessibilityNodeInfo.ACTION_ARGUMENT_SET_TEXT_CHARSEQUENCE, text);
                return field.performAction(AccessibilityNodeInfo.ACTION_SET_TEXT, value);
            }
            android.os.SystemClock.sleep(100);
        }
        return false;
    }

    static void node(XmlSerializer xml, AccessibilityNodeInfo n) throws IOException {
        if (!n.isVisibleToUser()) return;
        android.graphics.Rect r = new android.graphics.Rect();
        n.getBoundsInScreen(r);
        xml.startTag("", "node");
        put(xml, "package", n.getPackageName());
        put(xml, "class", n.getClassName());
        put(xml, "resource-id", n.getViewIdResourceName());
        put(xml, "text", n.isPassword() ? "" : n.getText());
        put(xml, "content-desc", n.getContentDescription());
        put(xml, "clickable", n.isClickable());
        put(xml, "checkable", n.isCheckable());
        put(xml, "checked", n.isChecked());
        put(xml, "editable", n.isEditable());
        put(xml, "enabled", n.isEnabled());
        put(xml, "selected", n.isSelected());
        put(xml, "focused", n.isFocused());
        put(xml, "bounds", "[" + r.left + "," + r.top + "][" + r.right + "," + r.bottom + "]");
        for (int i = 0; i < n.getChildCount(); i++) {
            AccessibilityNodeInfo child = n.getChild(i);
            if (child != null) node(xml, child);
        }
        xml.endTag("", "node");
    }

    static void put(XmlSerializer xml, String name, Object value) throws IOException {
        String clean = value == null ? "" : value.toString().replaceAll("[\\p{Cntrl}\\p{Cs}\\uFFFE\\uFFFF]", " ");
        xml.attribute("", name, clean);
    }
}
