"""Admin command line.

  python -m app.cli create-user --email admin@example.com --role admin
  python -m app.cli seed-dev-data
  python -m app.cli tts-eval --text "আমার সোনার বাংলা"
  python -m app.cli ollama-test
"""

from __future__ import annotations

import argparse
import getpass
import sys
import time
from pathlib import Path

from sqlalchemy import select


def _create_user(args: argparse.Namespace) -> int:
    from app.core.security import hash_password
    from app.database.session import session_scope
    from app.models import User

    password = args.password or getpass.getpass("Password (min 10 chars): ")
    if len(password) < 10:
        print("Password must be at least 10 characters", file=sys.stderr)
        return 1
    with session_scope() as db:
        email = args.email.strip().lower()
        user = db.execute(select(User).where(User.email == email)).scalar_one_or_none()
        if user:
            user.password_hash, user.role, user.is_active = hash_password(password), args.role, True
            print(f"Updated existing user {email} (role={args.role})")
        else:
            db.add(User(email=email, full_name=args.name or "", password_hash=hash_password(password), role=args.role))
            print(f"Created user {email} (role={args.role})")
    return 0


def _seed(args: argparse.Namespace) -> int:
    """Development sample data: one admin, one editor and three draft projects (no AI calls)."""
    from app.core.security import hash_password
    from app.database.session import session_scope
    from app.models import Project, User
    from app.services import audit

    samples = [
        ("মায়ের শেষ চিঠি", "A son working abroad finds an unsent letter from his late mother", "পারিবারিক",
         "Mothers' sacrifice is the purest love"),
        ("রিকশাওয়ালার মেয়ে", "A rickshaw puller's daughter tops the board exam", "অনুপ্রেরণামূলক",
         "Hard work and dignity overcome poverty"),
        ("বৃষ্টির দিনের বন্ধু", "Two old friends reunite under a tea stall on a rainy evening", "বন্ধুত্ব",
         "True friendship survives time"),
    ]
    with session_scope() as db:
        users = {}
        for email, role in (("admin@local.test", "admin"), ("editor@local.test", "editor")):
            user = db.execute(select(User).where(User.email == email)).scalar_one_or_none()
            if user is None:
                user = User(email=email, full_name=role.title(), password_hash=hash_password(args.password), role=role)
                db.add(user)
                db.flush()
                print(f"user {email} / {args.password} ({role})")
            users[role] = user
        for title, topic, category, moral in samples:
            if db.execute(select(Project).where(Project.title == title)).scalar_one_or_none():
                continue
            p = Project(owner_id=users["editor"].id, title=title, topic=topic, category=category,
                        target_audience="Bangla-speaking Facebook users, 18-45", emotional_tone="heart-touching",
                        moral_message=moral, status="draft", status_message="Sample project (seed data)")
            db.add(p)
            db.flush()
            audit.record(db, "project.created", f"Seed project '{title}'", actor_id=users["editor"].id, project_id=p.id)
            print(f"project {title}")
    return 0


def _tts_eval(args: argparse.Namespace) -> int:
    from app.services.tts.engines import evaluate_engines, get_engine

    for st in evaluate_engines():
        print(f"[{'OK ' if st.available else '-- '}] {st.name:7s} quality={st.quality:35s} license={st.license}\n"
              f"       {st.detail}")
    out_dir = Path(args.out)
    for st in evaluate_engines():
        if not st.available:
            continue
        t = time.perf_counter()
        res = get_engine(st.name).synthesize(args.text, out_dir / f"tts_eval_{st.name}.wav", args.speed)
        took = time.perf_counter() - t
        print(f"{st.name}: {res.duration:.2f}s audio in {took:.1f}s (RTF {took / res.duration:.2f}) -> {res.path}")
    return 0


def _ollama_test(_: argparse.Namespace) -> int:
    from app.services.llm.ollama_client import LLMError, build_client

    try:
        provider, model = None, None
        try:
            from app.database.session import session_scope
            from app.services.runtime_settings import load_runtime_settings

            with session_scope() as db:
                rt = load_runtime_settings(db)
            provider, model = rt.llm_provider, rt.llm_model
        except Exception:  # noqa: BLE001 - DB not reachable: fall back to backend/.env
            pass
        report = build_client(provider=provider, model=model).test_connection()
    except LLMError as exc:
        print(f"FAILED [{exc.code}]: {exc.message}", file=sys.stderr)
        return 1
    for k, v in report.items():
        print(f"{k}: {v}")
    return 0 if report.get("ok") else 1


def main(argv: list[str] | None = None) -> int:
    from app.core.logging import force_utf8_console

    force_utf8_console()
    parser = argparse.ArgumentParser(prog="python -m app.cli")
    sub = parser.add_subparsers(dest="cmd", required=True)
    cu = sub.add_parser("create-user")
    cu.add_argument("--email", required=True)
    cu.add_argument("--name", default="")
    cu.add_argument("--role", choices=["admin", "editor", "viewer"], default="admin")
    cu.add_argument("--password", help="omit to be prompted (recommended)")
    sd = sub.add_parser("seed-dev-data")
    sd.add_argument("--password", default="ChangeMe-Dev-123")
    te = sub.add_parser("tts-eval")
    te.add_argument("--text", default="মা প্রতিদিন ভোরে উঠে রান্না করতেন। কেউ জানত না, তিনি নিজে কী খেতেন।")
    te.add_argument("--speed", type=float, default=1.0)
    te.add_argument("--out", default="../media/temp")
    sub.add_parser("ollama-test")
    args = parser.parse_args(argv)
    commands = {"create-user": _create_user, "seed-dev-data": _seed, "tts-eval": _tts_eval,
                "ollama-test": _ollama_test}
    return commands[args.cmd](args)


if __name__ == "__main__":
    raise SystemExit(main())
