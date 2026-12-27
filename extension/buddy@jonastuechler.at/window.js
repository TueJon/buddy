// The floating window of a session: small while all is well, larger when there is
// something to read, with a field to type an answer or a correction.
//
// It takes the keyboard only when the user clicks into the field, and it tells the app at
// any time which part of the screen it covers, so that Buddy neither sees nor clicks it.
import Clutter from 'gi://Clutter';
import Gio from 'gi://Gio';
import GLib from 'gi://GLib';
import GObject from 'gi://GObject';
import Meta from 'gi://Meta';
import Pango from 'gi://Pango';
import St from 'gi://St';

import * as Main from 'resource:///org/gnome/shell/ui/main.js';

import {Orb} from './orb.js';

const WIDTH = 480, GAP = 10, RADIUS = 24;
const GROW = 240, FADE = 180;
// The picture reaches the model a little late. A place stays covered that much longer.
const LINGER = 350;
// An abandoned field gives the keyboard back.
const FORGOTTEN = 25;
const {CENTER, START, END} = Clutter.ActorAlign;
const OUT = Clutter.AnimationMode.EASE_OUT_CUBIC;

function label(style_class, props = {}, lines = false) {
    const widget = new St.Label({style_class, y_align: CENTER, ...props});
    widget.clutter_text.set(lines
        ? {line_wrap: true, line_wrap_mode: Pango.WrapMode.WORD_CHAR, ellipsize: Pango.EllipsizeMode.NONE}
        : {ellipsize: Pango.EllipsizeMode.END});
    return widget;
}

function put(widget, text) {
    if (widget.text !== text)
        widget.text = text;
}

function toggleClass(widget, name, on) {
    if (on)
        widget.add_style_class_name(name);
    else
        widget.remove_style_class_name(name);
}

function round(icon, action, ...classes) {
    const widget = new St.Button({
        style_class: ['buddy-round', ...classes].join(' '), can_focus: true, y_align: CENTER,
        child: new St.Icon({icon_name: icon, style_class: 'buddy-icon'}),
    });
    widget.connect('clicked', action);
    return widget;
}

function box(style_class, children, props = {}) {
    const widget = new St.BoxLayout({style_class, ...props});
    children.forEach(child => widget.add_child(child));
    return widget;
}

const COLUMN = {orientation: Clutter.Orientation.VERTICAL};

/** Icons stand under the ball, texts under the words, at any text size. */
function under(icon) {
    icon.x_align = CENTER;
    return new St.Bin({style_class: 'buddy-column', child: icon, y_align: icon.y_align});
}

/** The real size. `width` and `height` answer with a wish while a new layout is pending. */
function sizeOf(actor) {
    const area = actor.get_allocation_box();
    return {width: area.get_width(), height: area.get_height()};
}

/** As high as its content up to a limit, from there on it scrolls. */
const Scroll = GObject.registerClass(class BuddyScroll extends St.ScrollView {
    _init(content) {
        super._init({
            style_class: 'buddy-scroll vfade', x_expand: true, overlay_scrollbars: true,
            hscrollbar_policy: St.PolicyType.NEVER, vscrollbar_policy: St.PolicyType.AUTOMATIC,
            child: box('', [content], COLUMN),
        });
        this.limit = Infinity;
    }

    vfunc_get_preferred_height(width) {
        const wanted = Math.min(this.limit, this.child.get_preferred_height(width)[1]);
        return [wanted, wanted];
    }
});

