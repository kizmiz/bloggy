"""Telegram bot client: pairing, commands, gate approvals and notifications."""

from __future__ import annotations

import logging
import os
import secrets
import threading
import time
from datetime import UTC, datetime, timedelta
from typing import Any

import httpx

from bloggy.core.config import Config, load_config
from bloggy.core.db import session_scope
from bloggy.core.models import DEFAULT_TENANT
from bloggy.core.repositories import (
    ChannelRepository,
    EventRepository,
    channel_to_dict,
)
from bloggy.core.secrets import get_key
from bloggy.services.audio import AudioService
from bloggy.services.research import InvalidState, NotFound, ResearchService
from bloggy.services.video import VideoService

log = logging.getLogger("bloggy.telegram")

PAIRING_TTL = timedelta(minutes=10)


def utcnow() -> datetime:
    return datetime.now(UTC)


class TelegramTransport:
    def __init__(self, token: str, *, base_url: str = "https://api.telegram.org") -> None:
        self.token = token
        self.base_url = base_url.rstrip("/")
        self._client = httpx.Client(timeout=40.0)

    def _call(self, method: str, payload: dict[str, Any] | None = None) -> dict[str, Any]:
        response = self._client.post(
            f"{self.base_url}/bot{self.token}/{method}", json=payload or {}
        )
        if response.status_code >= 400:
            raise RuntimeError(f"Telegram {response.status_code}: {response.text[:300]}")
        return response.json()

    def get_updates(self, offset: int, timeout: int = 25) -> list[dict[str, Any]]:
        body = self._call("getUpdates", {"offset": offset, "timeout": timeout})
        return body.get("result", [])

    def send_message(
        self, chat_id: str, text: str, reply_markup: dict | None = None
    ) -> dict[str, Any]:
        payload: dict[str, Any] = {
            "chat_id": chat_id,
            "text": text[:4096],
            "disable_web_page_preview": True,
        }
        if reply_markup:
            payload["reply_markup"] = reply_markup
        return self._call("sendMessage", payload)

    def answer_callback(self, callback_id: str, text: str = "") -> dict[str, Any]:
        return self._call("answerCallbackQuery", {"callback_query_id": callback_id, "text": text})


