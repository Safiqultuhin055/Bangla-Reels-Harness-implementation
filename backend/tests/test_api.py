"""REST API: health, auth, roles, project CRUD, validation, ownership scoping, settings."""

from __future__ import annotations

from tests.conftest import auth

API = "/api/v1"
BRIEF = {
    "title": "মায়ের শেষ চিঠি",
    "topic": "A son working abroad finds an unsent letter from his late mother",
    "category": "পারিবারিক",
    "target_audience": "Bangla-speaking adults",
    "emotional_tone": "heart-touching",
    "moral_message": "Give your parents time, not only money",
}


def test_health(client):
    r = client.get(f"{API}/health")
    assert r.status_code == 200
    body = r.json()
    assert body["database"]["ok"] is True and body["status"] == "ok"
    assert "api_key" not in r.text.lower()


def test_login_and_me(client, editor):
    r = client.post(f"{API}/auth/login", json={"email": "EDITOR@test.local", "password": "Secret-Pass-123"})
    assert r.status_code == 200, r.text
    token = r.json()["access_token"]
    me = client.get(f"{API}/auth/me", headers={"Authorization": f"Bearer {token}"})
    assert me.status_code == 200 and me.json()["role"] == "editor"
    assert "password" not in me.text


def test_login_failure_is_generic_and_rate_limited(client, editor):
    r = client.post(f"{API}/auth/login", json={"email": "editor@test.local", "password": "wrong"})
    assert r.status_code == 401 and r.json()["error"]["message"] == "Invalid email or password"
    r2 = client.post(f"{API}/auth/login", json={"email": "nobody@test.local", "password": "wrong"})
    assert r2.json()["error"]["message"] == r.json()["error"]["message"]
    codes = [client.post(f"{API}/auth/login", json={"email": "x@test.local", "password": "y"}).status_code
             for _ in range(12)]
    assert 429 in codes


def test_requires_authentication(client):
    assert client.get(f"{API}/projects").status_code == 401
    assert client.get(f"{API}/projects", headers={"Authorization": "Bearer garbage"}).status_code == 401


def test_project_crud_and_validation(client, editor):
    h = auth(editor)
    r = client.post(f"{API}/projects", json=BRIEF, headers=h)
    assert r.status_code == 201, r.text
    p = r.json()
    assert p["status"] == "draft" and p["language"] == "bn" and p["duration_seconds"] == 60
    assert p["available_actions"] == ["generate_story", "edit_project"]

    assert client.get(f"{API}/projects/{p['id']}", headers=h).json()["title"] == BRIEF["title"]
    listing = client.get(f"{API}/projects?q=মায়ের", headers=h).json()
    assert listing["total"] == 1

    r = client.patch(f"{API}/projects/{p['id']}", json={"duration_seconds": 45}, headers=h)
    assert r.status_code == 200 and r.json()["duration_seconds"] == 45

    bad = client.post(f"{API}/projects", json={**BRIEF, "duration_seconds": 200}, headers=h)
    assert bad.status_code == 422 and bad.json()["error"]["code"] == "validation_error"
    assert client.post(f"{API}/projects", json={**BRIEF, "language": "en"}, headers=h).status_code == 422


def test_viewer_cannot_create_or_generate(client, viewer):
    assert client.post(f"{API}/projects", json=BRIEF, headers=auth(viewer)).status_code == 403


def test_projects_are_owner_scoped(client, editor, admin):
    pid = client.post(f"{API}/projects", json=BRIEF, headers=auth(editor)).json()["id"]
    from tests.conftest import _make_user

    other = _make_user("other@test.local", "editor")
    assert client.get(f"{API}/projects/{pid}", headers=auth(other)).status_code == 404
    assert client.get(f"{API}/projects", headers=auth(other)).json()["total"] == 0
    assert client.get(f"{API}/projects/{pid}", headers=auth(admin)).status_code == 200


def test_invalid_state_transitions(client, editor):
    pid = client.post(f"{API}/projects", json=BRIEF, headers=auth(editor)).json()["id"]
    r = client.post(f"{API}/projects/{pid}/approve", json={}, headers=auth(editor))
    assert r.status_code == 409 and r.json()["error"]["code"] == "invalid_state"
    assert client.post(f"{API}/projects/{pid}/render", json={}, headers=auth(editor)).status_code == 409
    assert client.post(f"{API}/projects/{pid}/generate-media", json={}, headers=auth(editor)).status_code == 409
    assert client.get(f"{API}/projects/{pid}/download", headers=auth(editor)).status_code == 404


def test_settings_never_expose_secrets(client, admin, editor):
    r = client.get(f"{API}/settings", headers=auth(editor))
    assert r.status_code == 200
    body = r.json()
    assert isinstance(body["ollama_api_key_configured"], bool)
    text = r.text.lower()
    assert "jwt_secret" not in text and "database_url" not in text and "password" not in text
    assert client.put(f"{API}/settings", json={"tts_speed": 1.1}, headers=auth(editor)).status_code == 403
    r = client.put(f"{API}/settings", json={"tts_speed": 1.1, "ollama_model": "gpt-oss:120b"}, headers=auth(admin))
    assert r.status_code == 200 and r.json()["runtime"]["tts_speed"] == 1.1
    assert client.put(f"{API}/settings", json={"tts_speed": 5}, headers=auth(admin)).status_code == 422
    assert client.put(f"{API}/settings", json={"ollama_api_key": "x"}, headers=auth(admin)).status_code == 422


