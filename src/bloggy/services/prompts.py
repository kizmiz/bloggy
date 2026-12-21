"""Prompt store: fragments, assembly, commits, checkout and diffs."""

from __future__ import annotations

import difflib
import re
from typing import Any
from urllib.parse import urlsplit

from bloggy.agents.schemas import FragmentOperation, RefinementProposal
from bloggy.core.db import session_scope
from bloggy.core.models import DEFAULT_TENANT
from bloggy.core.repositories import (
    ArticleRepository,
    FeedbackRepository,
    PromptRepository,
    RunRepository,
    SourceRepository,
    feedback_to_dict,
)

SCOPE_RANK = {"global": 0, "category": 1, "tag": 2}
AGENT_ROLES = ("researcher", "drafter", "seo", "narrator")
# Rationale recorded on a version the editor wrote by hand. The refiner sees such
# instructions flagged `by_editor` and treats them as standing orders.
EDITOR_RATIONALE = "Written by the editor."


def _fragment_dict(  # type: ignore[no-untyped-def]
    fragment, version: int = 0, rationale: str = ""
) -> dict[str, Any]:
    return {
        "id": fragment.id,
        "scope_type": fragment.scope_type,
        "scope_value": fragment.scope_value,
        "agent_role": fragment.agent_role,
        "text": fragment.text,
        "version": version,
        "by_editor": rationale == EDITOR_RATIONALE,
    }


# Whole numbers in a rationale ("feedback 4", "(8, 9, 11)") but not parts of "1.03".
_CITED_ID = re.compile(r"(?<![\d.])\d+(?!\d|\.\d)")
MAX_UNCITED_DECISIONS = 5


def _decision_ids(rationale: str, provenance: list[int]) -> list[int]:
    """The decisions a revision came from.

    Early revisions recorded the whole batch the refiner looked at, so prefer the ids its
    rationale actually cites; a small batch is shown whole, a large uncited one not at all.
    """
    mentioned = {int(match) for match in _CITED_ID.findall(rationale or "")}
    cited = [item for item in provenance if item in mentioned]
    if cited:
        return cited
    return list(provenance) if len(provenance) <= MAX_UNCITED_DECISIONS else []


