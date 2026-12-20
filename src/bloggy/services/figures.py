"""Figures: the images the drafter asks for, made by an image model or drawn with Manim.

The drafter lists each figure it wants (``ArticleDraft.figures``) and places it in the
markdown as ``![alt](figure:<key>)``. This service makes them once the draft is ready:
``image`` figures go to the OpenRouter image model (``config.image_model``, by default
``meta/muse-image-2``); ``manim`` figures are drawn from a storyboard-style scene as a
still on the same canvas as the explainer video.
"""

from __future__ import annotations

import logging
import shutil
import threading
from collections.abc import Callable
from typing import Any

from bloggy.agents.usage import USAGE_LOCK, merge_usage
from bloggy.core.assets import LocalAssetStore, get_asset_store
from bloggy.core.config import Config, load_config
from bloggy.core.db import session_scope
from bloggy.core.jsonutil import jsonable
from bloggy.core.models import DEFAULT_TENANT
from bloggy.core.repositories import (
    EventRepository,
    FigureRepository,
    RunRepository,
    figure_to_dict,
)
from bloggy.providers.images import ImageError, get_image_client
from bloggy.services.export import (
    FIGURE_MEDIA_TYPES,
    FIGURE_REF,
    figure_keys_in,
    resolve_figure_refs,
)
from bloggy.services.research import InvalidState, NotFound

log = logging.getLogger("bloggy.figures")

__all__ = ["FIGURE_REF", "FigureService", "figure_keys_in", "resolve_figure_refs"]


def _total_cost(agent_usage: dict[str, Any] | None) -> float:
    return sum(
        float((value or {}).get("cost_usd") or 0)
        for agent, value in (agent_usage or {}).items()
        if agent not in ("refiner", "weigher")
    )


