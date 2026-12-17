from __future__ import annotations

import time
from collections.abc import Iterator

import pytest
from fakes import (
    FakeSearch,
    fake_drafter_factory,
    fake_refiner_factory,
    fake_researcher_factory,
    fake_seo_factory,
)
from fastapi.testclient import TestClient

from bloggy.core.config import Config, Defaults
from bloggy.services.research import ResearchService


@pytest.fixture()
def run_client(app_client: TestClient) -> Iterator[TestClient]:
    app_client.app.state.research_service = ResearchService(
        config=Config(
            provider="anthropic",
            model="test-model",
            decision_model="",
            defaults=Defaults(auto_refine=False),
        ),
        search_factory=lambda config: FakeSearch(),
        researcher=fake_researcher_factory(),
        drafter=fake_drafter_factory(),
        seo=fake_seo_factory(),
        refiner=fake_refiner_factory(),
    )
    yield app_client


def wait_for_status(
    client: TestClient,
    run_id: int,
    status: str,
    headers: dict[str, str],
    timeout: float = 5.0,
) -> dict:
    deadline = time.time() + timeout
    body: dict = {}
    while time.time() < deadline:
        body = client.get(f"/api/v1/runs/{run_id}", headers=headers).json()
        if body["status"] == status:
            return body
        time.sleep(0.05)
    raise AssertionError(f"run {run_id} did not reach {status}: {body}")


def test_run_lifecycle_over_api(run_client: TestClient, auth: dict[str, str]) -> None:
    created = run_client.post(
        "/api/v1/runs",
        headers=auth,
        json={"topic": "prompt caching for agents"},
    )
    assert created.status_code == 201
    run_id = created.json()["id"]

    ready = wait_for_status(run_client, run_id, "research_ready", auth)
    assert ready["brief"]["thesis"].startswith("Stable prefixes")
    assert len(ready["sources"]) == 2
    assert ready["sources"][0]["url"] == "https://example.com/caching"

    accepted = run_client.post(f"/api/v1/runs/{run_id}/research/accept", headers=auth)
    assert accepted.status_code == 200
    assert accepted.json()["verdict"] == "accept"

    drafted = wait_for_status(run_client, run_id, "article_ready", auth)
    assert drafted["article"]["title"] == "Cache-safe prompt layouts"

    late_reject = run_client.post(
        f"/api/v1/runs/{run_id}/research/reject",
        headers=auth,
        json={"reasons": ["brief was thin"]},
    )
    assert late_reject.status_code == 200
    assert late_reject.json()["status"] == "research_rejected"
    assert late_reject.json()["article"] is not None


def test_reject_with_reasons_and_source_update(
    run_client: TestClient, auth: dict[str, str]
) -> None:
    created = run_client.post("/api/v1/runs", headers=auth, json={"topic": "topic"})
    run_id = created.json()["id"]
    ready = wait_for_status(run_client, run_id, "research_ready", auth)
    source_id = ready["sources"][0]["id"]

    updated = run_client.patch(
        f"/api/v1/runs/{run_id}/sources/{source_id}",
        headers=auth,
        json={"status": "rejected", "note": "Not primary"},
    )
    assert updated.status_code == 200
    assert updated.json()["status"] == "rejected"

    rejected = run_client.post(
        f"/api/v1/runs/{run_id}/research/reject",
        headers=auth,
        json={"reasons": ["Sources are weak"], "comment": "Find primary sources."},
    )
    assert rejected.status_code == 200
    assert rejected.json()["status"] == "research_rejected"
    assert rejected.json()["verdict_reason"] == "Sources are weak"


def test_upload_then_attach_to_run(run_client: TestClient, auth: dict[str, str]) -> None:
    uploaded = run_client.post(
        "/api/v1/uploads",
        headers=auth,
        files={"file": ("notes.md", b"My framing: cache-safe layouts.", "text/markdown")},
    )
    assert uploaded.status_code == 201
    body = uploaded.json()
    assert body["filename"] == "notes.md"
    assert body["size"] > 0

    created = run_client.post(
        "/api/v1/runs",
        headers=auth,
        json={"topic": "caching", "references": [body["path"]]},
    )
    assert created.status_code == 201
    assert created.json()["references"][0]["filename"] == "notes.md"
    assert created.json()["references"][0]["has_text"] is True


def test_upload_requires_auth_and_content(run_client: TestClient, auth: dict[str, str]) -> None:
    files = {"file": ("a.txt", b"x", "text/plain")}
    assert run_client.post("/api/v1/uploads", files=files).status_code == 401
    empty = {"file": ("empty.txt", b"", "text/plain")}
    assert run_client.post("/api/v1/uploads", headers=auth, files=empty).status_code == 400


def test_direct_draft_skips_gate(run_client: TestClient, auth: dict[str, str]) -> None:
    created = run_client.post(
        "/api/v1/runs",
        headers=auth,
        json={"topic": "prompt caching", "direct_draft": True},
    )
    assert created.status_code == 201
    run_id = created.json()["id"]

    ready = wait_for_status(run_client, run_id, "article_ready", auth)
    assert ready["verdict"] == "accept"
    assert "Stable prefixes" in ready["article"]["markdown"]


