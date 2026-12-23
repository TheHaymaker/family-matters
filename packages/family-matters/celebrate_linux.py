"""Single-window RGBA transparent Cinco Identity Generator 2.5 overlay for Linux (GTK3).

Faithful to the Tim & Eric "Celery Man" sketch: Windows 3.1 / Cinco 2.5 retro gray beveled chrome,
scattered multi-window collage mixing all cached GIF clips, subtle CRT scanlines, "Paul's COMPUTER"
terminal box, interactive "Kick up the 4d3d3d3" button, and single-click / Escape dismissal.

Exits non-zero cleanly if GTK3 or RGBA compositing is unavailable so celebrate.py falls back to Tk.

Usage:
    python3 celebrate_linux.py <gifs_us_sep> <title> <box_w> <box_h> <count> <close_after_sec> [message]
"""
import os
import sys

try:
    import gi
    gi.require_version("Gtk", "3.0")
    gi.require_version("Gdk", "3.0")
    gi.require_version("GdkPixbuf", "2.0")
    from gi.repository import Gdk, GdkPixbuf, GLib, Gtk
    import cairo
except Exception:
    sys.exit(2)

SCATTER_SLOTS = [
    (0.50, 0.28, False), (0.71, 0.48, True),  (0.30, 0.50, True),  (0.18, 0.42, True),
    (0.82, 0.38, True),  (0.45, 0.52, False), (0.28, 0.24, False), (0.72, 0.24, False),
    (0.58, 0.58, True),  (0.22, 0.64, False), (0.78, 0.64, False), (0.40, 0.22, True),
    (0.61, 0.28, True),  (0.34, 0.62, True),  (0.67, 0.60, True),  (0.50, 0.56, False),
    (0.20, 0.28, True),  (0.80, 0.50, True),  (0.38, 0.40, False), (0.62, 0.42, False),
]


def draw_bevel(cr, x, y, w, h):
    cr.set_line_width(1.0)
    cr.set_source_rgb(1, 1, 1)
    cr.move_to(x + 1.5, y + h - 1.5)
    cr.line_to(x + 1.5, y + 1.5)
    cr.line_to(x + w - 1.5, y + 1.5)
    cr.stroke()
    cr.set_source_rgb(0.533, 0.533, 0.533)
    cr.move_to(x + w - 1.5, y + 1.5)
    cr.line_to(x + w - 1.5, y + h - 1.5)
    cr.line_to(x + 1.5, y + h - 1.5)
    cr.stroke()


def draw_cinco_chrome(cr, x, y, w, h, title, active=True):
    title_h = 22
    bezel = 3
    # Drop shadow
    cr.set_source_rgba(0, 0, 0, 0.30 if active else 0.18)
    cr.rectangle(x + 3, y + 4, w, h)
    cr.fill()
    # Gray body + black outline + 3D bevel
    cr.set_source_rgb(0.8, 0.8, 0.8)
    cr.rectangle(x, y, w, h)
    cr.fill()
    cr.set_source_rgb(0, 0, 0)
    cr.set_line_width(1.0)
    cr.rectangle(x + 0.5, y + 0.5, w - 1, h - 1)
    cr.stroke()
    draw_bevel(cr, x, y, w, h)

    # Title bar
    bar_v = 1.0 if active else 0.8
    cr.set_source_rgb(bar_v, bar_v, bar_v)
    cr.rectangle(x + 1, y + 1, w - 2, title_h)
    cr.fill()
    cr.set_source_rgb(0, 0, 0)
    cr.move_to(x + 1, y + title_h + 0.5)
    cr.line_to(x + w - 1, y + title_h + 0.5)
    cr.stroke()

    # Left minimize bar button
    cr.set_source_rgb(0, 0, 0)
    cr.rectangle(x + 7, y + 11, 12, 2)
    cr.fill()
    cr.set_source_rgb(0.533, 0.533, 0.533)
    cr.move_to(x + 24.5, y + 1)
    cr.line_to(x + 24.5, y + title_h)
    cr.stroke()

    # Right ▼ and ▲ buttons
    for bx, glyph in ((x + w - 45, "▼"), (x + w - 23, "▲")):
        cr.set_source_rgb(0.533, 0.533, 0.533)
        cr.move_to(bx + 0.5, y + 1)
        cr.line_to(bx + 0.5, y + title_h)
        cr.stroke()
        cr.set_source_rgb(0, 0, 0)
        cr.select_font_face("Sans", cairo.FONT_SLANT_NORMAL, cairo.FONT_WEIGHT_NORMAL)
        cr.set_font_size(9)
        cr.move_to(bx + 6, y + 15)
        cr.show_text(glyph)

    # Title text
    cr.select_font_face("Sans", cairo.FONT_SLANT_NORMAL, cairo.FONT_WEIGHT_NORMAL)
    cr.set_font_size(12)
    tv = 0.0 if active else 0.4
    cr.set_source_rgb(tv, tv, tv)
    cr.move_to(x + 31, y + 16)
    cr.show_text(title)

    # Return inner content rect
    cx, cy = x + 1 + bezel, y + 1 + title_h + bezel
    cw, ch = w - 2 - bezel * 2, h - 2 - title_h - bezel * 2
    cr.set_source_rgb(0.4, 0.4, 0.4)
    cr.rectangle(cx + 0.5, cy + 0.5, cw - 1, ch - 1)
    cr.stroke()
    return cx + 1, cy + 1, cw - 2, ch - 2


