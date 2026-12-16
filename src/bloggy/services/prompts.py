"""Prompt store: fragments, assembly, commits, checkout and diffs."""

from __future__ import annotations

import difflib
from typing import Any

from bloggy.agents.schemas import RefinementProposal
from bloggy.core.db import session_scope
from bloggy.core.models import DEFAULT_TENANT
from bloggy.core.repositories import PromptRepository

SCOPE_RANK = {"global": 0, "category": 1, "tag": 2}


def _fragment_dict(fragment, version: int = 0) -> dict[str, Any]:  # type: ignore[no-untyped-def]
    return {
        "id": fragment.id,
        "scope_type": fragment.scope_type,
        "scope_value": fragment.scope_value,
        "agent_role": fragment.agent_role,
        "text": fragment.text,
        "version": version,
    }


class PromptStore:
    def __init__(self, tenant_id: str = DEFAULT_TENANT) -> None:
        self.tenant_id = tenant_id

    def ensure_initial(self) -> None:
        with session_scope() as session:
            repo = PromptRepository(session, self.tenant_id)
            if repo.latest_commit() is None:
                repo.add_commit(message="Initial instructions", snapshot=[])

    def snapshot(self) -> list[dict[str, Any]]:
        with session_scope() as session:
            repo = PromptRepository(session, self.tenant_id)
            return [
                _fragment_dict(fragment, repo.latest_version(fragment.id))
                for fragment in repo.fragments(active_only=True)
            ]

    def active_for(
        self,
        agent_role: str,
        category: str | None = None,
        tags: list[str] | None = None,
    ) -> list[dict[str, Any]]:
        category_key = (category or "").strip().casefold()
        tag_keys = {tag.strip().casefold() for tag in (tags or []) if tag.strip()}
        with session_scope() as session:
            repo = PromptRepository(session, self.tenant_id)
            rows = [
                fragment
                for fragment in repo.fragments(active_only=True)
                if fragment.agent_role == agent_role
                and (
                    agent_role == "researcher"
                    or fragment.scope_type == "global"
                    or (
                        fragment.scope_type == "category"
                        and fragment.scope_value.strip().casefold() == category_key
                        and bool(category_key)
                    )
                    or (
                        fragment.scope_type == "tag"
                        and fragment.scope_value.strip().casefold() in tag_keys
                    )
                )
            ]
            rows.sort(key=lambda item: (SCOPE_RANK.get(item.scope_type, 9), item.id))
            return [_fragment_dict(row, repo.latest_version(row.id)) for row in rows]

    def assemble(
        self,
        base: str,
        agent_role: str,
        category: str | None = None,
        tags: list[str] | None = None,
    ) -> tuple[str, list[int]]:
        fragments = self.active_for(agent_role, category, tags)
        if not fragments:
            return base, []
        learned = "\n".join(f"- {fragment['text']}" for fragment in fragments)
        text = f"{base}\n\nLearned instructions (from editor decisions):\n{learned}"
        return text, [int(fragment["id"]) for fragment in fragments]

    def commit(
        self,
        message: str,
        *,
        tag: str | None = None,
    ) -> dict[str, Any]:
        with session_scope() as session:
            repo = PromptRepository(session, self.tenant_id)
            latest = repo.latest_commit()
            commit = repo.add_commit(
                message=message,
                snapshot=self.snapshot(),
                parent_id=latest.id if latest else None,
                tag=tag,
            )
            return {
                "id": commit.id,
                "message": commit.message,
                "tag": commit.tag,
                "parent_id": commit.parent_id,
                "created_at": commit.created_at.isoformat() if commit.created_at else None,
            }

    def apply(self, proposal: RefinementProposal, provenance: list[int]) -> dict[str, Any] | None:
        if not proposal.operations:
            return None
        with session_scope() as session:
            repo = PromptRepository(session, self.tenant_id)
            for operation in proposal.operations:
                if operation.op == "add" and operation.text.strip():
                    scope_type = (operation.scope_type or "global").strip().lower()
                    scope_value = (operation.scope_value or "").strip()
                    if (
                        operation.agent_role == "researcher"
                        or scope_type not in ("global", "category", "tag")
                        or (scope_type != "global" and not scope_value)
                    ):
                        scope_type, scope_value = "global", ""
                    repo.create_fragment(
                        scope_type=scope_type,
                        scope_value=scope_value,
                        agent_role=operation.agent_role,
                        text=operation.text.strip(),
                        rationale=operation.rationale,
                        provenance=provenance,
                    )
                elif operation.op == "revise" and operation.fragment_id and operation.text.strip():
                    fragment = repo.fragment(operation.fragment_id)
                    if fragment is not None:
                        repo.revise_fragment(
                            fragment,
                            text=operation.text.strip(),
                            rationale=operation.rationale,
                            provenance=provenance,
                        )
                elif operation.op == "retire" and operation.fragment_id:
                    fragment = repo.fragment(operation.fragment_id)
                    if fragment is not None:
                        repo.retire_fragment(fragment)
        return self.commit(proposal.message or "Refine instructions", tag=None)

    def timeline(self, limit: int = 100) -> list[dict[str, Any]]:
        with session_scope() as session:
            repo = PromptRepository(session, self.tenant_id)
            return [
                {
                    "id": commit.id,
                    "message": commit.message,
                    "tag": commit.tag,
                    "parent_id": commit.parent_id,
                    "fragments": len(commit.snapshot or []),
                    "created_at": commit.created_at.isoformat() if commit.created_at else None,
                }
                for commit in repo.commits(limit)
            ]

    def checkout(self, commit_id: int) -> dict[str, Any]:
        with session_scope() as session:
            repo = PromptRepository(session, self.tenant_id)
            target = repo.commit(commit_id)
            if target is None:
                raise LookupError(f"Commit {commit_id} not found")
            wanted = {int(item["id"]): item for item in target.snapshot or []}
            for fragment in repo.fragments(active_only=True):
                if fragment.id not in wanted:
                    repo.retire_fragment(fragment)
            for fragment_id, item in wanted.items():
                fragment = repo.fragment(fragment_id)
                if fragment is None:
                    continue
                if not fragment.active or fragment.text != item.get("text", ""):
                    fragment.active = True
                    repo.revise_fragment(
                        fragment,
                        text=item.get("text", ""),
                        rationale=f"Checked out commit {commit_id}",
                    )
        return self.commit(f"Checkout commit {commit_id}")

    def tag(self, commit_id: int, name: str) -> dict[str, Any]:
        with session_scope() as session:
            repo = PromptRepository(session, self.tenant_id)
            commit = repo.commit(commit_id)
            if commit is None:
                raise LookupError(f"Commit {commit_id} not found")
            repo.set_tag(commit, name)
            return {"id": commit.id, "tag": name}

    def diff(self, a: int, b: int) -> str:
        with session_scope() as session:
            repo = PromptRepository(session, self.tenant_id)
            left = repo.commit(a)
            right = repo.commit(b)
            if left is None or right is None:
                raise LookupError("Commit not found")
            left_lines = _snapshot_lines(left.snapshot or [])
            right_lines = _snapshot_lines(right.snapshot or [])
        return "".join(
            difflib.unified_diff(
                left_lines,
                right_lines,
                fromfile=f"commit-{a}",
                tofile=f"commit-{b}",
            )
        )


def _snapshot_lines(snapshot: list[dict[str, Any]]) -> list[str]:
    lines = []
    for item in snapshot:
        scope = item.get("scope_type", "global")
        value = item.get("scope_value", "")
        role = item.get("agent_role")
        text = item.get("text", "")
        lines.append(f"[{scope}:{value}] {role} #{item.get('id')}: {text}\n")
    return lines