def test_ollama_test_reports_missing_key(client, editor):
    r = client.get(f"{API}/ollama/test", headers=auth(editor))
    assert r.status_code == 400 and r.json()["error"]["code"] == "llm_not_configured"


def test_dashboard(client, editor):
    client.post(f"{API}/projects", json=BRIEF, headers=auth(editor))
    d = client.get(f"{API}/dashboard/summary", headers=auth(editor)).json()
    assert d["total_projects"] == 1 and d["draft_projects"] == 1
    assert d["recent_activity"][0]["action"] == "project.created"
    assert d["system"]["database"]["ok"] is True


def test_switch_llm_provider_in_settings(client, admin, editor):
    r = client.get(f"{API}/settings", headers=auth(admin)).json()
    assert r["runtime"]["llm_provider"] == "ollama"
    assert set(r["llm_providers"]) == {"ollama", "gemini"} and r["llm_providers"]["gemini"]["configured"] is False
    assert "g-key" not in str(r) and "api_key\": \"" not in str(r)

    assert client.put(f"{API}/settings", json={"llm_provider": "gemini"}, headers=auth(editor)).status_code == 403
    assert client.put(f"{API}/settings", json={"llm_provider": "openai"}, headers=auth(admin)).status_code == 422
    r = client.put(f"{API}/settings", json={"llm_provider": "gemini", "gemini_model": "gemini-flash-latest"},
                   headers=auth(admin))
    assert r.status_code == 200 and r.json()["runtime"]["llm_provider"] == "gemini"
    assert r.json()["runtime"]["gemini_model"] == "gemini-flash-latest"

    # the active provider is used everywhere: here its key is missing, so the test reports that clearly
    t = client.get(f"{API}/ollama/test", headers=auth(editor))
    assert t.status_code == 400 and "GEMINI_API_KEY" in t.json()["error"]["message"]
    status = client.get(f"{API}/system/status", headers=auth(editor)).json()
    assert status["llm"] == {"provider": "gemini", "configured": False, "model": "gemini-flash-latest", "local": False}

    import pytest

    from app.services import deps
    from app.services.llm.ollama_client import LLMNotConfiguredError
    from app.services.runtime_settings import RuntimeSettings

    rt = RuntimeSettings(llm_provider="gemini", ollama_model="local-x", gemini_model="gemini-3.8-flash")
    assert rt.llm_model == "gemini-3.8-flash"
    assert RuntimeSettings(llm_provider="ollama", ollama_model="local-x").llm_model == "local-x"
    with pytest.raises(LLMNotConfiguredError, match="GEMINI_API_KEY"):  # default factory follows the provider
        deps._default_llm(rt)


def test_scene_payloads_carry_narration_word_budget(client, editor, fakes):
    pid = client.post(f"{API}/projects", json=BRIEF, headers=auth(editor)).json()["id"]
    assert client.post(f"{API}/projects/{pid}/generate-story", headers=auth(editor)).status_code == 202
    scenes = client.get(f"{API}/projects/{pid}", headers=auth(editor)).json()["story"]["scenes"]
    expected = {5: (6, 11, 12), 10: (13, 23, 26)}  # duration -> (budget min, budget max, Story QA hard limit)
    for s in scenes:
        assert (s["word_budget_min"], s["word_budget_max"], s["word_hard_limit"]) == expected[s["duration"]]
        assert s["word_count"] == len(s["narration"].split())

    # the edit response carries the new count: 13 words is over the 5 s scene's hard limit of 12
    r = client.patch(f"{API}/projects/{pid}/scenes/{scenes[0]['id']}", json={"narration": " ".join(["মা"] * 13)},
                     headers=auth(editor))
    assert r.status_code == 200, r.text
    assert (r.json()["word_count"], r.json()["word_budget_max"], r.json()["word_hard_limit"]) == (13, 11, 12)
    story = client.get(f"{API}/projects/{pid}", headers=auth(editor)).json()["story"]
    assert story["scenes"][0]["word_count"] == 13


def test_step_timings_are_owner_scoped(client, editor, admin, fakes):
    from tests.conftest import _make_user

    pid = client.post(f"{API}/projects", json=BRIEF, headers=auth(editor)).json()["id"]
    empty = client.get(f"{API}/projects/{pid}/timings", headers=auth(editor))
    assert empty.status_code == 200 and empty.json() == {"steps": [], "total_s": 0.0}

    client.post(f"{API}/projects/{pid}/generate-story", headers=auth(editor))
    body = client.get(f"{API}/projects/{pid}/timings", headers=auth(editor)).json()
    assert [s["step"] for s in body["steps"]] == ["story", "scenes", "story_qa"]  # media/render not run: omitted
    assert all(isinstance(s["duration_s"], float) and s["label"] and s["at"] for s in body["steps"])
    assert body["total_s"] == round(sum(s["duration_s"] for s in body["steps"]), 1)
    assert "scene_director_s" in body["steps"][1]["details"]["timings"]
    hist = client.get(f"{API}/projects/{pid}/history", headers=auth(editor)).json()
    assert next(a for a in hist["audit"] if a["action"] == "story.generated")["duration_s"] is not None
    assert next(a for a in hist["audit"] if a["action"] == "project.created")["duration_s"] is None

    other = _make_user("other@test.local", "editor")
    assert client.get(f"{API}/projects/{pid}/timings", headers=auth(other)).status_code == 404
    assert client.get(f"{API}/projects/{pid}/timings", headers=auth(admin)).status_code == 200
