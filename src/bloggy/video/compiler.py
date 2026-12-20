"""Constrained storyboard → Manim scene compiler.

Only this fixed template generates Python. Model output is treated as data
(strings, numbers, lists) and embedded as literals, never executed as code.

The visual language follows the ML Explained / 3Blue1Brown Manim style:
pure black, Latin Modern + Computer Modern (LaTeX) type, Manim's palette with
colour carrying meaning, plain square-cornered outlines, axis labels placed
strictly past arrow tips with overlap checking, live graphs/number lines/quizzes,
and external ``.srt`` captions (never burned into the video).
"""

from __future__ import annotations

from dataclasses import dataclass
from string import Template
from typing import Any

from bloggy.video.storyboard import normalize_storyboard, total_duration


@dataclass(frozen=True)
class CompiledStoryboard:
    source: str
    spec: dict[str, Any]
    scene_count: int
    duration_s: float


SCENE_TEMPLATE = Template(
    '''import math
import re
from pathlib import Path

import manimpango
from manim import *

config.background_color = "#000000"

TITLE = $title
USE_TEX = $use_tex
SCENES = $scenes
# A still keeps the finished scene on screen instead of fading out, so its last
# frame is the figure.
STILL = $still

CYAN = "#58C4DD"
AMBER = "#F7D96F"
GREEN = "#83C167"
RED = "#FC6255"
GREY_B = "#BBBBBB"
GREY_C = "#999999"
GREY_D = "#555555"
GREY_E = "#888888"
WHITE_C = "#FFFFFF"
ACCENTS = {
    "cyan": CYAN,
    "amber": AMBER,
    "green": GREEN,
    "red": RED,
    "white": WHITE_C,
}

# Latin Modern Roman/Mono, the face LaTeX uses. Registered when TeX fonts are present.
FONT = None
for _font_dir in [
    Path.home() / "tools" / "TinyTeX" / "texmf-dist" / "fonts" / "opentype" / "public" / "lm",
    Path("/usr/share/texlive/texmf-dist/fonts/opentype/public/lm"),
    Path("/usr/local/texlive/texmf-dist/fonts/opentype/public/lm"),
]:
    if not _font_dir.exists():
        continue
    for _name in (
        "lmroman10-regular",
        "lmroman10-bold",
        "lmroman10-italic",
        "lmmono10-regular",
    ):
        _file = _font_dir / f"{_name}.otf"
        if _file.exists():
            try:
                manimpango.register_font(str(_file))
            except Exception:
                pass
    FONT = "Latin Modern Roman"
    break

_INLINE_TEX_RE = re.compile(r"(\\$$[^$$]+\\$$)")


def _text(s, px=36, color=WHITE_C, weight=NORMAL):
    kwargs = {"font_size": px * 0.6, "color": color, "weight": weight}
    if FONT:
        kwargs["font"] = FONT
    return Text(str(s), **kwargs)


def _math(tex, px=48, color=WHITE_C):
    if USE_TEX:
        try:
            return MathTex(str(tex), font_size=px * 0.71, color=color)
        except Exception:
            pass
    return _text(str(tex), px * 0.8, color)


def _mix(s, px=32, color=WHITE_C, weight=NORMAL):
    """Render Latin Modern prose with optional inline LaTeX delimited by dollar signs."""
    text = str(s)
    if not USE_TEX or "$$" not in text:
        return _text(text.replace("$$", ""), px, color, weight)
    parts = [p for p in _INLINE_TEX_RE.split(text) if p]
    if len(parts) == 1 and not (parts[0].startswith("$$") and parts[0].endswith("$$")):
        return _text(text, px, color, weight)
    mobs = []
    for part in parts:
        if part.startswith("$$") and part.endswith("$$") and len(part) > 2:
            mobs.append(_math(part[1:-1], px * 1.05, color))
        elif part.strip():
            mobs.append(_text(part.strip(), px, color, weight))
    if not mobs:
        return _text(text.replace("$$", ""), px, color, weight)
    return VGroup(*mobs).arrange(RIGHT, buff=0.1, aligned_edge=DOWN)


def _wrap(text, width=58, max_lines=3):
    words = str(text).split()
    if not words:
        return [""]
    lines = []
    line = words[0]
    for word in words[1:]:
        if len(line) + 1 + len(word) <= width:
            line += " " + word
        else:
            lines.append(line)
            line = word
    lines.append(line)
    return lines[:max_lines]


def _accent(scene):
    return ACCENTS.get(scene.get("accent", "cyan"), CYAN)


def _nice_range(lo, hi, target_ticks=5):
    if not math.isfinite(lo) or not math.isfinite(hi):
        return [0.0, 1.0, 0.25]
    if abs(hi - lo) < 1e-6:
        lo -= 1.0
        hi += 1.0
    span = hi - lo
    pad = span * 0.08
    lo -= pad
    hi += pad
    raw_step = (hi - lo) / max(2, target_ticks)
    mag = 10 ** math.floor(math.log10(max(raw_step, 1e-9)))
    step = mag
    for mult in (1.0, 2.0, 2.5, 5.0, 10.0):
        if mult * mag >= raw_step:
            step = mult * mag
            break
    start = math.floor(lo / step) * step
    stop = math.ceil(hi / step) * step
    if stop <= start:
        stop = start + step
    return [round(start, 4), round(stop, 4), round(step, 4)]


def _bbox(m):
    return (
        m.get_left()[0],
        m.get_bottom()[1],
        m.get_right()[0],
        m.get_top()[1],
    )


def _ax_check(ax, labels):
    """Warn on overlapping axis labels or labels clipped outside the frame."""
    half_w = config.frame_width / 2 - 0.15
    half_h = config.frame_height / 2 - 0.15
    items = [(f"lbl_{i}", lbl) for i, lbl in enumerate(labels) if lbl is not None]
    for name, mob in items:
        x0, y0, x1, y1 = _bbox(mob)
        if x0 < -half_w or x1 > half_w or y0 < -half_h or y1 > half_h:
            print(f"AXWARN off-frame {name}: ({x0:.2f}, {y0:.2f}, {x1:.2f}, {y1:.2f})")
    for i in range(len(items)):
        a_name, a_mob = items[i]
        ax0, ay0, ax1, ay1 = _bbox(a_mob)
        for j in range(i + 1, len(items)):
            b_name, b_mob = items[j]
            bx0, by0, bx1, by1 = _bbox(b_mob)
            if ax0 < bx1 and ax1 > bx0 and ay0 < by1 and ay1 > by0:
                print(f"AXWARN overlap {a_name} <-> {b_name}")


def _place_axis_labels(ax, x_label, y_label):
    """Place axis labels strictly past the arrow tips, clamped inside the frame."""
    placed = []
    half_w = config.frame_width / 2 - 0.25
    half_h = config.frame_height / 2 - 0.25
    if x_label:
        xl = _mix(x_label, 24, GREY_B)
        if xl.width > 2.2:
            xl.scale_to_fit_width(2.2)
        xl.next_to(ax.x_axis.tip, RIGHT, buff=0.14)
        if xl.get_right()[0] > half_w:
            xl.next_to(ax.x_axis.tip, DOWN, buff=0.16)
            xl.shift(LEFT * max(0.0, xl.get_right()[0] - half_w))
        placed.append(xl)
    if y_label:
        yl = _mix(y_label, 24, GREY_B)
        if yl.width > 2.6:
            yl.scale_to_fit_width(2.6)
        yl.next_to(ax.y_axis.tip, RIGHT, buff=0.14).align_to(ax.y_axis.tip, UP)
        if yl.get_top()[1] > half_h:
            yl.shift(DOWN * (yl.get_top()[1] - half_h))
        placed.append(yl)
    _ax_check(ax, placed)
    return placed


def _tok(label, color=WHITE_C, fill_opacity=0.08, width=None, height=0.82, stroke_width=2.4):
    txt = _mix(label, 26, WHITE_C)
    box_w = max(width or 0.0, txt.width + 0.45)
    box_h = max(height, txt.height + 0.34)
    rect = Rectangle(
        width=box_w,
        height=box_h,
        stroke_color=color,
        stroke_width=stroke_width,
        fill_color=color,
        fill_opacity=fill_opacity,
    )
    txt.move_to(rect)
    return VGroup(rect, txt)


TITLE_DURATION = 3.0
FADE_RT = 0.45


class BloggyExplainer(Scene):
    def _wait_until(self, target_t):
        fps = max(1, int(getattr(config, "frame_rate", 30) or 30))
        snapped = round(float(target_t) * fps) / fps
        delta = snapped - float(getattr(self, "time", 0.0))
        if delta >= 1.0 / fps:
            self.wait(delta)

    def construct(self):
        cursor = 0.0
        if TITLE:
            self._title()
            cursor = TITLE_DURATION
            self._wait_until(cursor)
        for scene in SCENES:
            scene_start = scene.get("audio_start_s")
            if scene_start is not None and float(scene_start) > cursor:
                cursor = float(scene_start)
                self._wait_until(cursor)
            scene_dur = max(1.0, float(scene.get("duration", 8.0)))
            scene_end = cursor + scene_dur
            kind = scene.get("kind", "statement")
            if kind == "equation":
                self._equation(scene)
            elif kind == "steps":
                self._steps(scene)
            elif kind == "compare":
                self._compare(scene)
            elif kind == "bars":
                self._bars(scene)
            elif kind == "graph":
                self._graph(scene)
            elif kind == "numberline":
                self._numberline(scene)
            elif kind == "quiz":
                self._quiz(scene)
            elif kind == "flow":
                self._flow(scene)
            else:
                self._statement(scene)
            # Never burn in narration captions; external .srt subtitles are exported separately.
            self._source_line(scene)
            if STILL:
                self.wait(0.2)
                return
            fade_target = scene_end - FADE_RT
            self._wait_until(fade_target)
            if self.mobjects:
                fade_rt = max(0.15, min(FADE_RT, scene_end - float(getattr(self, "time", 0.0))))
                self.play(*[FadeOut(m) for m in self.mobjects], run_time=fade_rt)
            self._wait_until(scene_end)
            cursor = scene_end

    def _title(self):
        title = _mix(TITLE, 64, WHITE_C, BOLD)
        if title.width > config.frame_width - 1.4:
            title.scale_to_fit_width(config.frame_width - 1.4)
        title.move_to(UP * 0.25)
        rule = Line(LEFT * 1.4, RIGHT * 1.4, color=CYAN, stroke_width=4)
        rule.next_to(title, DOWN, buff=0.4)
        self.play(Write(title), run_time=1.0)
        self.play(Create(rule), run_time=0.45)
        self.wait(1.1)
        self.play(FadeOut(VGroup(title, rule)), run_time=0.45)

    def _header(self, heading, px=38):
        header = _mix(heading, px, WHITE_C, BOLD)
        if header.width > config.frame_width - 1.4:
            header.scale_to_fit_width(config.frame_width - 1.4)
        header.to_edge(UP, buff=0.48).to_edge(LEFT, buff=0.65)
        return header

    def _takeaway(self, scene, accent):
        text = scene.get("takeaway", "")
        if not text:
            return
        bar = Line(LEFT * 0.16, RIGHT * 0.16, color=accent, stroke_width=5)
        label = _mix(text, 28, accent, BOLD)
        group = VGroup(bar, label).arrange(RIGHT, buff=0.26)
        if group.width > config.frame_width - 1.6:
            group.scale_to_fit_width(config.frame_width - 1.6)
        buff = 0.68 if scene.get("source") else 0.45
        group.to_edge(DOWN, buff=buff)
        self.play(FadeIn(group, shift=UP * 0.1), run_time=0.55)

    def _source_line(self, scene):
        source = scene.get("source", "")
        if not source:
            return
        note = _text(source, 20, GREY_E)
        if note.width > config.frame_width - 1.4:
            note.scale_to_fit_width(config.frame_width - 1.4)
        note.to_edge(DOWN, buff=0.2)
        self.play(FadeIn(note), run_time=0.3)

    def _statement(self, scene):
        accent = _accent(scene)
        heading = _mix(scene.get("heading", ""), 54, WHITE_C, BOLD)
        if heading.width > config.frame_width - 1.4:
            heading.scale_to_fit_width(config.frame_width - 1.4)
        heading.move_to(UP * 0.9)
        self.play(Write(heading), run_time=0.9)
        equations = scene.get("equations") or []
        visual = scene.get("visual", "")
        if equations:
            eq = _math(equations[0], 46, accent)
            if eq.width > config.frame_width - 1.6:
                eq.scale_to_fit_width(config.frame_width - 1.6)
            eq.next_to(heading, DOWN, buff=0.55)
            self.play(Write(eq), run_time=1.0)
            if visual:
                v = _mix(" ".join(_wrap(visual, 54, 2)), 26, GREY_B)
                if v.width > config.frame_width - 1.8:
                    v.scale_to_fit_width(config.frame_width - 1.8)
                v.next_to(eq, DOWN, buff=0.4)
                self.play(FadeIn(v, shift=UP * 0.12), run_time=0.6)
        elif visual:
            v = _mix(" ".join(_wrap(visual, 54, 3)), 30, GREY_B)
            if v.width > config.frame_width - 1.8:
                v.scale_to_fit_width(config.frame_width - 1.8)
            v.next_to(heading, DOWN, buff=0.5)
            self.play(FadeIn(v, shift=UP * 0.12), run_time=0.7)
        self._takeaway(scene, accent)

    def _equation(self, scene):
        accent = _accent(scene)
        header = self._header(scene.get("heading", ""), 38)
        self.play(Write(header), run_time=0.65)
        equations = scene.get("equations") or []
        if equations:
            current = _math(equations[0], 58, WHITE_C)
            if current.width > config.frame_width - 1.6:
                current.scale_to_fit_width(config.frame_width - 1.6)
            current.move_to(UP * 0.18)
            self.play(Write(current), run_time=1.0)
            for tex in equations[1:4]:
                nxt = _math(tex, 58, WHITE_C)
                if nxt.width > config.frame_width - 1.6:
                    nxt.scale_to_fit_width(config.frame_width - 1.6)
                nxt.move_to(UP * 0.18)
                self.play(TransformMatchingTex(current, nxt), run_time=1.0)
                current = nxt
            box = SurroundingRectangle(current, color=accent, buff=0.26, stroke_width=3)
            self.play(Create(box), run_time=0.45)
            visual = scene.get("visual", "")
            if visual:
                v = _mix(" ".join(_wrap(visual, 56, 2)), 25, GREY_B)
                if v.width > config.frame_width - 1.8:
                    v.scale_to_fit_width(config.frame_width - 1.8)
                v.next_to(box, DOWN, buff=0.45)
                self.play(FadeIn(v, shift=UP * 0.1), run_time=0.5)
        elif scene.get("visual"):
            v = _mix(" ".join(_wrap(scene["visual"], 52, 3)), 34, GREY_B)
            if v.width > config.frame_width - 1.8:
                v.scale_to_fit_width(config.frame_width - 1.8)
            v.move_to(UP * 0.1)
            self.play(FadeIn(v, shift=UP * 0.15), run_time=0.8)
        self._takeaway(scene, accent)

    def _steps(self, scene):
        accent = _accent(scene)
        header = self._header(scene.get("heading", ""), 38)
        self.play(Write(header), run_time=0.65)
        equations = scene.get("equations") or []
        items = scene.get("items") or [scene.get("visual", "")]
        items = [item for item in items if item][:6]
        max_width = config.frame_width * (0.52 if equations else 0.78)
        rows = VGroup()
        for item in items:
            dot = Square(side_length=0.14, color=accent, fill_opacity=1).set_stroke(width=0)
            label = _mix(item, 30, WHITE_C)
            if label.width > max_width - 0.45:
                label.scale_to_fit_width(max_width - 0.45)
            rows.add(VGroup(dot, label).arrange(RIGHT, buff=0.24))
        if rows:
            rows.arrange(DOWN, aligned_edge=LEFT, buff=0.4)
            rows.move_to(ORIGIN).shift(UP * 0.08)
            if equations:
                rows.to_edge(LEFT, buff=0.85)
                eq = _math(equations[0], 42, accent)
                if eq.width > config.frame_width * 0.4:
                    eq.scale_to_fit_width(config.frame_width * 0.4)
                eq.to_edge(RIGHT, buff=0.8).shift(UP * 0.08)
                self.play(Write(eq), run_time=0.8)
            for row in rows:
                self.play(FadeIn(row, shift=RIGHT * 0.22), run_time=0.45)
        self._takeaway(scene, accent)

    def _compare(self, scene):
        accent = _accent(scene)
        header = self._header(scene.get("heading", ""), 38)
        self.play(Write(header), run_time=0.65)
        left_label = scene.get("left_label") or "Left"
        right_label = scene.get("right_label") or "Right"
        left_items = (scene.get("items") or [])[:4]
        right_items = (scene.get("items_right") or [])[:4]
        left_group = VGroup(_mix(left_label, 34, CYAN, BOLD))
        for item in left_items:
            left_group.add(_mix(item, 27, WHITE_C))
        right_group = VGroup(_mix(right_label, 34, AMBER, BOLD))
        for item in right_items:
            right_group.add(_mix(item, 27, WHITE_C))
        for group in (left_group, right_group):
            group.arrange(DOWN, aligned_edge=LEFT, buff=0.3)
            if group.width > config.frame_width * 0.38:
                group.scale_to_fit_width(config.frame_width * 0.38)
        left_group.move_to(LEFT * 3.4 + UP * 0.08, aligned_edge=LEFT)
        right_group.move_to(RIGHT * 0.2 + UP * 0.08, aligned_edge=LEFT)
        divider = Line(UP * 2.1, DOWN * 2.1, color=GREY_D, stroke_width=2)
        self.play(FadeIn(left_group, shift=RIGHT * 0.2), run_time=0.7)
        self.play(Create(divider), run_time=0.35)
        self.play(FadeIn(right_group, shift=LEFT * 0.2), run_time=0.7)
        if accent in (GREEN, RED):
            target = left_group if accent == GREEN else right_group
            self.play(Circumscribe(target, color=accent, buff=0.22), run_time=0.7)
        self._takeaway(scene, accent)

    def _bars(self, scene):
        accent = _accent(scene)
        header = self._header(scene.get("heading", ""), 38)
        self.play(Write(header), run_time=0.65)
        labels = scene.get("items") or []
        values = scene.get("values") or []
        count = min(len(labels), len(values), 6)
        if count:
            max_value = max([abs(float(v)) for v in values[:count]] + [1.0])
            ys = [1.45 - index * 0.78 for index in range(count)]
            track_width = 5.6
            use_gradient = count >= 3 and scene.get("accent", "cyan") == "cyan"
            for index in range(count):
                y = ys[index]
                bar_color = (
                    interpolate_color(ManimColor(CYAN), ManimColor(GREEN), index / (count - 1))
                    if use_gradient
                    else accent
                )
                label = _mix(labels[index], 27, WHITE_C)
                if label.width > 3.2:
                    label.scale_to_fit_width(3.2)
                label.next_to([-1.4, y, 0], LEFT, buff=0.25)
                track = Rectangle(
                    width=track_width,
                    height=0.34,
                    fill_color=GREY_D,
                    fill_opacity=0.25,
                    stroke_color=GREY_D,
                    stroke_width=1.2,
                )
                track.move_to([-1.15, y, 0], aligned_edge=LEFT)
                bar = Rectangle(
                    width=max(0.06, track_width * abs(float(values[index])) / max_value),
                    height=0.34,
                    fill_color=bar_color,
                    fill_opacity=0.95,
                    stroke_width=0,
                )
                bar.move_to(track.get_left(), aligned_edge=LEFT)
                value = _text(f"{float(values[index]):g}", 26, bar_color, BOLD)
                value.next_to(track, RIGHT, buff=0.25)
                self.play(FadeIn(label), Create(track), run_time=0.28)
                self.play(GrowFromEdge(bar, LEFT), FadeIn(value), run_time=0.45)
        self._takeaway(scene, accent)

    def _graph(self, scene):
        accent = _accent(scene)
        header = self._header(scene.get("heading", ""), 36)
        self.play(Write(header), run_time=0.6)
        series = scene.get("series") or []
        all_x = [float(p[0]) for s in series for p in s.get("points", [])]
        all_y = [float(p[1]) for s in series for p in s.get("points", [])]
        hp = scene.get("highlight_point")
        if hp and len(hp) >= 2:
            all_x.append(float(hp[0]))
            all_y.append(float(hp[1]))
        if not all_x or not all_y:
            self._statement(scene)
            return
        x_range = _nice_range(min(all_x), max(all_x), target_ticks=5)
        y_range = _nice_range(min(all_y), max(all_y), target_ticks=4)
        ax = Axes(
            x_range=x_range,
            y_range=y_range,
            x_length=8.6,
            y_length=4.1,
            tips=True,
            axis_config={
                "color": GREY_C,
                "stroke_width": 2.2,
                "include_numbers": True,
                "font_size": 22,
                "decimal_number_config": {"color": GREY_B},
                "tip_width": 0.18,
                "tip_height": 0.18,
            },
        )
        ax.move_to(DOWN * 0.15 + LEFT * 0.2)
        labels = _place_axis_labels(ax, scene.get("x_label", ""), scene.get("y_label", ""))
        self.play(Create(ax), *[FadeIn(lbl) for lbl in labels], run_time=0.8)

        curves = []
        legend_rows = VGroup()
        for idx, s in enumerate(series[:4]):
            pts = s.get("points") or []
            if len(pts) < 2:
                continue
            col = ACCENTS.get(s.get("color", "cyan"), CYAN)
            xs = [float(p[0]) for p in pts]
            ys = [float(p[1]) for p in pts]
            curve = ax.plot_line_graph(
                x_values=xs,
                y_values=ys,
                add_vertex_dots=False,
                line_color=col,
                stroke_width=4.0,
            )
            self.play(Create(curve), run_time=0.85)
            curves.append((curve, col, pts))
            lbl = s.get("label") or ""
            if lbl:
                swatch = Line(LEFT * 0.22, RIGHT * 0.22, color=col, stroke_width=4.5)
                tag = _mix(lbl, 22, col, BOLD)
                legend_rows.add(VGroup(swatch, tag).arrange(RIGHT, buff=0.14))

        if legend_rows:
            legend_rows.arrange(DOWN, aligned_edge=LEFT, buff=0.16)
            legend_rows.to_edge(RIGHT, buff=0.55).to_edge(UP, buff=1.05)
            self.play(FadeIn(legend_rows), run_time=0.4)

        if hp and len(hp) >= 2:
            hx, hy = float(hp[0]), float(hp[1])
            pt = ax.c2p(hx, hy)
            x_base = ax.c2p(hx, y_range[0])
            y_base = ax.c2p(x_range[0], hy)
            drop_x = DashedLine(x_base, pt, color=accent, stroke_width=2.0)
            drop_y = DashedLine(y_base, pt, color=accent, stroke_width=2.0)
            dot = Dot(pt, color=accent, radius=0.09)
            self.play(Create(drop_x), Create(drop_y), FadeIn(dot, scale=1.6), run_time=0.6)
            self.play(Indicate(dot, color=accent, scale_factor=1.5), run_time=0.55)
            h_lbl = scene.get("highlight_label") or f"({hx:g}, {hy:g})"
            tag = _mix(h_lbl, 22, accent, BOLD)
            tag.next_to(dot, UR, buff=0.16)
            if tag.get_right()[0] > config.frame_width / 2 - 0.25:
                tag.next_to(dot, UL, buff=0.16)
            self.play(FadeIn(tag), run_time=0.4)
        elif curves:
            first_curve, first_col, first_pts = curves[0]
            tracer = Dot(ax.c2p(float(first_pts[0][0]), float(first_pts[0][1])), color=first_col)
            self.play(FadeIn(tracer), run_time=0.2)
            self.play(MoveAlongPath(tracer, first_curve["line_graph"]), run_time=1.0)
        self._takeaway(scene, accent)

    def _numberline(self, scene):
        accent = _accent(scene)
        header = self._header(scene.get("heading", ""), 38)
        self.play(Write(header), run_time=0.6)
        values = [float(v) for v in (scene.get("values") or [])]
        if len(values) < 2:
            self._statement(scene)
            return
        all_vals = list(values)
        marker = scene.get("marker")
        marker_after = scene.get("marker_after")
        if marker is not None:
            all_vals.append(float(marker))
        if marker_after is not None:
            all_vals.append(float(marker_after))
        x_range = _nice_range(min(all_vals), max(all_vals), target_ticks=6)
        nl = NumberLine(
            x_range=x_range,
            length=10.6,
            color=GREY_C,
            include_numbers=True,
            font_size=24,
            decimal_number_config={"color": GREY_B},
        )
        nl.move_to(DOWN * 0.2)
        self.play(Create(nl), run_time=0.75)

        hi_idx = scene.get("highlight_index")
        dots = []
        for idx, val in enumerate(values):
            is_hi = hi_idx is not None and idx == int(hi_idx)
            col = RED if is_hi else CYAN
            dot = Dot(nl.n2p(val), color=col, radius=0.11 if is_hi else 0.085)
            lbl = _text(f"{val:g}", 22, col, BOLD if is_hi else NORMAL)
            lbl.next_to(dot, UP, buff=0.22 + (0.28 if idx % 2 else 0.0))
            self.play(FadeIn(dot, scale=1.4), FadeIn(lbl), run_time=0.22)
            if is_hi:
                self.play(Indicate(dot, color=RED, scale_factor=1.6), run_time=0.45)
            dots.append(dot)

        if marker is not None:
            mx = nl.n2p(float(marker))
            mline = DashedLine(mx + DOWN * 0.75, mx + UP * 1.15, color=GREEN, stroke_width=3.0)
            mlbl = _text(f"{float(marker):g}", 24, GREEN, BOLD).next_to(mline, UP, buff=0.12)
            self.play(Create(mline), FadeIn(mlbl), run_time=0.55)
            if marker_after is not None:
                mx2 = nl.n2p(float(marker_after))
                mline2 = DashedLine(
                    mx2 + DOWN * 0.75, mx2 + UP * 1.15, color=RED, stroke_width=3.2
                )
                mlbl2 = _text(f"{float(marker_after):g}", 24, RED, BOLD).next_to(
                    mline2, UP, buff=0.12
                )
                self.play(
                    Transform(mline, mline2),
                    Transform(mlbl, mlbl2),
                    run_time=1.0,
                )
        self._takeaway(scene, accent)

    def _quiz(self, scene):
        accent = _accent(scene)
        badge = _tok("PAUSE & PREDICT", color=AMBER, fill_opacity=0.14, height=0.52)
        badge.to_edge(UP, buff=0.45).to_edge(LEFT, buff=0.65)
        self.play(FadeIn(badge, shift=DOWN * 0.1), run_time=0.45)

        question = scene.get("question") or scene.get("heading", "")
        q_lines = _wrap(question, 48, 3)
        q_mob = VGroup(*[_mix(line, 36, WHITE_C, BOLD) for line in q_lines]).arrange(
            DOWN, buff=0.16
        )
        if q_mob.width > config.frame_width - 1.6:
            q_mob.scale_to_fit_width(config.frame_width - 1.6)
        q_mob.move_to(UP * 1.55)
        self.play(Write(q_mob), run_time=0.9)

        options = (scene.get("items") or [])[:4]
        chips = VGroup()
        letters = ["A", "B", "C", "D"]
        for idx, opt in enumerate(options):
            chip = _tok(f"{letters[idx]}.  {opt}", color=CYAN, fill_opacity=0.07, width=3.4)
            chips.add(chip)
        if len(chips) <= 3:
            chips.arrange(RIGHT, buff=0.35)
        else:
            chips.arrange_in_grid(rows=2, cols=2, buff=0.32)
        if chips.width > config.frame_width - 1.4:
            chips.scale_to_fit_width(config.frame_width - 1.4)
        chips.move_to(DOWN * 0.15)
        for chip in chips:
            self.play(FadeIn(chip, shift=UP * 0.12), run_time=0.35)

        # 3-2-1 countdown ring before the reveal.
        ring_bg = Circle(radius=0.44, color=GREY_D, stroke_width=4).move_to(DOWN * 2.05)
        self.play(FadeIn(ring_bg), run_time=0.2)
        for count in (3, 2, 1):
            arc = Arc(
                radius=0.44,
                start_angle=PI / 2,
                angle=-TAU * (count / 3.0),
                color=AMBER,
                stroke_width=5,
            ).move_to(ring_bg.get_center())
            num = _text(str(count), 32, AMBER, BOLD).move_to(ring_bg.get_center())
            self.play(Create(arc), FadeIn(num), run_time=0.35)
            self.wait(0.45)
            self.play(FadeOut(arc), FadeOut(num), run_time=0.18)
        self.play(FadeOut(ring_bg), run_time=0.2)

        ans_idx = scene.get("answer_index")
        if ans_idx is not None and 0 <= int(ans_idx) < len(chips):
            winner = chips[int(ans_idx)]
            anims = [
                winner[0].animate.set_stroke(GREEN, width=4.2).set_fill(GREEN, opacity=0.2),
                winner[1].animate.set_color(GREEN),
            ]
            for idx, chip in enumerate(chips):
                if idx != int(ans_idx):
                    anims.append(chip.animate.set_opacity(0.32))
            self.play(*anims, run_time=0.6)
            self.play(Indicate(winner, color=GREEN, scale_factor=1.08), run_time=0.55)
        self._takeaway(scene, GREEN if ans_idx is not None else accent)

    def _flow(self, scene):
        accent = _accent(scene)
        header = self._header(scene.get("heading", ""), 38)
        self.play(Write(header), run_time=0.6)
        items = (scene.get("items") or [])[:5]
        values = scene.get("values") or []
        hi_idx = scene.get("highlight_index")
        if not items:
            self._statement(scene)
            return

        nodes = VGroup()
        for idx, item in enumerate(items):
            is_hi = hi_idx is not None and idx == int(hi_idx)
            col = accent if is_hi else CYAN
            chip = _tok(
                item,
                color=col,
                fill_opacity=0.2 if is_hi else 0.08,
                stroke_width=3.6 if is_hi else 2.4,
            )
            nodes.add(chip)
        nodes.arrange(RIGHT, buff=0.72)
        if nodes.width > config.frame_width - 1.3:
            nodes.scale_to_fit_width(config.frame_width - 1.3)
        nodes.move_to(UP * 0.25)

        for idx, node in enumerate(nodes):
            self.play(FadeIn(node, shift=UP * 0.14), run_time=0.35)
            if idx < len(values):
                val = float(values[idx])
                v_col = GREEN if val > 0 else (RED if val < 0 else GREY_B)
                v_txt = f"{val:+g}" if any(v < 0 for v in values) else f"{val:g}"
                badge = _text(v_txt, 24, v_col, BOLD).next_to(node, DOWN, buff=0.24)
                self.play(FadeIn(badge, shift=UP * 0.08), run_time=0.25)
            if idx > 0:
                arr = Arrow(
                    nodes[idx - 1].get_right(),
                    node.get_left(),
                    buff=0.08,
                    color=GREY_B,
                    stroke_width=2.6,
                    max_tip_length_to_length_ratio=0.26,
                )
                self.play(Create(arr), run_time=0.28)
        if hi_idx is not None and 0 <= int(hi_idx) < len(nodes):
            self.play(Indicate(nodes[int(hi_idx)], color=accent, scale_factor=1.1), run_time=0.55)
        self._takeaway(scene, accent)
'''
)


def compile_storyboard(
    storyboard: dict[str, Any],
    *,
    title: str = "",
    use_tex: bool = False,
    still: bool = False,
) -> CompiledStoryboard:
    """Compile a validated storyboard into a single Manim scene file.

    ``still`` draws the first scene without a title card and leaves it on screen, for
    rendering one figure as an image.
    """
    normalized = normalize_storyboard(storyboard, fallback_title=title)
    scenes = normalized["scenes"][:1] if still else normalized["scenes"]
    source = SCENE_TEMPLATE.substitute(
        scenes=repr(scenes),
        title=repr("" if still else (title or normalized["title"])),
        use_tex=repr(bool(use_tex)),
        still=repr(bool(still)),
    )
    return CompiledStoryboard(
        source=source,
        spec=normalized,
        scene_count=len(scenes),
        duration_s=total_duration({**normalized, "scenes": scenes}),
    )