/** Opens and closes smoothly around its content, which always keeps its full size. */
const Reveal = GObject.registerClass({
    Properties: {'extent': GObject.ParamSpec.double('extent', null, null, GObject.ParamFlags.READWRITE, -1, 10000, -1)},
}, class BuddyReveal extends St.Widget {
    _init(child) {
        super._init({clip_to_allocation: true, visible: false, opacity: 0});
        this._extent = -1;
        this.open = false;
        this.goal = 0;
        this._child = child;
        this.add_child(child);
    }

    get extent() {
        return this._extent;
    }

    set extent(value) {
        if (this._extent === value)
            return;
        this._extent = value;
        this.notify('extent');
        this.queue_relayout();
    }

    vfunc_get_preferred_width() {
        // The window has a fixed width. A long text must never widen it, not even for one frame.
        return [0, 0];
    }

    vfunc_get_preferred_height(width) {
        const wanted = this._extent < 0 ? this._child.get_preferred_height(width)[1] : Math.round(this._extent);
        return [wanted, wanted];
    }

    vfunc_allocate(area) {
        this.set_allocation(area);
        const width = area.get_width();
        this._child.allocate(new Clutter.ActorBox({x1: 0, y1: 0, x2: width, y2: this._child.get_preferred_height(width)[1]}));
    }

    /** Move to the size that fits. The caller has already put the new content in. */
    show_as(open, width) {
        const now = this._now;
        const goal = open ? this._child.get_preferred_height(width)[1] : 0;
        if (open === this.open && Math.abs(goal - this.goal) < 1)
            return;
        this.open = open;
        this.goal = goal;
        this.remove_all_transitions();
        this.extent = now;
        this.visible = true;
        this.ease({opacity: open ? 255 : 0, duration: open ? GROW : FADE, mode: OUT});
        this.ease_property('extent', goal, {
            duration: GROW, mode: OUT,
            onComplete: () => {
                this.visible = open;
                this.extent = -1;
            },
        });
    }

    get missing() {
        return this.goal - this._now;
    }

    get _now() {
        return !this.visible ? 0 : this._extent < 0 ? sizeOf(this).height : this._extent;
    }
});

/** Only the visible shape takes clicks, not the empty corners around it. */
const Surface = GObject.registerClass(class BuddySurface extends St.BoxLayout {
    vfunc_pick(context) {
        if (this.should_pick(context)) {
            const {width, height} = sizeOf(this), unit = St.ThemeContext.get_for_stage(global.stage).scale_factor;
            const radius = Math.min(RADIUS * unit, height / 2), step = radius / 6;
            const strip = (inset, y1, y2) => this.pick_box(context, new Clutter.ActorBox({x1: inset, y1, x2: width - inset, y2}));
            for (let y = 0; y < radius - 0.01; y += step) {
                const inset = radius - Math.sqrt(radius ** 2 - (radius - y - step / 2) ** 2);
                strip(inset, y, y + step);
                strip(inset, height - y - step, height - y);
            }
            strip(0, radius, height - radius);
        }
        this.get_children().forEach(child => child.pick(context));
    }
});

export class FloatingWindow {
    /** @param call  passes a method and its arguments on to the app */
    constructor(call) {
        this._call = call;
        this._status = null;
        this._shown = this._typing = this._wanted = false;
        this._expanded = this._writing = false;
        this._closed = new Set();
        this._trail = [];
        this._build();
        const settings = St.Settings.get();
        this._look = [settings, ['color-scheme', 'high-contrast', 'font-name'].map(name =>
            settings.connect(`notify::${name}`, () => this._style()))];
        this._text = new Gio.Settings({schema_id: 'org.gnome.desktop.interface'});
        this._textId = this._text.connect('changed::text-scaling-factor', () => this.place());
        this._stage = global.stage.connect('notify::key-focus', () => this._focusMoved());
        this._monitors = Main.layoutManager.connect('monitors-changed', () => this.place());
        this._areas = global.display.connect('workareas-changed', () => this.place());
        this._style();
        this.place();
    }

    destroy() {
        this._leave();
        this._shown = false;
        this._clearMessages();
        for (const name of ['_pull', '_ticker', '_seconds', '_idle', '_patience'])
            this._cancel(name);
        this._look[1].forEach(id => this._look[0].disconnect(id));
        this._text.disconnect(this._textId);
        global.stage.disconnect(this._stage);
        Main.layoutManager.disconnect(this._monitors);
        global.display.disconnect(this._areas);
        this.frame.destroy();
        this.frame = null;
    }

