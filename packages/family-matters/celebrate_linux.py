"""Single-window RGBA transparent cascade overlay for Linux (X11 composited & Wayland via GTK3).

Run via system python3 when PyGObject (python3-gi) + Cairo are installed and the display is composited.
Exits non-zero cleanly if GTK3 or RGBA compositing is unavailable so celebrate.py falls back to Tk.

Usage:
    python3 celebrate_linux.py <gif_path_or_empty> <title> <box_w> <box_h> <count> <close_after_sec>
"""
import math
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


def rounded_rect(cr, x, y, w, h, r):
    cr.new_sub_path()
    cr.arc(x + w - r, y + r, r, -math.pi / 2, 0)
    cr.arc(x + w - r, y + h - r, r, 0, math.pi / 2)
    cr.arc(x + r, y + h - r, r, math.pi / 2, math.pi)
    cr.arc(x + r, y + r, r, math.pi, 3 * math.pi / 2)
    cr.close_path()


class CascadeOverlay(Gtk.Window):
    def __init__(self, gif_path, title, box_w, box_h, count, close_after):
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
        self.move(geo.x, geo.y)
        self.set_default_size(geo.width, geo.height)
        self.resize(geo.width, geo.height)

        self.title_text = title
        self.count = max(1, min(40, count))
        self.visible_tiles = 1
        self.title_h = 26
        self.anim = None
        self.anim_iter = None
        self.frame_pb = None
        self.scale = 1.0

        if gif_path and os.path.exists(gif_path):
            try:
                self.anim = GdkPixbuf.PixbufAnimation.new_from_file(gif_path)
                self.anim_iter = self.anim.get_iter(None)
                pb = self.anim_iter.get_pixbuf()
                ow, oh = pb.get_width(), pb.get_height()
                self.scale = min(1.0, box_w / max(1, ow), box_h / max(1, oh))
                self.content_w = max(1, int(round(ow * self.scale)))
                self.content_h = max(1, int(round(oh * self.scale)))
                self._refresh_frame()
            except Exception:
                self.anim = None

        if not self.anim:
            self.content_w, self.content_h = 360, 200

        self.tile_w = max(self.content_w, 180)
        self.tile_h = self.content_h + self.title_h
        self.dx = 28 if self.count > 1 else 0
        self.dy = 22 if self.count > 1 else 0
        self.x0 = max(12, (geo.width - self.tile_w - self.dx * (self.count - 1)) // 2)
        self.y0 = (max(12, (geo.height - self.tile_h - self.dy * (self.count - 1)) // 2)
                   if self.count > 1 else max(40, geo.height // 5))

        self.add_events(Gdk.EventMask.BUTTON_PRESS_MASK | Gdk.EventMask.KEY_PRESS_MASK)
        self.connect("draw", self.on_draw)
        self.connect("button-press-event", self.on_click)
        self.connect("key-press-event", self.on_key)
        self.connect("destroy", Gtk.main_quit)

        if self.count > 1:
            GLib.timeout_add(60, self._step_cascade)
        if self.anim and self.anim_iter and not self.anim.is_static_image():
            delay = max(20, self.anim_iter.get_delay_time())
            GLib.timeout_add(delay, self._step_gif)
        if close_after > 0:
            GLib.timeout_add(int(close_after * 1000), self.dismiss)

    def _refresh_frame(self):
        pb = self.anim_iter.get_pixbuf()
        if self.scale < 0.999:
            pb = pb.scale_simple(self.content_w, self.content_h, GdkPixbuf.InterpType.BILINEAR)
        self.frame_pb = pb

    def _step_cascade(self):
        if self.visible_tiles < self.count:
            self.visible_tiles += 1
            self.queue_draw()
            return True
        return False

    def _step_gif(self):
        if not self.anim_iter:
            return False
        self.anim_iter.advance(None)
        self._refresh_frame()
        self.queue_draw()
        delay = max(20, self.anim_iter.get_delay_time())
        GLib.timeout_add(delay, self._step_gif)
        return False

    def dismiss(self, *_args):
        self.destroy()
        return False

    def on_click(self, _widget, event):
        # Single close escape hatch: clicking any tile dismisses the entire cascade at once.
        for i in range(self.visible_tiles - 1, -1, -1):
            tx = self.x0 + self.dx * i
            ty = self.y0 + self.dy * i
            if tx <= event.x <= tx + self.tile_w and ty <= event.y <= ty + self.tile_h:
                self.dismiss()
                return True
        return False

    def on_key(self, _widget, event):
        if event.keyval in (Gdk.KEY_Escape, Gdk.KEY_Return, Gdk.KEY_space):
            self.dismiss()
            return True
        return False

    def on_draw(self, _widget, cr):
        cr.set_operator(cairo.OPERATOR_SOURCE)
        cr.set_source_rgba(0, 0, 0, 0)
        cr.paint()
        cr.set_operator(cairo.OPERATOR_OVER)

        r = 10
        for i in range(self.visible_tiles):
            x = self.x0 + self.dx * i
            y = self.y0 + self.dy * i
            w, h = self.tile_w, self.tile_h
            active = (i == self.visible_tiles - 1)

            # Soft drop shadow
            for spread, alpha in ((10, 0.08), (5, 0.14), (2, 0.20)):
                rounded_rect(cr, x - spread + 2, y - spread + 5, w + spread * 2, h + spread * 2, r + spread / 2)
                cr.set_source_rgba(0, 0, 0, alpha * (1.3 if active else 0.8))
                cr.fill()

            # Window body clipped to rounded rect
            cr.save()
            rounded_rect(cr, x, y, w, h, r)
            cr.clip()

            if self.frame_pb is not None:
                cr.set_source_rgb(0, 0, 0)
            else:
                cr.set_source_rgb(0.122, 0.165, 0.267)
            cr.rectangle(x, y, w, h)
            cr.fill()

            # Title bar
            v = 0.18 if active else 0.14
            cr.set_source_rgba(v, v, v, 0.98)
            cr.rectangle(x, y, w, self.title_h)
            cr.fill()

            # Window controls
            dots = ((1.0, 0.373, 0.341), (0.996, 0.737, 0.180), (0.157, 0.784, 0.251)) if active else ((0.34, 0.34, 0.34),) * 3
            for idx, col in enumerate(dots):
                cr.set_source_rgb(*col)
                cr.arc(x + 15 + idx * 18, y + self.title_h / 2, 5.5, 0, 2 * math.pi)
                cr.fill()

            # Title text
            cr.select_font_face("Sans", cairo.FONT_SLANT_NORMAL, cairo.FONT_WEIGHT_BOLD)
            cr.set_font_size(12)
            ext = cr.text_extents(self.title_text)
            tv = 0.92 if active else 0.58
            cr.set_source_rgb(tv, tv, tv)
            cr.move_to(x + max(64, (w - ext.width) / 2), y + 17)
            cr.show_text(self.title_text)

            # Content
            if self.frame_pb is not None:
                Gdk.cairo_set_source_pixbuf(cr, self.frame_pb, x + (w - self.content_w) / 2, y + self.title_h)
                cr.paint()
            else:
                cr.select_font_face("Georgia", cairo.FONT_SLANT_ITALIC, cairo.FONT_WEIGHT_BOLD)
                cr.set_font_size(26)
                ext = cr.text_extents(self.title_text)
                cr.set_source_rgb(0.965, 0.769, 0.282)
                cr.move_to(x + (w - ext.width) / 2, y + self.title_h + (h - self.title_h + ext.height) / 2)
                cr.show_text(self.title_text)

            cr.restore()

            # Border hairline
            rounded_rect(cr, x + 0.5, y + 0.5, w - 1, h - 1, r)
            cr.set_source_rgba(1, 1, 1, 0.22 if active else 0.12)
            cr.set_line_width(1.0)
            cr.stroke()
        return False


def main():
    a = sys.argv[1:]
    gif_path = a[0] if len(a) > 0 else ""
    title = a[1] if len(a) > 1 else "Celery Man"
    box_w = float(a[2]) if len(a) > 2 else 240.0
    box_h = float(a[3]) if len(a) > 3 else 360.0
    count = int(a[4]) if len(a) > 4 else 1
    close_after = float(a[5]) if len(a) > 5 else 0.0
    win = CascadeOverlay(gif_path, title, box_w, box_h, count, close_after)
    win.show_all()
    Gtk.main()


if __name__ == "__main__":
    main()
