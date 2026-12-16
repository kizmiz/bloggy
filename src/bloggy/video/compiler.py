"""Constrained storyboard → Manim scene compiler.

Only this fixed template generates Python. Model output is treated as data
(strings, numbers, lists) and embedded as literals, never executed as code.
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
    '''from manim import *

SCENES = $scenes
TITLE = $title
USE_TEX = $use_tex


def _wrap(text, width=54):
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
    return lines[:6]


class BloggyExplainer(Scene):
    def construct(self):
        if TITLE:
            title = Text(TITLE, font_size=42, weight=BOLD)
            title.move_to(ORIGIN)
            self.play(FadeIn(title, shift=UP * 0.25), run_time=0.8)
            self.wait(1.0)
            self.play(FadeOut(title), run_time=0.5)

        for scene in SCENES:
            group = VGroup()
            heading = Text(scene["heading"], font_size=40, weight=BOLD)
            heading.to_edge(UP, buff=0.6)
            group.add(heading)

            body_items = []
            for equation in scene.get("equations", [])[:4]:
                if USE_TEX:
                    body_items.append(MathTex(equation, font_size=38))
                else:
                    body_items.append(Text(equation, font_size=28))
            if scene.get("visual"):
                body_items.append(
                    Text(" ".join(_wrap(scene["visual"], 46)), font_size=24)
                )
            if body_items:
                body = VGroup(*body_items).arrange(DOWN, buff=0.35)
                body.move_to(ORIGIN)
                group.add(body)

            narration_lines = _wrap(scene.get("narration", ""), 58)
            if narration_lines and narration_lines[0]:
                caption = Text(
                    "\\n".join(narration_lines), font_size=22, line_spacing=1.2
                )
                caption.to_edge(DOWN, buff=0.45)
                group.add(caption)

            self.play(FadeIn(group, shift=UP * 0.25), run_time=0.9)
            self.wait(max(0.5, float(scene.get("duration", 4)) - 1.4))
            self.play(FadeOut(group), run_time=0.5)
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