    // Parts --------------------------------------------------------------------
    _build() {
        this.orb = new Orb();
        this._words = label('buddy-words', {x_expand: true});
        // The newest words matter most, so a long sentence loses its beginning.
        this._words.clutter_text.ellipsize = Pango.EllipsizeMode.START;
        this._ruler = new St.Label({style_class: 'buddy-words', visible: false});
        this._doingIcon = new St.Icon({style_class: 'buddy-doing-icon', y_align: CENTER});
        this._doing = label('buddy-doing');
        this._clock = label('buddy-clock');
        this._arrow = new St.Icon({style_class: 'buddy-arrow', icon_name: 'pan-down-symbolic', y_align: CENTER});
        // The last step opens the list of the steps before it.
        this._more = new St.Button({
            style_class: 'buddy-more', can_focus: true, x_align: START,
            child: box('buddy-second', [this._clock, this._doingIcon, this._doing, this._arrow]),
        });
        this._more.connect('clicked', () => this._expand(!this._expanded));
        this._keys = round('input-keyboard-symbolic', () => this._write(), 'buddy-keys');
        this._mute = round('audio-input-microphone-symbolic', () => this._call('Mute', !this._status?.muted), 'buddy-mute');
        this._stop = round('media-playback-stop-symbolic', () => this._call('Stop'), 'buddy-stop');
        const head = box('buddy-head', [
            this.orb, this._ruler,
            box('', [this._words, this._more], {...COLUMN, x_expand: true, y_align: CENTER}),
            box('buddy-tools', [this._keys, this._mute, this._stop], {y_align: CENTER}),
        ]);

        this._noticeIcon = new St.Icon({style_class: 'buddy-notice-icon', y_align: START});
        this._noticeTitle = label('buddy-notice-title', {}, true);
        this._noticeText = label('buddy-notice-text', {}, true);
        this._noticeClose = round('window-close-symbolic', () => this._dismiss(this._noticeKey), 'buddy-close');
        this._notice = new Reveal(box('buddy-section', [box('buddy-notice', [
            under(this._noticeIcon), box('', [this._noticeTitle, this._noticeText], {...COLUMN, x_expand: true, y_align: CENTER}), this._noticeClose,
        ], {x_expand: true})]));

        this._messageText = label('buddy-message-text', {}, true);
        this._messageClose = round('window-close-symbolic', () => this._dismiss(this._messageKey), 'buddy-close');
        this._messageClose.y_align = START;
        this._messageScroll = new Scroll(this._messageText);
        this._message = new Reveal(box('buddy-section buddy-message', [this._messageScroll, this._messageClose]));

        this._questionText = label('buddy-question-text', {}, true);
        this._questionScroll = new Scroll(this._questionText);
        const answer = (yes, ...classes) => {
            const button = new St.Button({style_class: ['buddy-answer', ...classes].join(' '), can_focus: true, x_expand: true});
            button.connect('clicked', () => this._call('Answer', yes));
            return button;
        };
        this._no = answer(false);
        this._yes = answer(true, 'buddy-yes');
        this._answers = box('buddy-answers', [this._no, this._yes]);
        this._answers.layout_manager.homogeneous = true;
        this._question = new Reveal(box('buddy-section', [
            box('buddy-question', [this._questionScroll, this._answers], {...COLUMN, x_expand: true}),
        ]));

        this._ends = label('buddy-question-text', {}, true);
        this._endsClose = round('window-close-symbolic', () => this._dismiss('soon'), 'buddy-close');
        this._longer = box('buddy-answers', []);
        this._longer.layout_manager.homogeneous = true;
        this._soon = new Reveal(box('buddy-section', [box('buddy-question buddy-ending', [
            box('', [this._ends, this._endsClose]), this._longer,
        ], {...COLUMN, x_expand: true})]));
        this._ends.x_expand = true;

        this._list = box('buddy-steps', [], COLUMN);
        this._stepsScroll = new Scroll(this._list);
        this._steps = new Reveal(box('buddy-section', [this._stepsScroll]));

        this._entry = new St.Entry({style_class: 'buddy-entry', can_focus: true, x_expand: true, y_align: CENTER});
        this._send = round('document-send-symbolic', () => this._submit(), 'buddy-send');
        // The keyboard may only change hands while Buddy is not using it. So the first click
        // goes to the place of the field, and the field itself takes clicks once it may write.
        // Swallowing the press instead would leave the drag gesture of the window dead.
        const text = this._entry.clutter_text;
        this._entry.reactive = text.reactive = false;
        this._spot = box('', [this._entry], {x_expand: true, y_align: CENTER, reactive: true});
        const click = new Clutter.ClickGesture();
        click.connect('recognize', () => this._enter());
        this._spot.add_action(click);
        this._field = new Reveal(box('buddy-section buddy-field', [this._spot, this._send]));
        text.connect('activate', () => this._submit());
        text.connect('text-changed', () => {
            this._rest();
            toggleClass(this._send, 'buddy-ready', Boolean(this._entry.text.trim()));
        });

        this._sections = [this._notice, this._soon, this._message, this._question, this._steps, this._field];
        this.surface = new Surface({
            ...COLUMN, style_class: 'buddy-window', reactive: true, x_expand: true, y_expand: true,
            accessible_name: 'Buddy',
        });
        [head, ...this._sections].forEach(child => this.surface.add_child(child));
        this.surface.connect('key-press-event', (_actor, event) => {
            if (event.get_key_symbol() !== Clutter.KEY_Escape)
                return Clutter.EVENT_PROPAGATE;
            this._leave();
            return Clutter.EVENT_STOP;
        });

        this.surface.connect('captured-event', (_actor, event) => this._dragEvent(event));

        // The frame is the room the window may grow into. Only the window itself takes clicks.
        this.frame = new St.Widget({layout_manager: new Clutter.BinLayout(), visible: false, opacity: 0, reactive: false});
        this.frame.add_child(this.surface);
        Main.layoutManager.addTopChrome(this.frame);
        Main.ctrlAltTabManager.addGroup(this.surface, 'Buddy', 'audio-input-microphone-symbolic');
    }

