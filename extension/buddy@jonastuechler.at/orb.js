// The small ball that follows the voice. It draws nothing new while nobody speaks and
// nothing happens, so the floating window rests when the user does.
import Cairo from 'cairo';
import Clutter from 'gi://Clutter';
import GLib from 'gi://GLib';
import GObject from 'gi://GObject';
import St from 'gi://St';

const rgb = text => [1, 3, 5].map(i => parseInt(text.slice(i, i + 2), 16) / 255);
// The same colours as the ball in the app.
const MOODS = Object.fromEntries(Object.entries({
    starting: ['#101f5c', '#5b8cff', '#8f7bff', '#7fd4ff'],
    listening: ['#0b2a66', '#2f9bff', '#25e0d0', '#6f7bff'],
    acting: ['#2a1466', '#8b5cff', '#ff5fb0', '#4f8bff'],
    asking: ['#5a2a08', '#ffb020', '#ff7a45', '#ffd76a'],
    muted: ['#2b2f38', '#6b7280', '#8a93a3', '#565d6b'],
}).map(([mood, colors]) => [mood, colors.map(rgb)]));

export const Orb = GObject.registerClass(class BuddyOrb extends St.DrawingArea {
    _init() {
        super._init({style_class: 'buddy-orb', y_align: Clutter.ActorAlign.CENTER});
        this._mood = 'starting';
        this._colors = MOODS.starting.map(c => [...c]);
        this._level = this._target = this._phase = 0;
        this._ring = 1;
        this._last = 0;
        this._clock = new Clutter.Timeline({actor: this, duration: 1000, repeat_count: -1});
        this._clock.connect('new-frame', () => this._step());
        this.connect('destroy', () => this._clock.stop());
        this.connect('notify::mapped', () => this._wake());
    }

    setMood(mood) {
        if (mood === this._mood || !MOODS[mood])
            return;
        this._mood = mood;
        this._wake();
    }

    setLevel(level) {
        this._target = level;
        this._wake();
    }

    ripple() {
        this._ring = 0;
        this._wake();
    }

    _wake() {
        if (!this.mapped)
            this._clock.stop();
        else if (!this._clock.is_playing()) {
            this._last = 0;
            this._clock.start();
        }
    }

    _step() {
        const now = GLib.get_monotonic_time() / 1e6;
        // Thirty pictures per second are smooth enough for something this small.
        if (now - this._last < 0.03)
            return;
        const dt = this._last ? Math.min(0.06, now - this._last) : 0.03;
        this._last = now;
        const moving = St.Settings.get().enable_animations;
        const busy = this._mood === 'acting' || this._mood === 'starting';
        this._level += (this._target - this._level) * Math.min(1, dt * (this._target > this._level ? 18 : 7));
        if (moving)
            this._phase += dt * ((busy ? 2.2 : 0.7) + 2.2 * this._level);
        this._ring = moving ? Math.min(1, this._ring + dt / 0.45) : 1;
        let apart = 0;
        this._colors.forEach((color, i) => color.forEach((value, k) => {
            const wanted = MOODS[this._mood][i][k];
            color[k] += (wanted - value) * (moving ? Math.min(1, dt * 7) : 1);
            apart = Math.max(apart, Math.abs(wanted - color[k]));
        }));
        this.queue_repaint();
        if (this._target < 0.02 && this._level < 0.02 && apart < 0.01 && this._ring === 1 && !(busy && moving))
            this._clock.stop();
    }

    vfunc_repaint() {
        const cr = this.get_context(), [width, height] = this.get_surface_size();
        const x = width / 2, y = height / 2, size = Math.min(width, height) / 2, level = this._level;
        const [base, ...tints] = this._colors, radius = size * (0.62 + 0.1 * level);
        const spot = (px, py, r, color, alpha, soft = 0) => {
            const paint = new Cairo.RadialGradient(px, py, r * soft, px, py, r);
            paint.addColorStopRGBA(0, ...color, alpha);
            paint.addColorStopRGBA(1, ...color, 0);
            cr.setSource(paint);
            cr.paint();
        };
        // The halo carries the loudness.
        spot(x, y, radius + (size - radius) * (0.45 + 0.55 * Math.min(1, level * 1.3)), tints[0], 0.3 + 0.55 * level, 0.6);
        if (this._ring < 1) {
            cr.setSourceRGBA(...tints[1], 0.9 * (1 - this._ring));
            cr.setLineWidth(size * 0.07);
            cr.arc(x, y, radius + (size * 0.96 - radius) * this._ring, 0, 2 * Math.PI);
            cr.stroke();
        }
        cr.save();
        cr.arc(x, y, radius, 0, 2 * Math.PI);
        cr.clip();
        cr.setSourceRGBA(...base, 1);
        cr.paint();
        tints.forEach((tint, i) => {
            const angle = this._phase * (0.9 + 0.35 * i) + i * 2.1;
            spot(x + Math.cos(angle) * radius * 0.5, y + Math.sin(angle * 1.15) * radius * 0.5,
                radius * ([1.25, 1.05, 0.9][i] + 0.25 * level), tint, 0.95, 0.15);
        });
        spot(x - radius * 0.3, y - radius * 0.48, radius * 0.55, [1, 1, 1], 0.5);
        cr.restore();
        cr.setSourceRGBA(1, 1, 1, 0.22);
        cr.setLineWidth(Math.max(1, size * 0.04));
        cr.arc(x, y, radius - size * 0.02, 0, 2 * Math.PI);
        cr.stroke();
        cr.$dispose();
    }
});
