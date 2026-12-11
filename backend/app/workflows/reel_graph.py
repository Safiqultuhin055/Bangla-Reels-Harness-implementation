"""LangGraph workflow for one Reel.

    START -> generate_story -> direct_scenes -> story_qa
        story_qa --(failed & auto-revisions left)--> auto_revise -> generate_story | revise_scenes
        story_qa --(passed or no revisions left)--> human_approval   <== interrupt(): waits for a human
    human_approval --approved--> media_production -> render_video -> video_qa -> END
    human_approval --revision_requested--> generate_story | revise_scenes (with feedback)
    human_approval --rejected--> END

Graph state is tiny (ids + control flags). Story/scene content lives in PostgreSQL, so edits made
by a human while the graph is paused are picked up when it resumes. State is checkpointed after
every node by PostgresSaver, so a pending approval survives server restarts.
"""

from __future__ import annotations

import uuid
from typing import Literal, TypedDict

from langgraph.graph import END, START, StateGraph
from langgraph.types import interrupt
from sqlalchemy import select

from app.agents.story_qa import feedback_from_report
from app.database.session import session_scope
from app.models import Approval, WorkflowCheckpoint
from app.models.enums import ProjectStatus, WorkflowStatus
from app.services import pipeline
from app.services.runtime_settings import load_runtime_settings


class ReelState(TypedDict, total=False):
    project_id: str
    actor_id: str | None
    story_draft_id: str | None
    qa_passed: bool | None
    auto_revisions: int
    revision_feedback: str | None
    revision_target: Literal["story", "scenes"] | None
    decision: str | None
    render_id: str | None
    qa_video_passed: bool | None


def _uuid(value: str | None) -> uuid.UUID | None:
    return uuid.UUID(value) if value else None


def _mark_workflow(project_id: str, status: WorkflowStatus, node: str) -> None:
    with session_scope() as db:
        project = pipeline.load_project(db, uuid.UUID(project_id))
        if project.workflow_thread_id:
            wf = db.query(WorkflowCheckpoint).filter_by(thread_id=project.workflow_thread_id).one_or_none()
            if wf is not None:
                wf.status, wf.current_node = status.value, node


# --------------------------------------------------------------------------- nodes
def generate_story(state: ReelState) -> dict:
    pid = uuid.UUID(state["project_id"])
    _mark_workflow(state["project_id"], WorkflowStatus.RUNNING, "generate_story")
    feedback = state.get("revision_feedback")
    draft_id = pipeline.step_generate_story(
        pid, feedback=feedback, base_draft_id=_uuid(state.get("story_draft_id")) if feedback else None,
        actor_id=_uuid(state.get("actor_id")),
    )
    return {"story_draft_id": str(draft_id)}


def revise_scenes(state: ReelState) -> dict:
    """Storyboard-only revision: new draft version with identical story text."""
    pid = uuid.UUID(state["project_id"])
    _mark_workflow(state["project_id"], WorkflowStatus.RUNNING, "revise_scenes")
    draft_id = pipeline.step_clone_draft(pid, uuid.UUID(state["story_draft_id"]), state.get("revision_feedback"),
                                         actor_id=_uuid(state.get("actor_id")))
    return {"story_draft_id": str(draft_id)}


def direct_scenes(state: ReelState) -> dict:
    _mark_workflow(state["project_id"], WorkflowStatus.RUNNING, "direct_scenes")
    feedback = state.get("revision_feedback")
    pipeline.step_direct_scenes(uuid.UUID(state["project_id"]), uuid.UUID(state["story_draft_id"]),
                                feedback=feedback, actor_id=_uuid(state.get("actor_id")))
    return {}


def story_qa(state: ReelState) -> dict:
    _mark_workflow(state["project_id"], WorkflowStatus.RUNNING, "story_qa")
    report = pipeline.step_story_qa(uuid.UUID(state["project_id"]), uuid.UUID(state["story_draft_id"]))
    return {
        "qa_passed": report["passed"],
        "revision_feedback": feedback_from_report(report) if not report["passed"] else None,
        "revision_target": "scenes" if report["revision_target"] == "scenes" else "story",
    }


def auto_revise(state: ReelState) -> dict:
    return {"auto_revisions": state.get("auto_revisions", 0) + 1}


