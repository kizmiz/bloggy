"""Constrained storyboard → Manim scene compiler.

Only this fixed template generates Python. Model output is treated as data
(strings, numbers, lists) and embedded as literals, never executed as code.

The visual language follows the ML Explained / 3Blue1Brown Manim style:
pure black, Latin Modern + Computer Modern (LaTeX) type, Manim's palette with
colour carrying meaning, plain outlines, and transforms/writes over fades.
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
    '''from pathlib import Path

import manimpango
from manim import *

config.background_color = "#000000"

TITLE = $title
USE_TEX = $use_tex
SCENES = $scenes

CYAN = "#58C4DD"
AMBER = "#F7D96F"
GREEN = "#83C167"
RED = "#FC6255"
GREY_B = "#BBBBBB"
GREY_D = "#555555"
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


def _text(s, px=36, color=WHITE_C, weight=NORMAL):
    kwargs = {"font_size": px * 0.6, "color": color, "weight": weight}
    if FONT:
        kwargs["font"] = FONT
    return Text(s, **kwargs)


def _math(tex, px=48, color=WHITE_C):
    if USE_TEX:
        try:
            return MathTex(tex, font_size=px * 0.71, color=color)
        except Exception:
            pass
    return _text(tex, px * 0.8, color)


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


class BloggyExplainer(Scene):
    def construct(self):
        if TITLE:
            self._title()
        for scene in SCENES:
            started = getattr(self, "time", 0.0)
            kind = scene.get("kind", "statement")
            if kind == "equation":
                self._equation(scene)
            elif kind == "steps":
                self._steps(scene)
            elif kind == "compare":
                self._compare(scene)
            elif kind == "bars":
                self._bars(scene)
            else:
                self._statement(scene)
            caption = self._caption(scene.get("narration", ""))
            if caption is not None:
                self.play(FadeIn(caption, shift=UP * 0.08), run_time=0.4)
            elapsed = getattr(self, "time", 0.0) - started
            remaining = max(0.4, float(scene.get("duration", 8)) - elapsed)
            self.wait(remaining)
            if self.mobjects:
                self.play(*[FadeOut(m) for m in self.mobjects], run_time=0.45)

    def _title(self):
        title = _text(TITLE, 66, WHITE_C, BOLD)
        if title.width > config.frame_width - 1.4:
            title.scale_to_fit_width(config.frame_width - 1.4)
        title.move_to(UP * 0.25)
        rule = Line(LEFT * 1.4, RIGHT * 1.4, color=CYAN, stroke_width=4)
        rule.next_to(title, DOWN, buff=0.4)
        self.play(Write(title), run_time=1.0)
        self.play(Create(rule), run_time=0.45)
        self.wait(1.1)
        self.play(FadeOut(VGroup(title, rule)), run_time=0.45)

    def _header(self, heading, px=40):
        header = _text(heading, px, WHITE_C, BOLD)
        if header.width > config.frame_width - 1.4:
            header.scale_to_fit_width(config.frame_width - 1.4)
        header.to_edge(UP, buff=0.55).to_edge(LEFT, buff=0.7)
        return header

    def _takeaway(self, scene, accent):
        text = scene.get("takeaway", "")
        if not text:
            return
        bar = Line(LEFT * 0.16, RIGHT * 0.16, color=accent, stroke_width=5)
        label = _text(text, 30, accent, BOLD)
        group = VGroup(bar, label).arrange(RIGHT, buff=0.28)
        if group.width > config.frame_width - 1.6:
            group.scale_to_fit_width(config.frame_width - 1.6)
        group.to_edge(DOWN, buff=1.0)
        self.play(FadeIn(group, shift=UP * 0.1), run_time=0.6)

    def _caption(self, narration):
        lines = _wrap(narration, 74, 3)
        if not lines or not lines[0]:
            return None
        caption = _text("\\n".join(lines), 22, GREY_B)
        if caption.width > config.frame_width - 1.4:
            caption.scale_to_fit_width(config.frame_width - 1.4)
        caption.to_edge(DOWN, buff=0.28)
        return caption

    def _statement(self, scene):
        accent = _accent(scene)
        heading = _text(scene.get("heading", ""), 54, WHITE_C, BOLD)
        if heading.width > config.frame_width - 1.4:
            heading.scale_to_fit_width(config.frame_width - 1.4)
        heading.move_to(UP * 0.95)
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
                v = _text(" ".join(_wrap(visual, 50, 2)), 26, GREY_B)
                if v.width > config.frame_width - 1.8:
                    v.scale_to_fit_width(config.frame_width - 1.8)
                v.next_to(eq, DOWN, buff=0.4)
                self.play(FadeIn(v, shift=UP * 0.12), run_time=0.6)
        elif visual:
            v = _text(" ".join(_wrap(visual, 50, 3)), 30, GREY_B)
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
            current.move_to(UP * 0.12)
            self.play(Write(current), run_time=1.0)
            for tex in equations[1:4]:
                nxt = _math(tex, 58, WHITE_C)
                if nxt.width > config.frame_width - 1.6:
                    nxt.scale_to_fit_width(config.frame_width - 1.6)
                nxt.move_to(UP * 0.12)
                self.play(TransformMatchingTex(current, nxt), run_time=1.0)
                current = nxt
            box = SurroundingRectangle(current, color=accent, buff=0.26, stroke_width=3)
            self.play(Create(box), run_time=0.45)
            visual = scene.get("visual", "")
            if visual:
                v = _text(" ".join(_wrap(visual, 54, 2)), 25, GREY_B)
                if v.width > config.frame_width - 1.8:
                    v.scale_to_fit_width(config.frame_width - 1.8)
                v.next_to(box, DOWN, buff=0.45)
                self.play(FadeIn(v, shift=UP * 0.1), run_time=0.5)
        elif scene.get("visual"):
            v = _text(" ".join(_wrap(scene["visual"], 52, 3)), 34, GREY_B)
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
            dot = Square(side_length=0.15, color=accent, fill_opacity=1).set_stroke(width=0)
            label = _text(item, 30, WHITE_C)
            if label.width > max_width - 0.45:
                label.scale_to_fit_width(max_width - 0.45)
            rows.add(VGroup(dot, label).arrange(RIGHT, buff=0.24))
        if rows:
            rows.arrange(DOWN, aligned_edge=LEFT, buff=0.42)
            rows.move_to(ORIGIN).shift(UP * 0.05)
            if equations:
                rows.to_edge(LEFT, buff=0.85)
                eq = _math(equations[0], 42, accent)
                if eq.width > config.frame_width * 0.4:
                    eq.scale_to_fit_width(config.frame_width * 0.4)
                eq.to_edge(RIGHT, buff=0.8).shift(UP * 0.05)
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
        left_group = VGroup(_text(left_label, 34, CYAN, BOLD))
        for item in left_items:
            left_group.add(_text(item, 27, WHITE_C))
        right_group = VGroup(_text(right_label, 34, AMBER, BOLD))
        for item in right_items:
            right_group.add(_text(item, 27, WHITE_C))
        for group in (left_group, right_group):
            group.arrange(DOWN, aligned_edge=LEFT, buff=0.3)
            if group.width > config.frame_width * 0.38:
                group.scale_to_fit_width(config.frame_width * 0.38)
        left_group.move_to(LEFT * 3.4 + UP * 0.05, aligned_edge=LEFT)
        right_group.move_to(RIGHT * 0.2 + UP * 0.05, aligned_edge=LEFT)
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
            max_value = max([float(v) for v in values[:count]] + [1.0])
            ys = [1.15 - index * 0.82 for index in range(count)]
            track_width = 5.6
            for index in range(count):
                y = ys[index]
                label = _text(labels[index], 27, WHITE_C)
                if label.width > 3.2:
                    label.scale_to_fit_width(3.2)
                label.next_to([-1.4, y, 0], LEFT, buff=0.25)
                track = Rectangle(
                    width=track_width,
                    height=0.3,
                    fill_color=GREY_D,
                    fill_opacity=0.3,
                    stroke_width=0,
                )
                track.move_to([-1.15, y, 0], aligned_edge=LEFT)
                bar = Rectangle(
                    width=max(0.06, track_width * float(values[index]) / max_value),
                    height=0.3,
                    fill_color=accent,
                    fill_opacity=1,
                    stroke_width=0,
                )
                bar.move_to(track.get_left(), aligned_edge=LEFT)
                value = _text(f"{float(values[index]):g}", 26, accent, BOLD)
                value.next_to(track, RIGHT, buff=0.25)
                self.play(FadeIn(label), run_time=0.25)
                self.play(Create(track), run_time=0.2)
                self.play(GrowFromEdge(bar, LEFT), FadeIn(value), run_time=0.5)
        self._takeaway(scene, accent)
'''
)


def compile_storyboard(
    storyboard: dict[str, Any],
    *,
    title: str = "",
    use_tex: bool = False,
) -> CompiledStoryboard:
    """Compile a validated storyboard into a single Manim scene file."""
    normalized = normalize_storyboard(storyboard, fallback_title=title)
    scenes = normalized["scenes"]
    source = SCENE_TEMPLATE.substitute(
        scenes=repr(scenes),
        title=repr(title or normalized["title"]),
        use_tex=repr(bool(use_tex)),
    )
    return CompiledStoryboard(
        source=source,
        spec=normalized,
        scene_count=len(scenes),
        duration_s=total_duration(normalized),
    )
