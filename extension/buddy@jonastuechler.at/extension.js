// Buddy in the Shell: the floating window, a glow around each monitor it looks at, a ripple at
// each click and a panel icon. It only shows what the app reports and passes on what the
// user presses or types, and during a session on which monitor the pointer is. It never
// sees the microphone, the screen or a key.
import Clutter from 'gi://Clutter';
import Gio from 'gi://Gio';
import GLib from 'gi://GLib';
import Graphene from 'gi://Graphene';
import Shell from 'gi://Shell';
import St from 'gi://St';

import {Extension} from 'resource:///org/gnome/shell/extensions/extension.js';
import * as Main from 'resource:///org/gnome/shell/ui/main.js';
import * as PanelMenu from 'resource:///org/gnome/shell/ui/panelMenu.js';

import {FloatingWindow} from './window.js';

// Milliseconds the edge of a monitor stays lit after a look.
const REST = 700;
const NAME = 'at.jonastuechler.Buddy';
const PATH = '/at/jonastuechler/Buddy/Overlay';
const Proxy = Gio.DBusProxy.makeProxyWrapper(`<node><interface name="at.jonastuechler.Buddy1">
  <method name="Hello"><arg name="overlay" type="ai" direction="in"/><arg name="status" type="s" direction="out"/></method>
  <method name="Toggle"/><method name="Stop"/><method name="ShowWindow"/>
  <method name="Mute"><arg name="on" type="b" direction="in"/></method>
  <method name="Answer"><arg name="yes" type="b" direction="in"/></method>
  <method name="Say"><arg name="text" type="s" direction="in"/></method>
  <method name="Extend"><arg name="seconds" type="i" direction="in"/></method>
  <method name="Typing"><arg name="on" type="b" direction="in"/></method>
  <method name="Cover"><arg name="box" type="ai" direction="in"/></method>
  <method name="Pointer"><arg name="at" type="ai" direction="in"/></method>
  <method name="Remember"><arg name="monitors" type="s" direction="in"/><arg name="place" type="ai" direction="in"/></method>
  <signal name="Status"><arg type="s"/></signal>
  <signal name="Level"><arg type="d"/></signal>
  <signal name="Click"/>
  <signal name="Look"><arg type="aai"/></signal>
</interface></node>`);

export default class Buddy extends Extension {
    enable() {
        this._window = new FloatingWindow((...args) => this._call(...args));
        this._glows = [];
        this._buildPanel();
        this._place();
        this._monitors = Main.layoutManager.connect('monitors-changed', () => this._place());
        this._watch = Gio.bus_watch_name(Gio.BusType.SESSION, NAME, Gio.BusNameWatcherFlags.NONE,
            () => this._connect(), () => this._disconnect());
    }

    disable() {
        Gio.bus_unwatch_name(this._watch);
        Main.layoutManager.disconnect(this._monitors);
        // The app window takes over again.
        this._call('Hello', []);
        this._disconnect();
        this._window.destroy();
        this._panel.destroy();
        this._dim();
        this._window = this._panel = this._glows = null;
    }

    _buildPanel() {
        this._panel = new PanelMenu.Button(0.5, 'Buddy', true);
        this._panel.add_child(new St.Icon({
            gicon: Gio.icon_new_for_string(`${this.path}/buddy-symbolic.svg`), style_class: 'system-status-icon buddy-panel',
        }));
        this._panel.connect('button-press-event', () => {
            // Only the Shell may bring a minimised window to the front.
            const app = Shell.AppSystem.get_default().lookup_app(`${NAME}.desktop`);
            app ? app.activate() : this._call('ShowWindow');
            return Clutter.EVENT_STOP;
        });
        this._panel.visible = false;
        Main.panel.addToStatusArea('buddy', this._panel);
    }

    _place() {
        this._dim();
        this._glows = Main.layoutManager.monitors.map(({x, y, width, height}) => {
            const glow = new St.Widget({style_class: 'buddy-glow', visible: false, opacity: 0, reactive: false, x, y, width, height});
            Main.layoutManager.addTopChrome(glow);
            return glow;
        });
    }