class TelegramService:
    def __init__(
        self,
        *,
        config: Config | None = None,
        tenant_id: str = DEFAULT_TENANT,
        research: ResearchService | None = None,
        video: VideoService | None = None,
        audio: AudioService | None = None,
        transport: Any | None = None,
        base_url: str = "http://127.0.0.1:7373",
    ) -> None:
        self.config = config or load_config()
        self.tenant_id = tenant_id
        self.research = research or ResearchService(config=self.config)
        self.video = video or VideoService(config=self.config)
        self.audio = audio or AudioService(config=self.config)
        self.transport = transport
        self._injected_transport = transport is not None
        self.base_url = base_url.rstrip("/")
        self._worker: threading.Thread | None = None
        self._worker_lock = threading.Lock()
        self._stop = threading.Event()

    # ---- pairing / status ----------------------------------------------

    def link(self) -> dict[str, Any]:
        if not self._injected_transport:
            if not get_key("telegram"):
                raise InvalidState(
                    "Telegram bot token is not configured. Run `bloggy init` or set "
                    "TELEGRAM_BOT_TOKEN."
                )
            self.start_worker()
        polling = bool(self._worker and self._worker.is_alive())
        code = secrets.token_hex(3).upper()
        expires = utcnow() + PAIRING_TTL
        with session_scope() as session:
            ChannelRepository(session, self.tenant_id).create_pairing(
                "telegram", code, expires
            )
        return {
            "code": code,
            "expires_at": expires.isoformat(),
            "bot": self.config.telegram_bot_username or None,
            "polling": polling,
            "instruction": f"Send /start {code} to your Telegram bot.",
        }

    def status(self) -> dict[str, Any]:
        token = bool(get_key("telegram"))
        if token and not self._injected_transport:
            self.start_worker()
        polling = bool(self._worker and self._worker.is_alive())
        with session_scope() as session:
            links = ChannelRepository(session, self.tenant_id).linked("telegram")
            rows = [channel_to_dict(link) for link in links]
        return {
            "token_configured": token,
            "polling": polling,
            "bot": self.config.telegram_bot_username or None,
            "linked": rows,
        }

    def unlink(self) -> dict[str, Any]:
        with session_scope() as session:
            count = ChannelRepository(session, self.tenant_id).unlink_all("telegram")
        return {"unlinked": count}

    def pair(self, chat_id: str, username: str | None, code: str) -> bool:
        code = code.strip().upper()
        if not code:
            return False
        with session_scope() as session:
            repo = ChannelRepository(session, self.tenant_id)
            link = repo.by_code("telegram", code)
            if link is None:
                return False
            expires = link.code_expires_at
            if expires is not None and expires.tzinfo is None:
                expires = expires.replace(tzinfo=UTC)
            if expires is not None and expires < utcnow():
                return False
            repo.link_chat(link, chat_id, username)
        return True

    def _linked_chats(self) -> list[str]:
        with session_scope() as session:
            links = ChannelRepository(session, self.tenant_id).linked("telegram")
            return [link.chat_id for link in links if link.chat_id]

    def _is_linked(self, chat_id: str) -> bool:
        with session_scope() as session:
            return ChannelRepository(session, self.tenant_id).is_linked("telegram", chat_id)

    def _send(self, chat_id: str, text: str, reply_markup: dict | None = None) -> dict:
        reply = {"chat_id": chat_id, "text": text, "reply_markup": reply_markup}
        if self.transport is not None:
            try:
                self.transport.send_message(chat_id, text, reply_markup)
            except Exception:  # noqa: BLE001 - bot delivery must not crash the daemon
                log.exception("Telegram send failed")
        return reply

    # ---- updates --------------------------------------------------------

    def handle_update(self, update: dict[str, Any]) -> list[dict[str, Any]]:
        if "callback_query" in update:
            return self._handle_callback(update["callback_query"])
        message = update.get("message") or update.get("edited_message")
        if not message:
            return []
        chat = message.get("chat") or {}
        chat_id = str(chat.get("id", ""))
        username = chat.get("username")
        text = (message.get("text") or "").strip()
        if not chat_id or not text:
            return []
        if text.startswith("/"):
            command, _, rest = text.partition(" ")
            command = command.split("@", 1)[0].lower()
            rest = rest.strip()
        else:
            command, rest = "", text

        if command == "/start":
            code = rest.split()[0] if rest else ""
            if code and self.pair(chat_id, username, code):
                return [self._send(chat_id, "Linked. Send /new <topic> to start a run.")]
            if self._is_linked(chat_id):
                return [self._send(chat_id, "Already linked. Send /new <topic>.")]
            return [self._send(chat_id, "Pairing code is invalid or expired.")]

        if not self._is_linked(chat_id):
            return []

        if command == "/new":
            if not rest:
                return [self._send(chat_id, "Usage: /new <topic>")]
            try:
                run = self.research.create_run(rest)
                self.research.start_async(run["id"])
                return [self._send(chat_id, f"Run #{run['id']} started: {rest}")]
            except Exception as exc:  # noqa: BLE001
                return [self._send(chat_id, f"Could not start: {exc}")]
        if command in ("/status", "/list"):
            runs = self.research.list_runs(limit=8)
            if not runs:
                return [self._send(chat_id, "No runs yet. Send /new <topic>.")]
            lines = [f"#{run['id']} {run['status']} {run['topic'][:60]}" for run in runs]
            return [self._send(chat_id, "\n".join(lines))]
        if command == "/show":
            if not rest.isdigit():
                return [self._send(chat_id, "Usage: /show <run_id>")]
            try:
                detail = self.research.get_run(int(rest))
            except Exception as exc:  # noqa: BLE001
                return [self._send(chat_id, f"Could not load: {exc}")]
            lines = [
                f"Run #{detail['id']} [{detail['status']}] {detail['topic']}",
                f"Open: {self.base_url}/#/research/{detail['id']}",
            ]
            if detail.get("article"):
                lines.append(f"Draft: {detail['article']['title']}")
                if detail["article"].get("summary"):
                    lines.append(detail["article"]["summary"])
            return [self._send(chat_id, "\n".join(lines))]
        if command == "/feedback":
            run_part, _, comment = rest.partition(" ")
            if not run_part.isdigit() or not comment.strip():
                return [self._send(chat_id, "Usage: /feedback <run_id> <note>")]
            try:
                self.research.submit_feedback(
                    int(run_part),
                    target_type="article",
                    target_id=None,
                    verdict="note",
                    comment=comment.strip(),
                )
                return [self._send(chat_id, f"Feedback recorded on run #{run_part}.")]
            except Exception as exc:  # noqa: BLE001
                return [self._send(chat_id, f"Could not record: {exc}")]
        if command == "/refine":
            if not rest.isdigit():
                return [self._send(chat_id, "Usage: /refine <run_id>")]
            self.research.refine_async(int(rest), "telegram", force=True)
            return [self._send(chat_id, f"Refinement queued for run #{rest}.")]
        if command == "/video":
            if not rest.isdigit():
                return [self._send(chat_id, "Usage: /video <run_id>")]
            try:
                self.video.start_render(int(rest))
                return [self._send(chat_id, f"Video queued for run #{rest}.")]
            except Exception as exc:  # noqa: BLE001
                return [self._send(chat_id, f"Could not render: {exc}")]
        if command == "/audio":
            if not rest.isdigit():
                return [self._send(chat_id, "Usage: /audio <run_id>")]
            try:
                self.audio.start_synthesis(int(rest))
                return [self._send(chat_id, f"Audio queued for run #{rest}.")]
            except Exception as exc:  # noqa: BLE001
                return [self._send(chat_id, f"Could not synthesize: {exc}")]
        return [
            self._send(
                chat_id,
                "Commands: /new <topic>, /status, /list, /show <id>, /feedback <id> <note>, "
                "/refine <id>, /video <id>, /audio <id>",
            )
        ]

    def _handle_callback(self, callback: dict[str, Any]) -> list[dict[str, Any]]:
        message = callback.get("message") or {}
        chat_id = str((message.get("chat") or {}).get("id", ""))
        if not chat_id or not self._is_linked(chat_id):
            return []
        data = str(callback.get("data") or "")
        if self.transport is not None and callback.get("id"):
            try:
                self.transport.answer_callback(str(callback["id"]))
            except Exception:  # noqa: BLE001
                pass
        parts = data.split(":")
        try:
            if len(parts) >= 4 and parts[0] == "gate":
                target, action, run_id = parts[1], parts[2], int(parts[3])
                if target == "research":
                    self.research.decide_research(run_id, action)
                elif target == "article":
                    self.research.decide_article(run_id, action)
                else:
                    return []
                return [self._send(chat_id, f"{target.capitalize()} {action}ed for run #{run_id}.")]
            if len(parts) >= 4 and parts[0] == "fb":
                target, run_id, index = parts[1], int(parts[2]), int(parts[3])
                detail = self.research.get_run(run_id)
                if target == "research":
                    suggestions = (detail.get("brief") or {}).get("suggested_feedback") or []
                else:
                    reviews = ((detail.get("article") or {}).get("seo_review") or {}).get(
                        "reviews"
                    ) or []
                    suggestions = (reviews[-1].get("suggested_feedback") or []) if reviews else []
                if index < 0 or index >= len(suggestions):
                    return []
                label = suggestions[index].get("label") or "Needs work"
                if target == "research":
                    self.research.decide_research(run_id, "reject", reasons=[label])
                elif target == "article":
                    self.research.decide_article(run_id, "reject", reasons=[label])
                else:
                    return []
                return [self._send(chat_id, f"Rejected with: {label}")]
        except (InvalidState, NotFound, ValueError) as exc:
            return [self._send(chat_id, f"Could not apply: {exc}")]
        return []

    # ---- notifications --------------------------------------------------

    def notify_event(self, event: dict[str, Any]) -> list[dict[str, Any]]:
        event_type = event.get("type", "")
        run_id = event.get("entity_id")
        payload = event.get("payload") or {}
        if event_type not in (
            "research.ready",
            "article.ready",
            "video.ready",
            "audio.ready",
            "run.failed",
            "draft.failed",
            "video.failed",
            "audio.failed",
            "publish.failed",
            "proposals.generated",
        ):
            return []
        chats = self._linked_chats()
        if not chats or not run_id:
            return []
        try:
            detail = self.research.get_run(int(run_id))
        except Exception:  # noqa: BLE001
            detail = {"id": run_id, "topic": "", "status": ""}
        keyboard = None
        if event_type == "research.ready":
            if detail.get("status") != "research_ready":
                state = {
                    "research_rejected": "brief rejected",
                    "research_accepted": "brief accepted",
                    "drafting": "drafting started",
                    "seo_review": "drafting started",
                    "article_ready": "draft ready",
                }.get(str(detail.get("status")), str(detail.get("status") or "updated"))
                text = f"Research done for run #{run_id}: {detail.get('topic', '')} ({state})."
            else:
                suggestions = (detail.get("brief") or {}).get("suggested_feedback") or []
                text = f"Research ready for run #{run_id}: {detail.get('topic', '')}"
                keyboard = self._gate_keyboard(int(run_id), "research", suggestions)
        elif event_type == "article.ready":
            title = (detail.get("article") or {}).get("title") or detail.get("topic", "")
            text = f"Draft ready for run #{run_id}: {title}"
            reviews = ((detail.get("article") or {}).get("seo_review") or {}).get(
                "reviews"
            ) or []
            suggestions = (reviews[-1].get("suggested_feedback") or []) if reviews else []
            keyboard = self._gate_keyboard(int(run_id), "article", suggestions)
        elif event_type == "video.ready":
            text = f"Video ready for run #{run_id}."
        elif event_type == "audio.ready":
            text = f"Audio ready for run #{run_id}."
        elif event_type in ("run.failed", "draft.failed", "video.failed", "audio.failed"):
            label = event_type.replace(".", " ").title()
            text = f"{label} for run #{run_id}: {payload.get('error', '')}"
        elif event_type == "publish.failed":
            text = f"Publishing failed for run #{run_id}: {payload.get('error', '')}"
        else:
            text = f"New edit proposals for run #{run_id}: {payload.get('count', 0)}"
        replies = []
        for chat_id in chats:
            replies.append(self._send(chat_id, text, keyboard))
        return replies

    @staticmethod
    def _gate_keyboard(
        run_id: int, target: str, suggestions: list[dict[str, Any]]
    ) -> dict[str, Any]:
        rows: list[list[dict[str, str]]] = [
            [
                {"text": "Accept", "callback_data": f"gate:{target}:accept:{run_id}"},
                {"text": "Reject", "callback_data": f"gate:{target}:reject:{run_id}"},
            ]
        ]
        chips = []
        for index, item in enumerate(suggestions[:3]):
            label = str(item.get("label") or "Needs work")[:28]
            chips.append({"text": label, "callback_data": f"fb:{target}:{run_id}:{index}"})
        if chips:
            rows.append(chips)
        return {"inline_keyboard": rows}

    # ---- long-poll worker ----------------------------------------------

    def start_worker(self) -> bool:
        if os.environ.get("BLOGGY_DISABLE_TELEGRAM"):
            return False
        if self._injected_transport:
            return False
        with self._worker_lock:
            token = get_key("telegram")
            if not token:
                return False
            current_token = getattr(self.transport, "token", None)
            if (
                self._worker is not None
                and self._worker.is_alive()
                and current_token == token
            ):
                return True
            if self._worker is not None and self._worker.is_alive():
                self._stop.set()
                self._worker.join(timeout=2)
            self.transport = TelegramTransport(token)
            stop_event = threading.Event()
            self._stop = stop_event
            self._worker = threading.Thread(
                target=self._run_worker, args=(stop_event,), daemon=True
            )
            self._worker.start()
            return True

    def stop_worker(self) -> None:
        self._stop.set()

    def _run_worker(self, stop_event: threading.Event | None = None) -> None:
        stop = stop_event or self._stop
        offset = 0
        with session_scope() as session:
            last_event = EventRepository(session, self.tenant_id).latest_id()
        last_event_poll = time.monotonic()
        while not stop.is_set():
            try:
                updates = self.transport.get_updates(offset, timeout=10)
                for update in updates:
                    offset = max(offset, int(update.get("update_id", 0)) + 1)
                    self.handle_update(update)
            except Exception as exc:  # noqa: BLE001 - network hiccups must not kill the worker
                message = str(exc)
                if "Telegram 401" in message:
                    log.warning("Telegram token rejected; stopping bot worker")
                    break
                if "Telegram 409" in message:
                    log.warning("Telegram conflict (another poller); backing off")
                    time.sleep(10)
                log.warning("Telegram poll failed: %s", message[:200])
                time.sleep(5)
            if not stop.is_set() and time.monotonic() - last_event_poll >= 2:
                last_event_poll = time.monotonic()
                try:
                    with session_scope() as session:
                        events = EventRepository(session, self.tenant_id).since(last_event)
                    for event in events:
                        last_event = event.id
                        self.notify_event(
                            {
                                "type": event.type,
                                "entity_id": event.entity_id,
                                "payload": event.payload or {},
                            }
                        )
                except Exception:  # noqa: BLE001
                    log.exception("Telegram event notification failed")