class FigureService:
    def __init__(
        self,
        *,
        config: Config | None = None,
        tenant_id: str = DEFAULT_TENANT,
        assets: LocalAssetStore | None = None,
        image_client_factory: Callable[[], Any] | None = None,
        renderer: Any | None = None,
    ) -> None:
        self._config_is_default = config is None
        self.config = config or load_config()
        self.tenant_id = tenant_id
        self.assets = assets or get_asset_store(self.config)
        self.image_client_factory = image_client_factory or get_image_client
        self._renderer = renderer
        self._lock = threading.Lock()
        self._active: set[int] = set()
        # One figure at a time: Manim renders are heavy and image calls cost money.
        self._work = threading.Lock()

    @property
    def renderer(self) -> Any:
        if self._renderer is None:
            from bloggy.video.renderer import ManimRenderer

            self._renderer = ManimRenderer()
        return self._renderer

    def _refresh_config(self) -> None:
        if self._config_is_default:
            self.config = load_config()

    # ---- reads ----------------------------------------------------------

    def list(self, run_id: int) -> list[dict]:
        with session_scope() as session:
            return [
                figure_to_dict(row)
                for row in FigureRepository(session, self.tenant_id).list_for_run(run_id)
            ]

    def file_path(self, run_id: int, key: str) -> tuple[str, str]:
        with session_scope() as session:
            row = FigureRepository(session, self.tenant_id).get(run_id, key)
            asset_key = row.asset_key if row else None
        if not asset_key or not self.assets.exists(asset_key):
            raise NotFound(f"Figure {key} of run {run_id} has no image yet")
        ext = asset_key.rsplit(".", 1)[-1].lower()
        return self.assets.location(asset_key), FIGURE_MEDIA_TYPES.get(ext, "image/png")

    # ---- generation -----------------------------------------------------

    def on_article_ready(self, run_id: int) -> None:
        """Hook for the research service: make the figures a fresh draft asked for."""
        self._refresh_config()
        if not self.config.defaults.auto_figures:
            return
        self.generate_async(run_id)

    def generate_async(self, run_id: int) -> None:
        with self._lock:
            if run_id in self._active:
                return
            self._active.add(run_id)
        thread = threading.Thread(target=self._generate_worker, args=(run_id,), daemon=True)
        thread.start()

    def _generate_worker(self, run_id: int) -> None:
        try:
            # Loop until nothing is pending, so a regenerate queued mid-run is not lost.
            while True:
                with session_scope() as session:
                    pending = [
                        row.key
                        for row in FigureRepository(session, self.tenant_id).list_for_run(run_id)
                        if row.status == "pending"
                    ]
                if not pending:
                    return
                for key in pending:
                    self.generate_one(run_id, key)
        except Exception:  # noqa: BLE001 - a broken figure must never take the daemon down
            log.exception("Figure generation failed for run %s", run_id)
        finally:
            with self._lock:
                self._active.discard(run_id)

    def generate_one(self, run_id: int, key: str) -> dict:
        """Make one figure now. Failures are recorded on the figure, not raised."""
        self._refresh_config()
        with self._work:
            with session_scope() as session:
                repo = FigureRepository(session, self.tenant_id)
                row = repo.get(run_id, key)
                if row is None:
                    raise NotFound(f"Figure {key} not found on run {run_id}")
                attempt = (row.attempts or 0) + 1
                repo.update(row, status="generating", attempts=attempt, error=None)
                engine = row.engine
                prompt = row.prompt
                aspect_ratio = row.aspect_ratio or "16:9"
                scene = dict(row.scene or {})
                alt = row.alt
                run = RunRepository(session, self.tenant_id).get(run_id)
                spent = _total_cost(run.agent_usage if run else None)
            try:
                if engine == "manim":
                    data, ext, model, cost = self._draw_manim(scene, alt)
                else:
                    cap = self.config.defaults.cost_cap_usd
                    if spent >= cap:
                        raise InvalidState(
                            f"The run reached its ${cap:.2f} cost cap, so no image was generated."
                        )
                    data, ext, model, cost = self._generate_image(prompt, aspect_ratio)
                asset_key = f"figures/{run_id}/{key}-{attempt}.{ext}"
                self.assets.put(asset_key, data)
            except Exception as exc:  # noqa: BLE001 - recorded on the figure
                message = str(exc) or exc.__class__.__name__
                with session_scope() as session:
                    repo = FigureRepository(session, self.tenant_id)
                    row = repo.get(run_id, key)
                    if row is not None:
                        row = repo.update(row, status="failed", error=message[:2000])
                    EventRepository(session, self.tenant_id).append(
                        "figure.failed",
                        entity="run",
                        entity_id=str(run_id),
                        payload={"key": key, "engine": engine, "error": message[:300]},
                    )
                    return figure_to_dict(row) if row is not None else {}
            if cost:
                self._record_usage(run_id, cost)
            with session_scope() as session:
                repo = FigureRepository(session, self.tenant_id)
                row = repo.get(run_id, key)
                if row is None:
                    return {}
                row = repo.update(
                    row,
                    status="ready",
                    asset_key=asset_key,
                    model=model,
                    cost_usd=round(float(row.cost_usd or 0) + cost, 6),
                    error=None,
                )
                EventRepository(session, self.tenant_id).append(
                    "figure.ready",
                    entity="run",
                    entity_id=str(run_id),
                    payload={"key": key, "engine": engine, "cost_usd": round(cost, 6)},
                )
                return figure_to_dict(row)

    def regenerate(self, run_id: int, key: str, *, prompt: str | None = None) -> dict:
        """Make a figure again, optionally with a new prompt (image figures)."""
        with session_scope() as session:
            repo = FigureRepository(session, self.tenant_id)
            row = repo.get(run_id, key)
            if row is None:
                raise NotFound(f"Figure {key} not found on run {run_id}")
            if row.status == "generating":
                raise InvalidState(f"Figure {key} is already being made.")
            fields: dict[str, Any] = {"status": "pending", "error": None}
            if prompt is not None and prompt.strip():
                if row.engine != "image":
                    raise ValueError("Only image figures take a prompt; Manim figures redraw.")
                fields["prompt"] = prompt.strip()
            row = repo.update(row, **fields)
            result = figure_to_dict(row)
        self.generate_async(run_id)
        return result

    def recover_incomplete(self) -> int:
        """Figures interrupted by a restart go back in the queue and are made again."""
        with session_scope() as session:
            repo = FigureRepository(session, self.tenant_id)
            rows = repo.stuck()
            runs = {row.run_id for row in rows}
            for row in rows:
                repo.update(row, status="pending")
        for run_id in runs:
            self.generate_async(run_id)
        return len(rows)

    # ---- engines --------------------------------------------------------

    def _generate_image(self, prompt: str, aspect_ratio: str) -> tuple[bytes, str, str, float]:
        if not prompt.strip():
            raise ImageError("This figure has no prompt to generate from.")
        model = (self.config.image_model or "").strip() or "meta/muse-image-2"
        client = self.image_client_factory()
        result = client.generate(prompt, model=model, aspect_ratio=aspect_ratio)
        return result.data, result.extension, result.model, float(result.cost_usd or 0.0)

    def _draw_manim(self, scene: dict[str, Any], alt: str) -> tuple[bytes, str, str, float]:
        from bloggy.video.compiler import compile_storyboard
        from bloggy.video.renderer import tex_available

        if not scene:
            raise InvalidState("This Manim figure has no scene to draw.")
        scene = {**scene}
        if not (scene.get("visual") or scene.get("narration")):
            scene["visual"] = alt or scene.get("heading") or "figure"
        compiled = compile_storyboard(
            {"scenes": [scene], "title": ""}, use_tex=tex_available(), still=True
        )
        output = self.renderer.render(
            source=compiled.source,
            quality="final",
            timeout=float(min(self.config.defaults.video_timeout_s, 600)),
            cancel=lambda: False,
            config_quality="1080p15",
            still=True,
        )
        try:
            data = output.path.read_bytes()
        finally:
            if output.work_dir is not None:
                shutil.rmtree(output.work_dir, ignore_errors=True)
        return data, "png", "manim", 0.0

    def _record_usage(self, run_id: int, cost: float) -> None:
        with USAGE_LOCK, session_scope() as session:
            run = RunRepository(session, self.tenant_id).get(run_id)
            if run is None:
                return
            agent_usage = dict(run.agent_usage or {})
            agent_usage["images"] = jsonable(
                merge_usage(agent_usage.get("images"), {"cost_usd": cost, "total_tokens": 0})
            )
            RunRepository(session, self.tenant_id).update(
                run,
                agent_usage=jsonable(agent_usage),
                usage=jsonable(merge_usage(*agent_usage.values())),
            )
