"""Workflow durability: a pending approval must survive an application restart."""

from __future__ import annotations

import uuid

from sqlalchemy import select

from app.core.config import get_settings
from app.database.session import session_scope
from app.models import Project, WorkflowCheckpoint
from app.models.enums import ProjectStatus, WorkflowStatus
from app.workflows import checkpointer, runner
from app.workflows.checkpointer import create_postgres_saver
from app.workflows.reel_graph import build_graph
from tests.conftest import auth
from tests.test_api import BRIEF

API = "/api/v1"


def test_pending_approval_survives_restart(client, editor, fakes, preview_quality):
    pid = client.post(f"{API}/projects", json=BRIEF, headers=auth(editor)).json()["id"]
    client.post(f"{API}/projects/{pid}/generate-story", headers=auth(editor))
    with session_scope() as db:
        thread_id = db.get(Project, uuid.UUID(pid)).workflow_thread_id

    # --- simulate a full process restart: drop the compiled graph and its connection pool
    checkpointer.close()

    # A brand-new saver/graph (fresh connections) sees the paused thread from PostgreSQL alone.
    saver, pool = create_postgres_saver(get_settings().database_url)
    try:
        fresh = build_graph(saver)
        snap = fresh.get_state(runner.config_for(thread_id))
        assert snap.next == ("human_approval",)
        assert snap.interrupts and snap.interrupts[0].value["type"] == "human_approval"
        assert snap.values["project_id"] == pid
    finally:
        pool.close()

    # The API (which lazily rebuilds its graph) can still approve and finish the reel.
    r = client.post(f"{API}/projects/{pid}/approve", json={}, headers=auth(editor))
    assert r.status_code == 202, r.text
    d = client.get(f"{API}/projects/{pid}", headers=auth(editor)).json()
    assert d["status"] == "completed", d["status_message"]


def test_startup_recovery_marks_running_jobs_failed_but_keeps_approvals(client, editor, fakes):
    waiting = client.post(f"{API}/projects", json=BRIEF, headers=auth(editor)).json()["id"]
    client.post(f"{API}/projects/{waiting}/generate-story", headers=auth(editor))
    stuck = client.post(f"{API}/projects", json={**BRIEF, "title": "আটকে থাকা কাজ"}, headers=auth(editor)).json()["id"]
    with session_scope() as db:
        p = db.get(Project, uuid.UUID(stuck))
        p.status = ProjectStatus.RENDERING.value
        db.add(WorkflowCheckpoint(project_id=p.id, thread_id=f"{stuck}:x", status=WorkflowStatus.RUNNING.value))

    assert runner.recover_interrupted_jobs() == 1

    with session_scope() as db:
        assert db.get(Project, uuid.UUID(stuck)).status == ProjectStatus.FAILED.value
        assert db.get(Project, uuid.UUID(waiting)).status == ProjectStatus.AWAITING_APPROVAL.value
        wf = db.execute(select(WorkflowCheckpoint).where(WorkflowCheckpoint.thread_id == f"{stuck}:x")).scalar_one()
        assert wf.status == WorkflowStatus.INTERRUPTED.value
    d = client.get(f"{API}/projects/{stuck}", headers=auth(editor)).json()
    assert "retry" in d["available_actions"]
