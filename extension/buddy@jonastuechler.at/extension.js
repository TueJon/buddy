// Buddy in the Shell: the floating window, a glow at the screen edge, a ripple at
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

const NAME = 'at.jonastuechler.Buddy';
const PATH = '/at/jonastuechler/Buddy/Overlay';
const Proxy = Gio.DBusProxy.makeProxyWrapper(`<node><interface name="at.jonastuechler.Buddy1">
  <method name="Hello"><arg name="overlay" type="ai" direction="in"/><arg name="status" type="s" direction="out"/></method>
  <method name="Toggle"/><method name="Stop"/><method name="ShowWindow"/>
  <method name="Mute"><arg name="on" type="b" direction="in"/></method>
  <method name="Answer"><arg name="yes" type="b" direction="in"/></method>
  <method name="Say"><arg name="text" type="s" direction="in"/></method>
  <method name="Typing"><arg name="on" type="b" direction="in"/></method>
  <method name="Cover"><arg name="box" type="ai" direction="in"/></method>
  <method name="Pointer"><arg name="at" type="ai" direction="in"/></method>
  <method name="Remember"><arg name="monitors" type="s" direction="in"/><arg name="place" type="ai" direction="in"/></method>
  <signal name="Status"><arg type="s"/></signal>
  <signal name="Level"><arg type="d"/></signal>
  <signal name="Click"/>
</interface></node>`);

export default class Buddy extends Extension {
    enable() {
        this._window = new FloatingWindow((...args) => this._call(...args));
        this._glow = new St.Widget({style_class: 'buddy-glow', visible: false, opacity: 0, reactive: false});
        Main.layoutManager.addTopChrome(this._glow);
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
        this._glow.destroy();
        this._window = this._panel = this._glow = null;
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
        const area = Main.layoutManager.primaryMonitor;
        if (!area)
            return;
        this._glow.set_position(area.x, area.y);
        this._glow.set_size(area.width, area.height);
    }

    // The app ------------------------------------------------------------------
    _connect() {
        // An answer that arrives after this connection has ended must not change anything.
        const ended = this._ended = new Gio.Cancellable();
        new Proxy(Gio.DBus.session, NAME, PATH, async (proxy, error) => {
            if (error || ended.is_cancelled())
                return;
            this._proxy = proxy;
            this._signals = [
                proxy.connectSignal('Status', (_p, _s, [text]) => this._update(JSON.parse(text))),
                proxy.connectSignal('Level', (_p, _s, [level]) => this._window.level(level)),
                proxy.connectSignal('Click', () => this._ripple()),
            ];
            try {
                const [text] = await proxy.HelloAsync(this._window.area, ended);
                // The answer and the end can come at the same moment, too late to cancel.
                if (ended.is_cancelled())
                    return;
                this._window.forget();
                this._update(JSON.parse(text));
            } catch (e) {
                console.debug(`Buddy: ${e.message}`);
            }
        }, ended, Gio.DBusProxyFlags.DO_NOT_AUTO_START);
    }

    _disconnect() {
        this._ended?.cancel();
        this._signals?.forEach(id => this._proxy.disconnectSignal(id));
        this._window?.hide();
        this._signals = this._proxy = null;
        this._light(false);
        this._follow(false);
        this._compose(false);
        this._panel.visible = false;
    }

    _call(method, ...args) {
        this._proxy?.[`${method}Async`](...args).catch(e => console.debug(`Buddy: ${e.message}`));
    }

    _update(status) {
        if (!this._window)
            return;
        this._compose(status.state !== 'idle');
        this._panel.visible = status.state !== 'idle';
        this._panel.accessible_name = `Buddy, ${status.text.show}`;
        this._light(status.state === 'live' && status.glow);
        this._window.update(status);
        this._follow(status.state === 'live');
    }

    // A window that fills a monitor can go to it past the compositor. The capture that GNOME's
    // dialog hands out then gets no picture, so during a session of the app every window is
    // composed.
    _compose(on) {
        if (Boolean(this._composed) === on)
            return;
        this._composed = on;
        if (on)
            global.compositor.disable_unredirect();
        else
            global.compositor.enable_unredirect();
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
    _light(on) {
        if (this._glow._on === on)
            return;
        this._glow._on = on;
        this._glow.remove_all_transitions();
        this._glow.visible = true;
        this._glow.ease({
            opacity: on ? 255 : 0, duration: on ? 260 : 180, mode: Clutter.AnimationMode.EASE_OUT_CUBIC,
            onComplete: () => { this._glow.visible = on; },
        });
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