def _latest(repo: PromptRepository, fragment_id: int) -> tuple[int, str]:
    row = repo.latest_version_row(fragment_id)
    return (int(row.version or 0), row.rationale or "") if row is not None else (0, "")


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
                _fragment_dict(fragment, *_latest(repo, fragment.id))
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
            return [_fragment_dict(row, *_latest(repo, row.id)) for row in rows]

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
        text = (
            f"{base}\n\nLearned instructions, from the editor's own decisions on earlier "
            "articles. Where one conflicts with an instruction above, follow the learned one.\n"
            f"{learned}"
        )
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
        """Apply fragment operations and commit them; None when nothing actually changed.

        Instructions the editor wrote are standing orders: only the editor's own operations
        may revise or retire them, whatever a refiner proposes.
        """
        if not proposal.operations:
            return None
        before = self.snapshot()
        considered = set(provenance)

        def sources(operation: FragmentOperation) -> tuple[list[int], bool]:
            # The decisions the refiner named for this operation, else the whole batch.
            named = [item for item in operation.feedback_ids if item in considered]
            return (named, True) if named else (provenance, False)

        with session_scope() as session:
            repo = PromptRepository(session, self.tenant_id)
            for operation in proposal.operations:
                if (
                    operation.op in ("revise", "retire")
                    and operation.fragment_id
                    and operation.rationale != EDITOR_RATIONALE
                    and _latest(repo, operation.fragment_id)[1] == EDITOR_RATIONALE
                ):
                    continue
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
                        provenance=sources(operation)[0],
                        named_sources=sources(operation)[1],
                    )
                elif operation.op == "revise" and operation.fragment_id and operation.text.strip():
                    fragment = repo.fragment(operation.fragment_id)
                    if fragment is not None:
                        repo.revise_fragment(
                            fragment,
                            text=operation.text.strip(),
                            rationale=operation.rationale,
                            provenance=sources(operation)[0],
                            named_sources=sources(operation)[1],
                        )
                elif operation.op == "retire" and operation.fragment_id:
                    fragment = repo.fragment(operation.fragment_id)
                    if fragment is not None:
                        repo.retire_fragment(fragment)
        changes = _snapshot_changes(before, self.snapshot())
        if not changes:
            # Every operation was a no-op or protected: don't record an empty commit.
            return None
        commit = self.commit(proposal.message or "Refine instructions", tag=None)
        commit["changes"] = changes
        return commit

    def editor_change(
        self,
        *,
        op: str,
        fragment_id: int | None = None,
        text: str = "",
        agent_role: str = "drafter",
        scope_type: str = "global",
        scope_value: str = "",
    ) -> dict[str, Any]:
        """Apply one change the editor made by hand (add, revise or retire) as a commit."""
        text = (text or "").strip()
        role = (agent_role or "").strip().lower()
        if op == "add":
            if role not in AGENT_ROLES:
                raise ValueError(f"agent_role must be one of {', '.join(AGENT_ROLES)}")
            if not text:
                raise ValueError("Write the instruction before adding it.")
            message = f"Editor added an instruction for the {role}"
        elif op in ("revise", "retire"):
            with session_scope() as session:
                fragment = (
                    PromptRepository(session, self.tenant_id).fragment(int(fragment_id))
                    if fragment_id
                    else None
                )
                if fragment is None or not fragment.active:
                    raise LookupError(f"Instruction {fragment_id} not found")
                current, role = fragment.text, fragment.agent_role
            if op == "revise":
                if not text:
                    raise ValueError("An instruction cannot be empty; retire it instead.")
                if text == current.strip():
                    raise ValueError("The instruction already says that.")
            message = (
                f"Editor edited instruction #{fragment_id}"
                if op == "revise"
                else f"Editor retired instruction #{fragment_id}"
            )
        else:
            raise ValueError("op must be add, revise or retire")
        proposal = RefinementProposal(
            message=message,
            operations=[
                FragmentOperation(
                    op=op,
                    fragment_id=fragment_id,
                    scope_type=scope_type,
                    scope_value=scope_value,
                    agent_role=role,
                    text=text,
                    rationale=EDITOR_RATIONALE,
                )
            ],
        )
        commit = self.apply(proposal, provenance=[])
        assert commit is not None  # one validated operation always commits
        return commit

    def fragment_history(self, fragment_id: int) -> dict[str, Any]:
        """Why an instruction says what it says: each revision, its reason and decisions."""
        with session_scope() as session:
            repo = PromptRepository(session, self.tenant_id)
            fragment = repo.fragment(fragment_id)
            if fragment is None:
                raise LookupError(f"Instruction {fragment_id} not found")
            versions = repo.versions(fragment_id)
            # A revision that names its decisions is shown as recorded; only the early
            # ones, which stored the whole batch, are narrowed down from their rationale.
            wanted = {
                version.id: (
                    list(version.provenance or [])
                    if version.named_sources
                    else _decision_ids(version.rationale or "", list(version.provenance or []))
                )
                for version in versions
            }
            rows = FeedbackRepository(session, self.tenant_id).by_ids(
                sorted({item for ids in wanted.values() for item in ids})
            )
            titles: dict[int, str] = {}
            for run_id in {row.run_id for row in rows}:
                article = ArticleRepository(session, self.tenant_id).get_for_run(run_id)
                run = RunRepository(session, self.tenant_id).get(run_id, include_deleted=True)
                titles[run_id] = (article.title if article and article.title else "") or (
                    run.topic if run else ""
                )
            decisions = {
                row.id: {**feedback_to_dict(row), "run_title": titles.get(row.run_id, "")}
                for row in rows
            }
            # A source decision only means something next to the source it was about.
            source_repo = SourceRepository(session, self.tenant_id)
            for row in rows:
                if row.target_type != "source" or not str(row.target_id or "").isdigit():
                    continue
                source = source_repo.get(int(row.target_id))
                if source is not None:
                    decisions[row.id]["source"] = {
                        "title": source.title or "",
                        "url": source.url,
                        "domain": (urlsplit(source.url).hostname or "").removeprefix("www."),
                    }
            return {
                **_fragment_dict(fragment, *_latest(repo, fragment.id)),
                "active": bool(fragment.active),
                "versions": [
                    {
                        "version": version.version,
                        "text": version.text,
                        "by_editor": version.rationale == EDITOR_RATIONALE,
                        "rationale": (
                            "" if version.rationale == EDITOR_RATIONALE else version.rationale
                        ),
                        # Decisions deleted since (a source toggle undone) are simply absent.
                        "decisions": [
                            decisions[item] for item in wanted[version.id] if item in decisions
                        ],
                        "created_at": (
                            version.created_at.isoformat() if version.created_at else None
                        ),
                    }
                    for version in versions
                ],
            }

    def timeline(self, limit: int = 100) -> list[dict[str, Any]]:
        with session_scope() as session:
            repo = PromptRepository(session, self.tenant_id)
            commits = repo.commits(limit)
            by_id = {commit.id: list(commit.snapshot or []) for commit in commits}
            rows = []
            for commit in commits:
                snapshot = list(commit.snapshot or [])
                if commit.parent_id is None:
                    changes: list[dict[str, Any]] = []
                else:
                    parent_snapshot = by_id.get(commit.parent_id)
                    if parent_snapshot is None:
                        parent = repo.commit(commit.parent_id)
                        parent_snapshot = list(parent.snapshot or []) if parent else []
                    changes = _snapshot_changes(parent_snapshot, snapshot)
                counts = {"added": 0, "revised": 0, "retired": 0}
                for change in changes:
                    counts[change["op"]] = counts.get(change["op"], 0) + 1
                rows.append(
                    {
                        "id": commit.id,
                        "message": commit.message,
                        "tag": commit.tag,
                        "parent_id": commit.parent_id,
                        "fragments": len(snapshot),
                        "added": counts["added"],
                        "revised": counts["revised"],
                        "retired": counts["retired"],
                        "changes": changes,
                        "created_at": commit.created_at.isoformat() if commit.created_at else None,
                    }
                )
            return rows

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
                        # Going back to wording the editor wrote keeps it the editor's.
                        rationale=(
                            EDITOR_RATIONALE
                            if item.get("by_editor")
                            else f"Checked out commit {commit_id}"
                        ),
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