    _style() {
        const settings = St.Settings.get();
        toggleClass(this.surface, 'buddy-light', settings.color_scheme !== St.SystemColorScheme.PREFER_DARK);
        toggleClass(this.surface, 'buddy-contrast', settings.high_contrast);
        this._fit();
    }

    // Place --------------------------------------------------------------------
    get _setup() {
        return Main.layoutManager.monitors.map(m => `${m.width}x${m.height}+${m.x}+${m.y}`).join(' ');
    }

    /** Put the window where the user left it on these monitors. */
    place() {
        const {monitors, primaryIndex} = Main.layoutManager;
        if (!monitors.length || this._drag)
            return;
        const saved = this._place?.setup === this._setup ? this._place.at : this._status?.places?.[this._setup];
        const [index, center, edge, below] = saved?.length === 4 && monitors[saved[0]] ? saved : [primaryIndex, null, GAP, 0];
        const area = Main.layoutManager.getWorkAreaForMonitor(index);
        const unit = St.ThemeContext.get_for_stage(global.stage).scale_factor;
        // Larger letters need more room, but not in full proportion.
        const letters = 1 + 0.6 * (this._text.get_double('text-scaling-factor') - 1);
        const gap = GAP * unit, width = Math.round(Math.min(area.width - 2 * gap, WIDTH * unit * letters));
        const x = Math.max(gap, Math.min(area.width - width - gap, (center ?? area.width / 2) - width / 2));
        const near = Math.max(gap, Math.min(area.height / 2, edge));
        this.surface.y_align = below ? END : START;
        this.frame.set_position(Math.round(area.x + x), Math.round(area.y + (below ? gap : near)));
        this.frame.set_size(width, Math.round(area.height - near - gap));
        this._messageScroll.limit = this._questionScroll.limit = Math.round(this.frame.height * 0.32);
        this._stepsScroll.limit = Math.round(Math.min(230 * unit * letters, this.frame.height * 0.3));
        this._fit();
        this._clearMessages();
    }

    /**
     * The window can be dragged everywhere except at its buttons and in the open field.
     *
     * The pointer is asked instead of grabbed. A grab would take the keyboard from the app
     * Buddy is typing into, and without one a quick movement leaves the small window
     * before Clutter.PanGesture has recognised it.
     */
    _dragEvent(event) {
        const kind = event.type(), {BUTTON_PRESS} = Clutter.EventType;
        if (kind !== BUTTON_PRESS || event.get_button() !== Clutter.BUTTON_PRIMARY || this._press ||
            !this._holds(global.stage.get_event_actor(event)))
            return Clutter.EVENT_PROPAGATE;
        this._press = {pointer: event.get_coords(), window: this._origin()};
        this._cancel('_pull');
        this._pull = GLib.timeout_add(GLib.PRIORITY_DEFAULT, 8, () => {
            const [x, y, state] = global.get_pointer();
            if (state & Clutter.ModifierType.BUTTON1_MASK) {
                this._dragMove([x, y]);
                return GLib.SOURCE_CONTINUE;
            }
            this._pull = this._press = null;
            this._dragEnd();
            return GLib.SOURCE_REMOVE;
        });
        return Clutter.EVENT_PROPAGATE;
    }

    _holds(actor) {
        for (let part = actor; part && part !== this.surface; part = part.get_parent()) {
            if (part instanceof St.Button || part instanceof St.ScrollBar || (part === this._entry && this._typing))
                return false;
        }
        return true;
    }