def test_delete_run_keeps_memory(run_client: TestClient, auth: dict[str, str]) -> None:
    created = run_client.post(
        "/api/v1/runs", headers=auth, json={"topic": "delete me", "direct_draft": True}
    )
    run_id = created.json()["id"]
    wait_for_status(run_client, run_id, "article_ready", auth)

    deleted = run_client.delete(f"/api/v1/runs/{run_id}", headers=auth)
    assert deleted.status_code == 200
    assert deleted.json()["deleted"] is True

    assert run_client.get(f"/api/v1/runs/{run_id}", headers=auth).status_code == 404
    listed = run_client.get("/api/v1/runs", headers=auth).json()["runs"]
    assert all(item["id"] != run_id for item in listed)


def test_article_feedback_and_costs(run_client: TestClient, auth: dict[str, str]) -> None:
    created = run_client.post(
        "/api/v1/runs", headers=auth, json={"topic": "topic", "direct_draft": True}
    )
    run_id = created.json()["id"]
    ready = wait_for_status(run_client, run_id, "article_ready", auth)
    assert ready["article"]["blocks"]
    assert ready["versions"]

    feedback = run_client.post(
        "/api/v1/feedback",
        headers=auth,
        json={
            "run_id": run_id,
            "target_type": "section",
            "target_id": ready["article"]["blocks"][0]["id"],
            "verdict": "note",
            "reasons": ["Too vague"],
            "comment": "Name the query in the heading.",
        },
    )
    assert feedback.status_code == 201

    rejected = run_client.post(
        f"/api/v1/runs/{run_id}/article/reject",
        headers=auth,
        json={"reasons": ["Lede is slow"], "comment": "Answer first."},
    )
    assert rejected.status_code == 200
    assert rejected.json()["status"] == "article_rejected"

    costs = run_client.get("/api/v1/costs", headers=auth)
    assert costs.status_code == 200
    assert costs.json()["totals"]["cost_usd"] > 0
    assert "drafter" in costs.json()["agents"]

    timeline = run_client.get("/api/v1/prompts/timeline", headers=auth)
    assert timeline.status_code == 200
    assert timeline.json()["commits"]


def test_versions_and_prompts_endpoints(run_client: TestClient, auth: dict[str, str]) -> None:
    created = run_client.post(
        "/api/v1/runs", headers=auth, json={"topic": "topic", "direct_draft": True}
    )
    run_id = created.json()["id"]
    wait_for_status(run_client, run_id, "article_ready", auth)

    versions = run_client.get(f"/api/v1/runs/{run_id}/versions", headers=auth)
    assert versions.status_code == 200
    assert versions.json()["versions"][0]["author"] == "drafter"

    fragments = run_client.get("/api/v1/prompts", headers=auth)
    assert fragments.status_code == 200
    assert "fragments" in fragments.json()


def test_export_article_endpoint(run_client: TestClient, auth: dict[str, str]) -> None:
    created = run_client.post(
        "/api/v1/runs", headers=auth, json={"topic": "topic", "direct_draft": True}
    )
    run_id = created.json()["id"]
    wait_for_status(run_client, run_id, "article_ready", auth)

    exported = run_client.get(f"/api/v1/runs/{run_id}/export", headers=auth)
    assert exported.status_code == 200
    assert exported.headers["content-type"].startswith("text/markdown")
    assert "attachment" in exported.headers["content-disposition"]
    assert exported.text.startswith("---\n")
    assert "bloggy:block" not in exported.text
    assert "```bloggy-storyboard" in exported.text

    assert run_client.get(f"/api/v1/runs/{run_id}/export").status_code == 401
    missing = run_client.get("/api/v1/runs/9999/export", headers=auth)
    assert missing.status_code == 404


def test_export_bundle_endpoint(run_client: TestClient, auth: dict[str, str]) -> None:
    import io
    import zipfile

    created = run_client.post(
        "/api/v1/runs", headers=auth, json={"topic": "topic", "direct_draft": True}
    )
    run_id = created.json()["id"]
    wait_for_status(run_client, run_id, "article_ready", auth)

    bundle = run_client.get(f"/api/v1/runs/{run_id}/export/bundle", headers=auth)
    assert bundle.status_code == 200
    assert bundle.headers["content-type"] == "application/zip"
    assert "attachment" in bundle.headers["content-disposition"]
    with zipfile.ZipFile(io.BytesIO(bundle.content)) as archive:
        names = set(archive.namelist())
        assert {"article.md", "storyboard.json", "metadata.json"} <= names
        article = archive.read("article.md").decode()
        assert article.startswith("---\n")
        assert "```bloggy-storyboard" in article
        assert "bloggy:block" not in article
        assert "Why order matters" in archive.read("storyboard.json").decode()

    assert run_client.get(f"/api/v1/runs/{run_id}/export/bundle").status_code == 401
    assert run_client.get("/api/v1/runs/9999/export/bundle", headers=auth).status_code == 404