def _snapshot_changes(
    left: list[dict[str, Any]], right: list[dict[str, Any]]
) -> list[dict[str, Any]]:
    """Summarise what changed between two prompt snapshots as added/revised/retired."""
    left_by_id = {int(item.get("id", 0)): item for item in left}
    right_by_id = {int(item.get("id", 0)): item for item in right}
    changes: list[dict[str, Any]] = []
    for fragment_id in sorted(right_by_id):
        item = right_by_id[fragment_id]
        base = {
            "id": fragment_id,
            "agent_role": item.get("agent_role", ""),
            "scope_type": item.get("scope_type", "global"),
            "scope_value": item.get("scope_value", ""),
            "text": item.get("text", ""),
        }
        previous = left_by_id.get(fragment_id)
        if previous is None:
            changes.append({"op": "added", **base})
        elif previous.get("text", "") != item.get("text", ""):
            changes.append({"op": "revised", **base, "previous": previous.get("text", "")})
    for fragment_id in sorted(left_by_id):
        if fragment_id not in right_by_id:
            item = left_by_id[fragment_id]
            changes.append(
                {
                    "op": "retired",
                    "id": fragment_id,
                    "agent_role": item.get("agent_role", ""),
                    "scope_type": item.get("scope_type", "global"),
                    "scope_value": item.get("scope_value", ""),
                    "text": item.get("text", ""),
                }
            )
    return changes


def _snapshot_lines(snapshot: list[dict[str, Any]]) -> list[str]:
    lines = []
    for item in snapshot:
        scope = item.get("scope_type", "global")
        value = item.get("scope_value", "")
        role = item.get("agent_role")
        text = item.get("text", "")
        lines.append(f"[{scope}:{value}] {role} #{item.get('id')}: {text}\n")
    return lines