    _dragMove([px, py]) {
        const {pointer, window} = this._press, dx = px - pointer[0], dy = py - pointer[1];
        if (!this._drag) {
            if (Math.hypot(dx, dy) < St.Settings.get().drag_threshold)
                return;
            this._drag = {};
            this.frame.remove_all_transitions();
            this.frame.opacity = 255;
            toggleClass(this.surface, 'buddy-dragged', true);
        }
        const index = Main.layoutManager.monitors.findIndex(m =>
            px >= m.x && px < m.x + m.width && py >= m.y && py < m.y + m.height);
        const area = Main.layoutManager.getWorkAreaForMonitor(index < 0 ? Main.layoutManager.primaryIndex : index);
        const {width, height} = sizeOf(this.surface), inside = (v, low, high) => Math.max(low, Math.min(high, v));
        const x = inside(window[0] + dx, area.x, area.x + area.width - width);
        const y = inside(window[1] + dy, area.y, area.y + area.height - height);
        const [fx, fy] = this._origin();
        this.frame.set_translation(x - fx, y - fy, 0);
        Object.assign(this._drag, {area, index: index < 0 ? Main.layoutManager.primaryIndex : index, at: [x, y]});
        this._watch();
    }

    /** Where the window would be without the drag. */
    _origin() {
        const {x, y, height} = this.frame;
        return [x, this.surface.y_align === END ? y + height - sizeOf(this.surface).height : y];
    }

    _dragEnd() {
        const drag = this._drag;
        this._drag = null;
        toggleClass(this.surface, 'buddy-dragged', false);
        if (!drag?.at)
            return;
        const {area, index, at: [x, y]} = drag, {width, height} = sizeOf(this.surface);
        // In the lower half it grows upwards.
        const below = y + height / 2 > area.y + area.height / 2;
        const edge = below ? area.y + area.height - y - height : y - area.y;
        const at = [index, x + width / 2 - area.x, edge, below ? 1 : 0].map(Math.round);
        this._place = {setup: this._setup, at};
        this._call('Remember', this._setup, at);
        this.place();
        const [fx, fy] = this._origin();
        this.frame.set_translation(x - fx, y - fy, 0);
        this.frame.ease({translation_x: 0, translation_y: 0, duration: FADE, mode: OUT});
        this._watch();
    }

    // Covered area -------------------------------------------------------------
    /** The window now and the most that its running animations can add. */
    _rect() {
        const {width, height} = sizeOf(this.surface), [x, y] = this._origin();
        const {translation_x: dx, translation_y: dy} = this.frame;
        const more = this._sections.reduce((sum, section) => sum + Math.max(0, section.missing), 0);
        const [above, under] = this.surface.y_align === END ? [more, 0] : [0, more];
        // While it slides, both ends count. While it is dragged, only the place under the pointer.
        const rest = this._drag ? [dx, dy] : [0, 0];
        return [x + Math.min(dx, rest[0]), y - above + Math.min(dy, rest[1]),
            x + width + Math.max(dx, rest[0]), y + height + under + Math.max(dy, rest[1])];
    }

    /** Report the covered area early when it grows and late when it shrinks. */
    _watch() {
        this._look_around();
        this._ticker ??= GLib.timeout_add(GLib.PRIORITY_DEFAULT, 50, () => {
            if (this._look_around())
                return GLib.SOURCE_CONTINUE;
            this._ticker = null;
            return GLib.SOURCE_REMOVE;
        });
    }

    _look_around() {
        const now = GLib.get_monotonic_time() / 1000;
        if (this.frame.visible)
            this._trail.push([now, this._rect()]);
        this._trail = this._trail.filter(([at]) => now - at < LINGER);
        const rects = this._trail.map(([, rect]) => rect);
        const union = rects.length ? [0, 1, 2, 3].map(i => Math[i < 2 ? 'min' : 'max'](...rects.map(r => r[i]))) : null;
        // One pixel more on each side for the border.
        const area = union ? [union[0] - 1, union[1] - 1, union[2] - union[0] + 2, union[3] - union[1] + 2].map(Math.round) : [];
        if (`${area}` !== this._reported) {
            this._reported = `${area}`;
            this._call('Cover', area);
        }
        return rects.length > 0 && (this._drag || rects.some(rect => `${rect}` !== `${rects[0]}`) || rects.length < LINGER / 50 - 1);
    }

    /** The covered area, also before the window is shown. */
    get area() {
        const {x, y, width} = this.frame, height = this.surface.get_preferred_height(width)[1];
        return [x, this.surface.y_align === END ? y + this.frame.height - height : y, width, height].map(Math.round);
    }

