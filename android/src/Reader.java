import android.app.UiAutomation;
import android.util.Xml;
import android.view.accessibility.AccessibilityNodeInfo;
import java.io.*;
import java.nio.charset.StandardCharsets;
import org.xmlpull.v1.XmlSerializer;

/** Prints the active window as one line of XML for each line it gets. Runs as shell, nothing is installed. */
public final class Reader {
    public static void main(String[] args) throws Exception {
        Class<?> type = Class.forName("com.android.uiautomator.core.UiAutomationShellWrapper");
        Object shell = type.getConstructor().newInstance();
        type.getMethod("connect").invoke(shell);
        UiAutomation ui = (UiAutomation) type.getMethod("getUiAutomation").invoke(shell);
        BufferedReader in = new BufferedReader(new InputStreamReader(System.in));
        PrintStream out = new PrintStream(new FileOutputStream(FileDescriptor.out), true, "UTF-8");
        out.println("ready");
        while (in.readLine() != null) {
            try { ui.waitForIdle(200, 1500); } catch (java.util.concurrent.TimeoutException busy) { }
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
