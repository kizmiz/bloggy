"""Local fine-tuning dataset export from feedback and article history."""

from __future__ import annotations

import json
from typing import Any

from bloggy.core.db import session_scope
from bloggy.core.models import DEFAULT_TENANT
from bloggy.core.repositories import (
    ArticleRepository,
    FeedbackRepository,
    RunRepository,
    SnapshotRepository,
)
from bloggy.services.export import display_markdown

APPROVED_STATUSES = {"article_accepted", "published"}


def _approved(run, article) -> bool:  # type: ignore[no-untyped-def]
    if article is None:
        return False
    return article.status == "published" or run.status in APPROVED_STATUSES


def _turns(record: dict[str, Any]) -> tuple[str, str]:
    prompt = record.get("prompt", "")
    if record["type"] == "preference":
        return prompt, record.get("chosen", "")
    if record["type"] == "revision":
        previous = record.get("input", "")
        if previous:
            return f"{prompt}\n\nPrevious draft:\n{previous}", record.get("output", "")
        return prompt, record.get("output", "")
    return prompt, record.get("output", "")


def _format_record(record: dict[str, Any], fmt: str) -> str:
    user, assistant = _turns(record)
    if fmt == "anthropic":
        payload: dict[str, Any] = {
            "messages": [
                {"role": "user", "content": user},
                {"role": "assistant", "content": assistant},
            ],
            "type": record["type"],
            "run_id": record.get("run_id"),
        }
        if record.get("feedback"):
            payload["feedback"] = record["feedback"]
        if record.get("verdict"):
            payload["verdict"] = record["verdict"]
        if record["type"] == "preference":
            payload["chosen"] = record.get("chosen", "")
            payload["rejected"] = record.get("rejected", "")
        return json.dumps(payload, ensure_ascii=False)
    if fmt == "openai":
        system = record.get("system") or ""
        messages = []
        if system:
            messages.append({"role": "system", "content": system})
        messages.append({"role": "user", "content": user})
        messages.append({"role": "assistant", "content": assistant})
        payload = {
            "messages": messages,
            "type": record["type"],
            "run_id": record.get("run_id"),
        }
        if record.get("feedback"):
            payload["feedback"] = record["feedback"]
        if record.get("verdict"):
            payload["verdict"] = record["verdict"]
        if record["type"] == "preference":
            payload["chosen"] = record.get("chosen", "")
            payload["rejected"] = record.get("rejected", "")
        return json.dumps(payload, ensure_ascii=False)
    return json.dumps(record, ensure_ascii=False)


def build_dataset(
    *,
    fmt: str = "jsonl",
    status: str = "approved",
    tenant_id: str = DEFAULT_TENANT,
) -> dict[str, Any]:
    """Build instruction, revision and preference pairs locally."""
    if fmt not in ("jsonl", "anthropic", "openai"):
        raise ValueError("format must be jsonl, anthropic or openai")
    if status not in ("approved", "all"):
        raise ValueError("status must be approved or all")
    records: list[dict[str, Any]] = []
    approved_outputs: list[tuple[int, str, str, str]] = []
    rejected_outputs: list[tuple[int, str, str, list[str], str]] = []

    with session_scope() as session:
        runs = RunRepository(session, tenant_id).list(include_deleted=True, limit=500)
        article_repo = ArticleRepository(session, tenant_id)
        snapshot_repo = SnapshotRepository(session, tenant_id)
        feedback_repo = FeedbackRepository(session, tenant_id)
        for run in reversed(runs):
            article = article_repo.get_for_run(run.id)
            if article is None:
                continue
            output = display_markdown(article.markdown)
            snapshots = snapshot_repo.list_for_run(run.id)
            drafter_snapshot = next(
                (snap for snap in reversed(snapshots) if snap.agent == "drafter"), None
            )
            system = drafter_snapshot.text if drafter_snapshot else ""
            prompt = run.topic
            is_approved = _approved(run, article)
            if is_approved:
                approved_outputs.append((run.id, prompt, output, article.category or ""))
                if status == "approved" or status == "all":
                    records.append(
                        {
                            "type": "instruction",
                            "run_id": run.id,
                            "system": system,
                            "prompt": prompt,
                            "output": output,
                            "category": article.category or "",
                            "tags": article.tags or [],
                        }
                    )
                    versions = article_repo.versions(run.id)
                    feedback = feedback_repo.for_run(run.id)
                    reasons = [
                        reason
                        for row in feedback
                        for reason in (row.reasons or [])
                    ] or [row.comment for row in feedback if row.comment]
                    for previous, current in zip(versions, versions[1:], strict=False):
                        records.append(
                            {
                                "type": "revision",
                                "run_id": run.id,
                                "system": system,
                                "prompt": prompt,
                                "input": display_markdown(previous.markdown),
                                "output": display_markdown(current.markdown),
                                "feedback": reasons[:8],
                            }
                        )
            else:
                reasons = [
                    reason
                    for row in feedback_repo.for_run(run.id)
                    for reason in (row.reasons or [])
                ]
                if status == "all":
                    records.append(
                        {
                            "type": "instruction",
                            "run_id": run.id,
                            "system": system,
                            "prompt": prompt,
                            "output": output,
                            "verdict": (
                                "rejected"
                                if run.status == "article_rejected"
                                else "pending"
                            ),
                            "feedback": reasons[:8],
                            "category": article.category or "",
                            "tags": article.tags or [],
                        }
                    )
                if run.status == "article_rejected":
                    rejected_outputs.append(
                        (run.id, prompt, output, reasons, article.category or "")
                    )

    # Preference pairs: rejected draft vs an approved article on the same topic/category.
    if approved_outputs:
        for rejected_id, prompt, rejected, reasons, rejected_category in rejected_outputs:
            same_category = [
                item
                for item in approved_outputs
                if rejected_category and item[3] == rejected_category
            ]
            if not same_category:
                continue
            chosen = same_category[-1]
            records.append(
                {
                    "type": "preference",
                    "run_id": rejected_id,
                    "prompt": prompt,
                    "chosen": chosen[2],
                    "rejected": rejected,
                    "feedback": reasons[:8],
                }
            )

    counts: dict[str, int] = {}
    for record in records:
        counts[record["type"]] = counts.get(record["type"], 0) + 1
    if fmt in ("anthropic", "openai"):
        # Chat formats are used for supervised fine-tuning; never train on unapproved drafts.
        records = [
            record
            for record in records
            if not (record["type"] == "instruction" and record.get("verdict"))
        ]
        counts = {}
        for record in records:
            counts[record["type"]] = counts.get(record["type"], 0) + 1
    lines = [_format_record(record, fmt) for record in records]
    return {
        "format": fmt,
        "status": status,
        "counts": counts,
        "records": len(records),
        "jsonl": "\n".join(lines) + ("\n" if lines else ""),
    }