    /** The app is new and knows nothing yet. */
    forget() {
        this._reported = null;
        if (this._shown)
            this._watch();
    }

    // Keyboard -----------------------------------------------------------------
    _enter() {
        if (this._typing)
            return;
        this._writing = true;
        if (this._status?.hands) {
            this._wanted = true;
            this._later('_patience', 6, () => {
                this._wanted = false;
                this._refresh();
            });
            this._refresh();
            return;
        }
        this._wanted = false;
        this._cancel('_patience');
        this._previous = global.display.focus_window;
        this._entry.grab_key_focus();
        this._refresh();
    }

    /** Give the keyboard back to the window that had it. */
    _leave() {
        this._wanted = false;
        if (!this._typing)
            return;
        global.stage.set_key_focus(null);
        // Reached with Ctrl+Alt+Tab there is no such window, so take the last one in use.
        const window = this._previous ??
            global.display.get_tab_list(Meta.TabList.NORMAL, global.workspace_manager.get_active_workspace())[0];
        this._previous = null;
        if (window?.get_compositor_private() && global.display.focus_window !== window)
            window.focus(global.get_current_time());
    }

    _focusMoved() {
        const actor = global.stage.get_key_focus(), typing = Boolean(actor && this.surface.contains(actor));
        if (typing === this._typing)
            return;
        if (typing && this._status?.hands) {
            // Buddy itself came here with its keys.
            GLib.idle_add(GLib.PRIORITY_HIGH, () => {
                if (this.frame && this._status?.hands)
                    this._leave();
                return GLib.SOURCE_REMOVE;
            });
        }
        this._typing = typing;
        this._entry.reactive = this._entry.clutter_text.reactive = typing;
        this._call('Typing', typing);
        if (typing)
            this._rest();
        else
            this._cancel('_idle');
        this._refresh();
    }

    _rest() {
        if (this._typing)
            this._later('_idle', FORGOTTEN, () => this._leave());
    }

    _write() {
        if (!this._field.open) {
            this._writing = true;
            this._refresh();
        } else if (!this._typing && !this._entry.text && this._writing) {
            this._writing = false;
            this._refresh();
            return;
        }
        this._enter();
    }

    _submit() {
        const text = this._entry.text.trim();
        if (!text)
            return;
        this._call('Say', text);
        this._entry.text = '';
        this._writing = false;
        this._leave();
        this._refresh();
    }

    // Content ------------------------------------------------------------------
    update(status) {
        this._status = status;
        const live = status.state === 'live';
        if (!live) {
            this._leave();
            this._writing = false;
            if (status.state === 'idle') {
                this._closed.clear();
                this._entry.text = '';
            }
        }
        if (status.hands && this._typing) {
            // It started in the same moment. Its keys must not end up in the field.
            this._leave();
            this._wanted = true;
        } else if (!status.hands && this._wanted) {
            this._enter();
        }
        const back = status.notice?.back;
        if (back && status.notice.id !== this._returned) {
            this._returned = status.notice.id;
            if (!this._entry.text) {
                this._entry.text = back;
                this._writing = true;
            }
        }
        const saved = status.places?.[this._setup];
        if (saved && !this._drag && this._place?.setup !== this._setup) {
            this._place = {setup: this._setup, at: saved};
            this.place();
        }
        this._show(status.state !== 'idle' && status.overlay);
        this._refresh();
        if (live && !this._seconds) {
            this._seconds = GLib.timeout_add_seconds(GLib.PRIORITY_DEFAULT, 1, () => {
                this._tick();
                return GLib.SOURCE_CONTINUE;
            });
        } else if (!live) {
            this._cancel('_seconds');
        }
    }

    hide() {
        this._leave();
        this._cancel('_seconds');
        this._status = null;
        this._show(false);
    }

    level(value) {
        if (this._shown)
            this.orb.setLevel(value);
    }

    _expand(on) {
        this._expanded = on;
        this._refresh();
    }

    _dismiss(key) {
        this._closed.add(key);
        this._refresh();
    }