def human_approval(state: ReelState) -> dict:
    """Agent 4 - mandatory human checkpoint. Everything before interrupt() must be idempotent
    because LangGraph re-executes this node from the top when it resumes."""
    pid = state["project_id"]
    draft_id = _uuid(state.get("story_draft_id"))
    with session_scope() as db:
        decided = db.execute(
            select(Approval.id)
            .where(Approval.project_id == uuid.UUID(pid), Approval.story_draft_id == draft_id)
            .limit(1)
        ).first() is not None
    if not decided:  # first pass (not the re-execution that happens on resume)
        pipeline.set_state(uuid.UUID(pid), ProjectStatus.AWAITING_APPROVAL,
                           "Waiting for human review: approve, reject or request a revision", 100)
        _mark_workflow(pid, WorkflowStatus.AWAITING_APPROVAL, "human_approval")
    response = interrupt({
        "type": "human_approval",
        "project_id": pid,
        "story_draft_id": state.get("story_draft_id"),
        "qa_passed": state.get("qa_passed"),
    })
    decision = response.get("decision")
    if decision not in ("approved", "rejected", "revision_requested"):
        raise ValueError(f"Invalid approval decision: {decision!r}")
    update: dict = {"decision": decision, "actor_id": response.get("actor_id") or state.get("actor_id")}
    if decision == "revision_requested":
        update.update(
            revision_feedback=(response.get("feedback") or "").strip() or "Improve the story.",
            revision_target="scenes" if response.get("target") == "scenes" else "story",
            auto_revisions=0,
        )
    return update


def media_production(state: ReelState) -> dict:
    _mark_workflow(state["project_id"], WorkflowStatus.RUNNING, "media_production")
    pipeline.step_media_production(uuid.UUID(state["project_id"]), actor_id=_uuid(state.get("actor_id")))
    return {}


def render_video(state: ReelState) -> dict:
    _mark_workflow(state["project_id"], WorkflowStatus.RUNNING, "render_video")
    render_id = pipeline.step_render(uuid.UUID(state["project_id"]), actor_id=_uuid(state.get("actor_id")))
    return {"render_id": str(render_id)}


def video_qa(state: ReelState) -> dict:
    _mark_workflow(state["project_id"], WorkflowStatus.RUNNING, "video_qa")
    report = pipeline.step_video_qa(uuid.UUID(state["render_id"]), actor_id=_uuid(state.get("actor_id")))
    return {"qa_video_passed": report["passed"]}


# --------------------------------------------------------------------------- routing
def route_after_qa(state: ReelState) -> str:
    if state.get("qa_passed"):
        return "human_approval"
    with session_scope() as db:
        max_auto = load_runtime_settings(db).max_qa_auto_revisions
    if state.get("auto_revisions", 0) < max_auto:
        return "auto_revise"
    return "human_approval"


def route_revision_target(state: ReelState) -> str:
    return "revise_scenes" if state.get("revision_target") == "scenes" else "generate_story"


def route_after_approval(state: ReelState) -> str:
    decision = state.get("decision")
    if decision == "approved":
        return "media_production"
    if decision == "revision_requested":
        return route_revision_target(state)
    return END


def build_graph(checkpointer):  # noqa: ANN001, ANN201
    g = StateGraph(ReelState)
    g.add_node("generate_story", generate_story)
    g.add_node("revise_scenes", revise_scenes)
    g.add_node("direct_scenes", direct_scenes)
    g.add_node("story_qa", story_qa)
    g.add_node("auto_revise", auto_revise)
    g.add_node("human_approval", human_approval)
    g.add_node("media_production", media_production)
    g.add_node("render_video", render_video)
    g.add_node("video_qa", video_qa)

    g.add_edge(START, "generate_story")
    g.add_edge("generate_story", "direct_scenes")
    g.add_edge("revise_scenes", "direct_scenes")
    g.add_edge("direct_scenes", "story_qa")
    g.add_conditional_edges("story_qa", route_after_qa,
                            {"human_approval": "human_approval", "auto_revise": "auto_revise"})
    g.add_conditional_edges("auto_revise", route_revision_target,
                            {"generate_story": "generate_story", "revise_scenes": "revise_scenes"})
    g.add_conditional_edges("human_approval", route_after_approval, {
        "media_production": "media_production", "generate_story": "generate_story",
        "revise_scenes": "revise_scenes", END: END,
    })
    g.add_edge("media_production", "render_video")
    g.add_edge("render_video", "video_qa")
    g.add_edge("video_qa", END)
    return g.compile(checkpointer=checkpointer)
