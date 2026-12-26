import Clutter from 'gi://Clutter';
import Gio from 'gi://Gio';
import GLib from 'gi://GLib';
import Shell from 'gi://Shell';
import {Extension} from 'resource:///org/gnome/shell/extensions/extension.js';
import * as Main from 'resource:///org/gnome/shell/ui/main.js';

const API = `<node><interface name="at.buddy.Rig"><method name="Ready"/>
<method name="Shot"><arg type="s" direction="in"/></method>
<method name="Tap"><arg type="d" direction="in"/><arg type="d" direction="in"/></method>
<method name="Drag"><arg type="ad" direction="in"/><arg type="s" direction="in"/></method>
<method name="Type"><arg type="s" direction="in"/></method>
<method name="Key"><arg type="s" direction="in"/></method>
<method name="Focus"><arg type="s" direction="out"/></method>
<method name="Composed"><arg type="i" direction="out"/></method>
<method name="Busy"><arg type="i" direction="in"/></method>
<method name="Overlay"><arg type="s" direction="out"/></method></interface></node>`;
const wait = ms => new Promise(done => GLib.timeout_add(GLib.PRIORITY_DEFAULT, ms, () => { done(); return GLib.SOURCE_REMOVE; }));
const now = () => GLib.get_monotonic_time();

// How often Buddy at the moment keeps windows from going to a monitor past the compositor. It
// outlives this extension, because the Shell restarts it when it switches Buddy's off.
let composed = 0;

export default class Rig extends Extension {
    enable() {
        this._object = Gio.DBusExportedObject.wrapJSObject(API, this);
        this._object.export(Gio.DBus.session, '/at/buddy/Rig');
        this._name = Gio.bus_own_name(Gio.BusType.SESSION, 'at.buddy.Rig', 0, null, null, null);
        const seat = Clutter.get_default_backend().get_default_seat();
        this._pointer = seat.create_virtual_device(Clutter.InputDeviceType.POINTER_DEVICE);
        this._keyboard = seat.create_virtual_device(Clutter.InputDeviceType.KEYBOARD_DEVICE);
        Main.overview.hide();
        if (Object.hasOwn(global.compositor, 'disable_unredirect'))
            return;
        for (const [name, step] of [['disable_unredirect', 1], ['enable_unredirect', -1]]) {
            const plain = global.compositor[name];
            global.compositor[name] = function () {
                if (new Error().stack.includes('buddy@jonastuechler.at'))
                    composed += step;
                plain.call(this);
            };
        }
    }
    disable() { this._object.unexport(); Gio.bus_unown_name(this._name); }
    Composed() { return composed; }
    /** Holds the Shell up, so that everything sent to it meanwhile arrives at the same moment. */
    Busy(ms) {
        for (const end = now() + ms * 1000; now() < end;);
    }
    Ready() { Main.overview.hide(); }
    async ShotAsync([path], invocation) {
        const stream = Gio.File.new_for_path(path).replace(null, false, 0, null);
        const shot = new Shell.Screenshot();
        shot.screenshot(false, stream, (o, r) => { shot.screenshot_finish(r); stream.close(null); invocation.return_value(null); });
    }
    Tap(x, y) {
        this._pointer.notify_absolute_motion(now(), x, y);
        this._pointer.notify_button(now(), Clutter.BUTTON_PRIMARY, Clutter.ButtonState.PRESSED);
        this._pointer.notify_button(now(), Clutter.BUTTON_PRIMARY, Clutter.ButtonState.RELEASED);
    }
    async DragAsync([[x, y, x2, y2], letter], invocation) {
        this._pointer.notify_absolute_motion(now(), x, y);
        await wait(30);
        this._pointer.notify_button(now(), Clutter.BUTTON_PRIMARY, Clutter.ButtonState.PRESSED);
        // Starts slowly, like a hand. The Shell looks for the target where the pointer is by then, not where it was
        // pressed, so a jump out of the overlay right after the press can miss it.
        await wait(50);
        for (let i = 1; i <= 20; i++) {
            await wait(16);
            const way = (i / 20) ** 2;
            this._pointer.notify_absolute_motion(now(), x + (x2 - x) * way, y + (y2 - y) * way);
            if (i === 10 && letter)
                this._press(Clutter.unicode_to_keysym(letter.codePointAt(0)));
        }
        await wait(30);
        this._pointer.notify_button(now(), Clutter.BUTTON_PRIMARY, Clutter.ButtonState.RELEASED);
        invocation.return_value(null);
    }
    _press(symbol) {
        this._keyboard.notify_keyval(now(), symbol, Clutter.KeyState.PRESSED);
        this._keyboard.notify_keyval(now(), symbol, Clutter.KeyState.RELEASED);
    }
    async TypeAsync([text], invocation) {
        for (const letter of text) {
            this._press(Clutter.unicode_to_keysym(letter.codePointAt(0)));
            await wait(8);
        }
        invocation.return_value(null);
    }
    /** Modifiers such as Control_L are held until the end: Control_L+Alt_L+Tab+Tab. */
    async KeyAsync([names], invocation) {
        const held = [];
        for (const name of names.split('+')) {
            const symbol = Clutter[`KEY_${name}`];
            if (name.endsWith('_L')) {
                this._keyboard.notify_keyval(now(), symbol, Clutter.KeyState.PRESSED);
                held.unshift(symbol);
            } else {
                this._press(symbol);
            }
            await wait(held.length ? 120 : 0);
        }
        held.forEach(symbol => this._keyboard.notify_keyval(now(), symbol, Clutter.KeyState.RELEASED));
        invocation.return_value(null);
    }
    // Who gets the keyboard: a part of the Shell or a window.
    Focus() {
        const actor = global.stage.get_key_focus();
        const own = [];
        for (let a = actor; a; a = a.get_parent()) own.push(a.style_class ?? '');
        return JSON.stringify({window: global.display.focus_window?.title ?? '', shell: own.join(' ').trim()});
    }
    // Where the parts of the overlay are, so that a test can press them.
    Overlay() {
        const out = {};
        const visit = actor => {
            for (const name of actor.style_class?.split(' ') ?? []) {
                if (!name.startsWith('buddy-') || !actor.mapped || name in out)
                    continue;
                // Finishes a pending layout, so that place and size belong together.
                const area = actor.get_allocation_box();
                out[name] = [...actor.get_transformed_position(), area.get_width(), area.get_height(), actor.text ?? '', actor.accessible_name ?? ''];
            }
            actor.get_children().forEach(visit);
        };
        visit(Main.uiGroup);
        return JSON.stringify(out);
    }
}