    _refresh() {
        const status = this._status;
        if (!status || !this.frame)
            return;
        const {text: words, question, notice} = status, live = status.state === 'live';
        this.orb.setMood(live ? status.mood : 'starting');
        for (const mood of ['listening', 'acting', 'asking', 'muted'])
            toggleClass(this.surface, `buddy-${mood}`, live && status.mood === mood);
        put(this._words, live ? this._newest(status.words) || words.ready : words[status.state] || '');

        const noticeKey = notice && `${notice.kind}${notice.id}`;
        if (!notice)
            this._closed.delete('silent0');
        const showNotice = live && notice && !this._closed.has(noticeKey) && (status.messages || notice.kind === 'refused');
        const messageKey = `answer ${status.answer}`;
        // The open list already ends with the same answer.
        const showMessage = live && status.answer && status.messages && !this._expanded && !this._closed.has(messageKey);
        const [line, icon] = !live ? [status.stage, null]
            : this._wanted ? [words.soon, 'content-loading-symbolic']
            : this._typing ? [words.waits, 'media-playback-pause-symbolic']
            : status.muted ? [words.muted, 'microphone-disabled-symbolic']
            : status.answer && !status.messages ? [status.answer, null]
            : [status.action || (status.words ? '' : words.first), this._icon(status)];
        put(this._doing, line || '');
        this._doing.visible = Boolean(line);
        this._doingIcon.visible = Boolean(icon);
        if (icon)
            this._doingIcon.icon_name = icon;

        if (showNotice) {
            this._noticeKey = noticeKey;
            this._noticeIcon.icon_name = {silent: 'microphone-disabled-symbolic', refused: 'edit-undo-symbolic'}[notice.kind] ?? 'dialog-warning-symbolic';
            put(this._noticeTitle, notice.title);
            this._noticeTitle.visible = Boolean(notice.title);
            put(this._noticeText, notice.text);
        }
        if (showMessage) {
            this._messageKey = messageKey;
            put(this._messageText, status.answer);
        }
        if (!status.soon)
            this._closed.delete('soon');
        else if (!this._longer.get_n_children())
            this._offer(status.more);
        if (live && question) {
            put(this._questionText, question.text);
            this._answers.visible = Boolean(question.lock);
        }
        if (this._expanded)
            this._fill(status.steps ?? []);
        this._entry.hint_text = question ? words.answer : words.hint;

        const names = [[this._more, words.steps], [this._keys, words.type], [this._mute, status.muted ? words.unmute : words.mute],
            [this._stop, words.stop], [this._send, words.send], [this._entry, words.type], [this._noticeClose, words.close],
            [this._messageClose, words.close], [this._endsClose, words.close], [this._yes, words.yes], [this._no, words.no]];
        names.forEach(([widget, name]) => { widget.accessible_name = name; });
        this._yes.label = words.yes;
        this._no.label = words.no;
        this._mute.child.icon_name = status.muted ? 'microphone-disabled-symbolic' : 'audio-input-microphone-symbolic';
        toggleClass(this._mute, 'buddy-on', status.muted);
        const steps = live && Boolean(status.steps?.some(step => step.kind !== 'user'));
        this._arrow.icon_name = this._expanded ? 'pan-up-symbolic' : 'pan-down-symbolic';
        this._arrow.visible = this._more.reactive = this._more.can_focus = steps;
        this._more.visible = live || Boolean(line);
        [this._keys, this._mute].forEach(widget => { widget.visible = live; });

        this._open = [showNotice, live && status.soon && !this._closed.has('soon'), showMessage, live && question, steps && this._expanded,
            live && (this._writing || this._typing || question || this._entry.text)].map(Boolean);
        toggleClass(this._keys, 'buddy-on', this._writing);
        this._tick();
        this._fit();
    }

    /** The end of a long sentence, from the start of a word. */
    _newest(text) {
        const {width} = sizeOf(this._words);
        // Measured with a label, because Clutter.Text.get_font_description() crashes the Shell.
        const fits = part => {
            this._ruler.text = part;
            return this._ruler.get_preferred_width(-1)[1] <= width;
        };
        if (!text || width < 50 || fits(text))
            return text;
        const words = text.split(' ');
        let low = 1, high = words.length - 1;
        while (low < high) {
            const middle = (low + high) >> 1;
            if (fits(`… ${words.slice(middle).join(' ')}`))
                high = middle;
            else
                low = middle + 1;
        }
        return `… ${words.slice(low).join(' ')}`;
    }

    _icon(status) {
        const last = status.steps?.findLast(step => step.kind === 'act');
        return status.action ? last?.icon || 'input-mouse-symbolic' : null;
    }