    // The app ------------------------------------------------------------------
    _connect() {
        new Proxy(Gio.DBus.session, NAME, PATH, async (proxy, error) => {
            if (error || !this._window)
                return;
            this._proxy = proxy;
            this._signals = [
                proxy.connectSignal('Status', (_p, _s, [text]) => this._update(JSON.parse(text))),
                proxy.connectSignal('Level', (_p, _s, [level]) => this._window.level(level)),
                proxy.connectSignal('Click', () => this._ripple()),
                proxy.connectSignal('Look', (_p, _s, [boxes]) => this._look(boxes)),
            ];
            try {
                const [text] = await proxy.HelloAsync(this._window.area);
                this._window?.forget();
                this._update(JSON.parse(text));
            } catch (e) {
                console.debug(`Buddy: ${e.message}`);
            }
        }, null, Gio.DBusProxyFlags.DO_NOT_AUTO_START);
    }

    _disconnect() {
        this._signals?.forEach(id => this._proxy.disconnectSignal(id));
        this._window?.hide();
        this._signals = this._proxy = null;
        this._glows.forEach(glow => this._light(glow, false));
        this._follow(false);
        this._panel.visible = false;
    }

    _call(method, ...args) {
        this._proxy?.[`${method}Async`](...args).catch(e => console.debug(`Buddy: ${e.message}`));
    }

    _update(status) {
        if (!this._window)
            return;
        this._panel.visible = status.state !== 'idle';
        this._panel.accessible_name = `Buddy, ${status.text.show}`;
        if (status.state !== 'live' || !status.glow)
            this._glows.forEach(glow => this._light(glow, false));
        this._window.update(status);
        this._follow(status.state === 'live');
    }

    // The monitor with the pointer gets the sharpest picture. Nothing tells when the pointer
    // changes to another one, so this looks four times a second, only during a session.
    _follow(on) {
        if (Boolean(this._pointer) === on)
            return;
        if (!on) {
            GLib.source_remove(this._pointer);
            this._pointer = 0;
            return;
        }
        let last = -1;
        const look = () => {
            const monitor = global.display.get_current_monitor();
            if (monitor !== last) {
                last = monitor;
                this._call('Pointer', global.get_pointer().slice(0, 2).map(Math.round));
            }
            return GLib.SOURCE_CONTINUE;
        };
        this._pointer = GLib.timeout_add(GLib.PRIORITY_LOW, 250, look);
        look();
    }

    // Glow and ripple ------------------------------------------------------------
    /** A planner gets a picture of these monitors. Each of them lights up for a moment. */
    _look(boxes) {
        for (const glow of this._glows) {
            const x = glow.x + glow.width / 2, y = glow.y + glow.height / 2;
            if (!boxes.some(([left, top, width, height]) => x >= left && x < left + width && y >= top && y < top + height))
                continue;
            this._light(glow, true);
            // While Buddy keeps looking it stays on instead of flickering.
            glow._timer = GLib.timeout_add(GLib.PRIORITY_DEFAULT, REST, () => {
                glow._timer = 0;
                this._light(glow, false);
                return GLib.SOURCE_REMOVE;
            });
        }
    }

    _light(glow, on) {
        if (glow._timer)
            GLib.source_remove(glow._timer);
        glow._timer = 0;
        if (Boolean(glow._on) === on)
            return;
        glow._on = on;
        glow.remove_all_transitions();
        glow.visible = true;
        glow.ease({
            opacity: on ? 255 : 0, duration: on ? 200 : 600, mode: Clutter.AnimationMode.EASE_OUT_CUBIC,
            onComplete: () => { glow.visible = on; },
        });
    }

    _dim() {
        for (const glow of this._glows) {
            this._light(glow, false);
            glow.destroy();
        }
        this._glows = [];
    }

    // Short, because the engine waits until the screen rests before it looks again.
    _ripple() {
        this._window.orb.ripple();
        const [x, y] = global.get_pointer(), size = 44;
        const ring = new St.Widget({
            style_class: 'buddy-ripple', reactive: false, width: size, height: size,
            x: x - size / 2, y: y - size / 2, scale_x: 0.35, scale_y: 0.35, pivot_point: new Graphene.Point({x: 0.5, y: 0.5}),
        });
        Main.uiGroup.add_child(ring);
        ring.ease({
            scale_x: 1, scale_y: 1, opacity: 0, duration: 180, mode: Clutter.AnimationMode.EASE_OUT_QUAD,
            onStopped: () => ring.destroy(),
        });
    }
}