def test_runs_require_auth(run_client: TestClient) -> None:
    assert run_client.get("/api/v1/runs").status_code == 401
    assert run_client.post("/api/v1/runs", json={"topic": "x"}).status_code == 401


def test_empty_topic_is_rejected(run_client: TestClient, auth: dict[str, str]) -> None:
    response = run_client.post("/api/v1/runs", headers=auth, json={"topic": "  "})
    assert response.status_code == 400


def test_list_runs(run_client: TestClient, auth: dict[str, str]) -> None:
    created = run_client.post("/api/v1/runs", headers=auth, json={"topic": "one"})
    wait_for_status(run_client, created.json()["id"], "research_ready", auth)
    listed = run_client.get("/api/v1/runs", headers=auth)
    assert listed.status_code == 200
    assert listed.json()["runs"][0]["topic"] == "one"


def test_accept_research_keeps_notes(run_client: TestClient, auth: dict[str, str]) -> None:
    created = run_client.post("/api/v1/runs", headers=auth, json={"topic": "topic"})
    run_id = created.json()["id"]
    wait_for_status(run_client, run_id, "research_ready", auth)
    accepted = run_client.post(
        f"/api/v1/runs/{run_id}/research/accept",
        headers=auth,
        json={"reasons": ["Lead with benchmarks"], "comment": "Numbers first."},
    )
    assert accepted.status_code == 200
    assert accepted.json()["verdict_reason"] == "Lead with benchmarks"
    detail = wait_for_status(run_client, run_id, "article_ready", auth)
    research_feedback = [
        row
        for row in detail["feedback"]
        if row["target_type"] == "research" and row["verdict"] == "accept"
    ]
    assert research_feedback
    assert research_feedback[0]["reasons"] == ["Lead with benchmarks"]
    assert research_feedback[0]["comment"] == "Numbers first."


def test_upload_rejects_dotdot_filename(run_client: TestClient, auth: dict[str, str]) -> None:
    response = run_client.post(
        "/api/v1/uploads",
        headers=auth,
        files={"file": ("..", b"hello", "text/plain")},
    )
    assert response.status_code == 201
    assert response.json()["filename"] == "upload"


def test_host_and_origin_headers_are_validated(app_client: TestClient) -> None:
    bad_host = app_client.get("/api/v1/profile", headers={"Host": "evil.example:7373"})
    assert bad_host.status_code == 400
    bad_origin = app_client.get(
        "/api/v1/profile",
        headers={"Host": "127.0.0.1:7373", "Origin": "https://evil.example"},
    )
    assert bad_origin.status_code == 403
    ok = app_client.get("/health", headers={"Host": "127.0.0.1:7373"})
    assert ok.status_code == 200


def test_feedback_api_exposes_decision_weight(
    run_client: TestClient, auth: dict[str, str]
) -> None:
    created = run_client.post("/api/v1/runs", headers=auth, json={"topic": "topic"})
    run_id = created.json()["id"]
    wait_for_status(run_client, run_id, "research_ready", auth)
    response = run_client.post(
        "/api/v1/feedback",
        headers=auth,
        json={
            "run_id": run_id,
            "target_type": "section",
            "target_id": "block-1",
            "verdict": "note",
            "comment": "Name the query in the heading.",
        },
    )
    assert response.status_code == 201
    row = response.json()
    assert row["weight_source"] == "heuristic"
    assert 0.1 <= row["weight"] <= 4.0
    assert row["weight_meta"]["rationale"]
    detail = run_client.get(f"/api/v1/runs/{run_id}", headers=auth).json()
    stored = [item for item in detail["feedback"] if item["id"] == row["id"]]
    assert stored
    assert stored[0]["weight"] == row["weight"]
    assert stored[0]["weight_source"] == "heuristic"


def test_config_reports_decision_model_status(
    app_client: TestClient, auth: dict[str, str], monkeypatch
) -> None:
    from bloggy.api import routes

    monkeypatch.setattr(
        routes,
        "get_key",
        lambda provider: "sk-or-test" if provider == "openrouter" else None,
    )
    body = app_client.get("/api/v1/config", headers=auth).json()
    assert body["decision_model"] == "liquid/d1.3"
    assert body["decision_model_ready"] is True
    monkeypatch.setattr(routes, "get_key", lambda provider: None)
    body = app_client.get("/api/v1/config", headers=auth).json()
    assert body["decision_model_ready"] is False


def test_voice_consent_can_be_set_from_the_api(
    app_client: TestClient, auth: dict[str, str]
) -> None:
    before = app_client.get("/api/v1/config", headers=auth).json()
    assert "voice_consent" in before
    updated = app_client.post(
        "/api/v1/config/voice-consent", headers=auth, json={"consent": not before["voice_consent"]}
    )
    assert updated.status_code == 200
    assert updated.json()["voice_consent"] is (not before["voice_consent"])
    connectors = app_client.get("/api/v1/connectors", headers=auth).json()
    assert connectors["voice_consent"] is (not before["voice_consent"])
    # restore
    app_client.post(
        "/api/v1/config/voice-consent", headers=auth, json={"consent": before["voice_consent"]}
    )