    _fill(steps) {
        const key = JSON.stringify(steps);
        if (key === this._listed)
            return;
        this._listed = key;
        this._list.destroy_all_children();
        for (const step of steps) {
            const icon = {user: 'audio-input-microphone-symbolic', buddy: 'chat-message-new-symbolic'}[step.kind] ?? step.icon;
            const text = label('buddy-step-text', {x_expand: true}, true);
            text.text = step.text;
            const row = box(`buddy-step buddy-step-${step.kind}`, [
                under(new St.Icon({icon_name: icon || 'input-mouse-symbolic', style_class: 'buddy-step-icon', y_align: START})), text,
            ]);
            const who = {user: this._status.text.you, buddy: this._status.text.buddy}[step.kind];
            text.accessible_name = who ? `${who}: ${step.text}` : step.text;
            if (step.outcome) {
                row.add_style_class_name('buddy-step-off');
                row.add_child(label('buddy-step-outcome', {text: step.outcome}));
            }
            this._list.add_child(row);
        }
        // The newest step stays in sight.
        const edge = this._stepsScroll.vadjustment;
        GLib.idle_add(GLib.PRIORITY_DEFAULT_IDLE, () => {
            if (this.frame)
                edge.value = edge.upper;
            return GLib.SOURCE_REMOVE;
        });
    }

    _tick() {
        const status = this._status;
        if (status?.state !== 'live' || !status.began) {
            this._clock.visible = false;
            return;
        }
        const passed = Math.max(0, Math.floor(GLib.get_real_time() / 1e6) - status.began);
        const left = status.limit ? status.limit - passed : Infinity;
        const show = seconds => `${Math.floor(seconds / 60)}:${String(seconds % 60).padStart(2, '0')}`;
        put(this._ends, status.text.ends.replace('{time}', show(Math.max(0, left))));
        put(this._clock, status.soon ? status.text.left.replace('{time}', show(Math.max(0, left))) : show(passed));
        this._clock.visible = true;
        toggleClass(this._clock, 'buddy-soon', status.soon);
    }

    /** One button for each length by which the session can go on. */
    _offer(more) {
        for (const [seconds, text] of more) {
            const button = new St.Button({style_class: 'buddy-answer buddy-longer', can_focus: true, x_expand: true, label: text});
            button.connect('clicked', () => this._call('Extend', seconds));
            this._longer.add_child(button);
        }
    }

    /** Let every section move to the size of its content. */
    _fit() {
        if (!this._open || !this.frame?.visible)
            return;
        const inner = this.surface.get_theme_node().adjust_for_width(this.frame.width);
        this._sections.forEach((section, i) => section.show_as(this._open[i], inner));
        this._watch();
    }

    /**
     * GNOME shows its messages at the top centre too. Behind this window they could not be
     * read, and with the pointer there they would take the keyboard from the app in use.
     */
    _clearMessages() {
        const tray = Main.messageTray;
        if (!this._shown) {
            if (this._messages !== undefined && tray.bannerAlignment === this._moved)
                tray.bannerAlignment = this._messages;
            this._messages = undefined;
            return;
        }
        this._messages ??= tray.bannerAlignment;
        const {x, width} = Main.layoutManager.primaryMonitor ?? global.stage;
        const right = this.frame.x + this.frame.width / 2 > x + width * 0.6;
        tray.bannerAlignment = this._moved = right ? START : END;
    }

    _show(on) {
        if (this._shown === on)
            return;
        this._shown = on;
        this._clearMessages();
        const {frame} = this, away = this.surface.y_align === END ? 20 : -20;
        frame.remove_all_transitions();
        if (on && !frame.visible)
            frame.set_translation(0, away, 0);
        frame.visible = true;
        this._watch();
        // It only fades when it goes, so it never leaves the area it has reported.
        frame.ease({
            opacity: on ? 255 : 0, translation_x: 0, translation_y: 0, duration: on ? 260 : FADE, mode: OUT,
            onComplete: () => {
                frame.visible = on;
                if (!on) {
                    this._sections.forEach(section => section.show_as(false, 0));
                    this._expanded = false;
                }
            },
        });
    }

    // Timers -------------------------------------------------------------------
    _later(name, seconds, action) {
        this._cancel(name);
        this[name] = GLib.timeout_add_seconds(GLib.PRIORITY_DEFAULT, seconds, () => {
            this[name] = null;
            action();
            return GLib.SOURCE_REMOVE;
        });
    }

    _cancel(name) {
        if (this[name])
            GLib.source_remove(this[name]);
        this[name] = null;
    }
}