class ClipPlayer:
    def __init__(self, path):
        self.anim = GdkPixbuf.PixbufAnimation.new_from_file(path)
        self.it = self.anim.get_iter(None)
        self.pb = self.it.get_pixbuf()

    def advance(self):
        self.it.advance(None)
        self.pb = self.it.get_pixbuf()
        return max(30, self.it.get_delay_time())


class CascadeOverlay(Gtk.Window):
    def __init__(self, gif_paths, title, box_w, box_h, count, close_after, message):
        super().__init__(type=Gtk.WindowType.TOPLEVEL)
        screen = self.get_screen()
        visual = screen.get_rgba_visual() if screen else None
        if not visual or not screen.is_composited():
            sys.exit(3)

        self.set_visual(visual)
        self.set_app_paintable(True)
        self.set_decorated(False)
        self.set_keep_above(True)
        self.set_skip_taskbar_hint(True)
        self.set_skip_pager_hint(True)
        self.set_accept_focus(True)
        self.stick()

        display = Gdk.Display.get_default()
        monitor = display.get_primary_monitor() or display.get_monitor(0)
        geo = monitor.get_geometry()
        self.sw, self.sh = geo.width, geo.height
        self.move(geo.x, geo.y)
        self.set_default_size(self.sw, self.sh)
        self.resize(self.sw, self.sh)

        self.title_text = title
        self.target_count = max(1, min(40, count))
        self.visible_tiles = 1
        self.message = message or "Yes, Paul."
        self.show_terminal = (self.target_count > 1) or bool(message)
        self.four_d_level = 0
        self.clips = []
        for p in gif_paths:
            if p and os.path.exists(p):
                try:
                    self.clips.append(ClipPlayer(p))
                except Exception:
                    pass

        self.term_rect = None
        self.four_d_rect = None
        self.dismiss_rect = None
        if self.show_terminal:
            tw = min(680, self.sw - 60)
            th = 104
            tx = (self.sw - tw) // 2
            ty = self.sh - th - 96
            self.term_rect = (tx, ty, tw, th)
            by = ty + th + 10
            b1w, b2w, gap, bh = 178, 132, 12, 34
            sx = (self.sw - (b1w + gap + b2w)) // 2
            self.four_d_rect = (sx, by, b1w, bh)
            self.dismiss_rect = (sx + b1w + gap, by, b2w, bh)

        self.add_events(Gdk.EventMask.BUTTON_PRESS_MASK | Gdk.EventMask.KEY_PRESS_MASK)
        self.connect("draw", self.on_draw)
        self.connect("button-press-event", self.on_click)
        self.connect("key-press-event", self.on_key)
        self.connect("destroy", Gtk.main_quit)

        if self.target_count > 1:
            GLib.timeout_add(70, self._step_cascade)
        for idx, clip in enumerate(self.clips):
            if not clip.anim.is_static_image():
                GLib.timeout_add(max(30, clip.it.get_delay_time()), self._step_clip, idx)
        if close_after > 0:
            GLib.timeout_add(int(close_after * 1000), self.dismiss)

    def _tile_rect(self, idx):
        cw_pad, ch_pad = 10, 32
        if self.target_count == 1 and not self.four_d_level:
            if self.clips:
                pb = self.clips[0].pb
                ow, oh = pb.get_width(), pb.get_height()
                s = min(1.0, 260 / max(1, ow), 360 / max(1, oh))
                w, h = max(180, int(ow * s)) + cw_pad, max(140, int(oh * s)) + ch_pad
            else:
                w, h = 360 + cw_pad, 200 + ch_pad
            return (self.sw - w) // 2, max(40, self.sh // 5), w, h

        usable_h = max(300, self.sh - 175)
        slot = SCATTER_SLOTS[idx % len(SCATTER_SLOTS)]
        ring = idx // len(SCATTER_SLOTS)
        w = (196 if slot[2] else 296) + cw_pad
        h = (286 if slot[2] else 210) + ch_pad
        jx = ((ring * 31 + idx * 7) % 45 - 22) * (1.4 if ring > 0 else 0.4)
        jy = ((ring * 23 + idx * 11) % 35 - 17) * (1.4 if ring > 0 else 0.4)
        x = int(min(max(14, slot[0] * self.sw - w / 2 + jx), max(14, self.sw - w - 14)))
        y = int(min(max(14, slot[1] * usable_h - h / 2 + jy), max(14, usable_h - h + 40)))
        return x, y, w, h

    def _step_cascade(self):
        if self.visible_tiles < self.target_count:
            self.visible_tiles += 1
            self.queue_draw()
            return True
        return False

    def _step_clip(self, idx):
        delay = self.clips[idx].advance()
        self.queue_draw()
        GLib.timeout_add(delay, self._step_clip, idx)
        return False

    def _kick_4d(self):
        self.four_d_level += 1
        self.message = "4d3d3d3 engaged." if self.four_d_level == 1 else f"4d3d3d3 MAXIMUM (x{self.four_d_level})."
        self.target_count = min(40, self.target_count + 8)
        GLib.timeout_add(55, self._step_cascade)
        self.queue_draw()

    def dismiss(self, *_args):
        self.destroy()
        return False

    @staticmethod
    def _in_rect(rect, px, py):
        return rect is not None and rect[0] <= px <= rect[0] + rect[2] and rect[1] <= py <= rect[1] + rect[3]

    def on_click(self, _widget, event):
        if self._in_rect(self.four_d_rect, event.x, event.y):
            self._kick_4d()
            return True
        if self._in_rect(self.dismiss_rect, event.x, event.y) or self._in_rect(self.term_rect, event.x, event.y):
            self.dismiss()
            return True
        for i in range(self.visible_tiles - 1, -1, -1):
            if self._in_rect(self._tile_rect(i), event.x, event.y):
                self.dismiss()
                return True
        return False

    def on_key(self, _widget, event):
        if event.keyval in (Gdk.KEY_Escape, Gdk.KEY_Return, Gdk.KEY_space):
            self.dismiss()
            return True
        return False

    def _draw_button(self, cr, rect, label):
        x, y, w, h = rect
        cr.set_source_rgba(0, 0, 0, 0.3)
        cr.rectangle(x + 2, y + 3, w, h)
        cr.fill()
        cr.set_source_rgb(0.8, 0.8, 0.8)
        cr.rectangle(x, y, w, h)
        cr.fill()
        cr.set_source_rgb(0, 0, 0)
        cr.set_line_width(1.0)
        cr.rectangle(x + 0.5, y + 0.5, w - 1, h - 1)
        cr.stroke()
        draw_bevel(cr, x, y, w, h)
        cr.select_font_face("Sans", cairo.FONT_SLANT_NORMAL, cairo.FONT_WEIGHT_BOLD)
        cr.set_font_size(12)
        ext = cr.text_extents(label)
        cr.set_source_rgb(0, 0, 0)
        cr.move_to(x + (w - ext.width) / 2, y + (h + ext.height) / 2 - 1)
        cr.show_text(label)

    def on_draw(self, _widget, cr):
        cr.set_operator(cairo.OPERATOR_SOURCE)
        cr.set_source_rgba(0, 0, 0, 0)
        cr.paint()
        cr.set_operator(cairo.OPERATOR_OVER)

        for i in range(self.visible_tiles):
            x, y, w, h = self._tile_rect(i)
            active = (i == self.visible_tiles - 1)
            ix, iy, iw, ih = draw_cinco_chrome(cr, x, y, w, h, self.title_text, active=active)
            cr.save()
            cr.rectangle(ix, iy, iw, ih)
            cr.clip()
            if self.clips:
                pb = self.clips[i % len(self.clips)].pb
                ow, oh = pb.get_width(), pb.get_height()
                s = max(iw / max(1, ow), ih / max(1, oh))
                dw, dh = max(1, int(round(ow * s))), max(1, int(round(oh * s)))
                scaled = pb.scale_simple(dw, dh, GdkPixbuf.InterpType.BILINEAR)
                Gdk.cairo_set_source_pixbuf(cr, scaled, ix + (iw - dw) // 2, iy + (ih - dh) // 2)
                cr.paint()
                # Subtle CRT scanlines
                cr.set_source_rgba(0, 0, 0, 0.14)
                for sy in range(int(iy), int(iy + ih), 3):
                    cr.rectangle(ix, sy, iw, 1)
                cr.fill()
            else:
                cr.set_source_rgb(0.122, 0.165, 0.267)
                cr.rectangle(ix, iy, iw, ih)
                cr.fill()
                cr.select_font_face("Georgia", cairo.FONT_SLANT_ITALIC, cairo.FONT_WEIGHT_BOLD)
                cr.set_font_size(24)
                ext = cr.text_extents(self.title_text)
                cr.set_source_rgb(0.965, 0.769, 0.282)
                cr.move_to(ix + (iw - ext.width) / 2, iy + (ih + ext.height) / 2)
                cr.show_text(self.title_text)
            cr.restore()

        if self.term_rect is not None:
            tx, ty, tw, th = self.term_rect
            ix, iy, iw, ih = draw_cinco_chrome(cr, tx, ty, tw, th, "Paul's COMPUTER", active=True)
            cr.set_source_rgb(0, 0, 0)
            cr.rectangle(ix, iy, iw, ih)
            cr.fill()
            cr.select_font_face("Monospace", cairo.FONT_SLANT_NORMAL, cairo.FONT_WEIGHT_NORMAL)
            cr.set_font_size(18)
            cr.set_source_rgb(1, 1, 1)
            cr.move_to(ix + 12, iy + 28)
            cr.show_text(self.message)
            if self.four_d_rect:
                self._draw_button(cr, self.four_d_rect, "Kick up the 4d3d3d3")
            if self.dismiss_rect:
                self._draw_button(cr, self.dismiss_rect, "Dismiss (Esc)")
        return False


def main():
    a = sys.argv[1:]
    raw = a[0] if len(a) > 0 else ""
    gif_paths = [p for p in raw.split("\x1f") if p] if raw else []
    title = a[1] if len(a) > 1 else "Celery Man"
    box_w = float(a[2]) if len(a) > 2 else 240.0
    box_h = float(a[3]) if len(a) > 3 else 360.0
    count = int(a[4]) if len(a) > 4 else 1
    close_after = float(a[5]) if len(a) > 5 else 0.0
    message = a[6] if len(a) > 6 else ""
    win = CascadeOverlay(gif_paths, title, box_w, box_h, count, close_after, message)
    win.show_all()
    Gtk.main()


if __name__ == "__main__":
    main()
