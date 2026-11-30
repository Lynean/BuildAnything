"""JSON-first CLI for BuildAnything (headless AI engineering tool + MCP & HTTP launcher).

Examples:
    buildanything mcp                              # start stdio MCP server
    buildanything mcp --http --port 8788           # start streamable-HTTP MCP server
    buildanything serve --port 8787                # start headless FastAPI HTTP server
    buildanything projects                         # list projects (JSON)
    buildanything create --name "Bot" --aim "..."  # create a project
    buildanything status <project_id>              # compact status snapshot
    buildanything advance <project_id>             # run HQ steps synchronously
    buildanything run <project_id> --target-gate G4
    buildanything run --name "Bot" --aim "..." --target-gate G4 --max-spend 20
"""
from __future__ import annotations

import argparse
import asyncio
import json
import sys
from pathlib import Path
from typing import Any

from . import autopilot
from .engine import BuildAnythingEngine, DATA_ROOT, EngineError
from .mcp_server import run_mcp


def _print(data: Any) -> None:
    print(json.dumps(data, indent=2, ensure_ascii=False, default=str))


def _parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog="buildanything", description="Headless AI-native BuildAnything engineering tool.")
    p.add_argument("--data-dir", type=Path, default=None, help="Projects directory (defaults to BUILDANYTHING_DATA or ./projects).")
    sub = p.add_subparsers(dest="cmd", required=True)

    # mcp
    p_mcp = sub.add_parser("mcp", help="Run the BuildAnything FastMCP server.")
    p_mcp.add_argument("--http", action="store_true", help="Serve over streamable-http instead of stdio.")
    p_mcp.add_argument("--host", default="127.0.0.1")
    p_mcp.add_argument("--port", type=int, default=8788)

    # serve
    p_srv = sub.add_parser("serve", help="Run the headless FastAPI HTTP API server.")
    p_srv.add_argument("--host", default="127.0.0.1")
    p_srv.add_argument("--port", type=int, default=8787)

    # projects
    p_list = sub.add_parser("projects", help="List projects.")
    p_list.add_argument("--all", action="store_true", help="Include disconnected projects.")

    # create
    p_create = sub.add_parser("create", help="Create a new project.")
    p_create.add_argument("--name", required=True)
    p_create.add_argument("--aim", default="")
    p_create.add_argument("--scope", default="")
    p_create.add_argument("--limit", type=float, default=None, help="AI spend limit in USD.")

    # status
    p_status = sub.add_parser("status", help="Show compact project status snapshot.")
    p_status.add_argument("project_id")

    # advance
    p_adv = sub.add_parser("advance", help="Run Headquarters & parallel department steps synchronously.")
    p_adv.add_argument("project_id")
    p_adv.add_argument("--max-steps", type=int, default=24)

    # run (autopilot)
    p_run = sub.add_parser("run", help="Run Autopilot on an existing project, or create and run a new one.")
    p_run.add_argument("project_id", nargs="?", default=None)
    p_run.add_argument("--name", default=None, help="Create a new project with this name before running.")
    p_run.add_argument("--aim", default="", help="Project aim (when creating).")
    p_run.add_argument("--scope", default="", help="Project scope (when creating).")
    p_run.add_argument("--target-gate", default="G4", help="Target gate to reach and approve (default G4).")
    p_run.add_argument("--max-spend", type=float, default=None, help="Hard spend cap in USD.")
    p_run.add_argument("--max-rounds", type=int, default=12)
    p_run.add_argument("--concept-answers", default=None, help="Upfront answers to Concept Partner questions.")
    p_run.add_argument("--team", default=None, help="Comma-separated departments (e.g. Mechanical,Electrical,Software).")
    p_run.add_argument("--cost-budget", type=float, default=None, help="Parts cost budget.")
    p_run.add_argument("--currency", default="USD")
    p_run.add_argument("--mass-budget", type=float, default=None, help="Mass budget in grams.")
    p_run.add_argument("--confirm-unverified", action="store_true", help="Also confirm unverified parameters and safety components.")
    p_run.add_argument("--close-asks", action="store_true", help="Automatically close open department tool asks.")

    # confirm
    p_conf = sub.add_parser("confirm", help="Batch-confirm proposed records.")
    p_conf.add_argument("project_id")
    p_conf.add_argument("--ids", default=None, help="Comma-separated record IDs.")
    p_conf.add_argument("--types", default=None, help="Comma-separated record types (claim,requirement,task,part_proposal,component,parameter,net,test,device_fact).")
    p_conf.add_argument("--all-unverified", action="store_true", help="Include unverified parameters/facts and safety components.")

    # talk
    p_talk = sub.add_parser("talk", help="Talk to Concept Partner ('concept') or a department Lead.")
    p_talk.add_argument("project_id")
    p_talk.add_argument("target", help="'concept' or department name (Mechanical, Electrical, Software, Simulation, Procurement).")
    p_talk.add_argument("message")
    p_talk.add_argument("--command", choices=["RECHECK", "TASK"], default=None)

    # approve-gate
    p_gate = sub.add_parser("approve-gate", help="Approve the current or specified stage gate.")
    p_gate.add_argument("project_id")
    p_gate.add_argument("gate", nargs="?", default=None)

    # report
    p_rep = sub.add_parser("report", help="Print a stage gate report (Markdown or JSON).")
    p_rep.add_argument("project_id")
    p_rep.add_argument("gate", nargs="?", default=None)
    p_rep.add_argument("--markdown", action="store_true", help="Print raw Markdown instead of JSON.")

    # files & read
    p_files = sub.add_parser("files", help="List files inside a project.")
    p_files.add_argument("project_id")
    p_files.add_argument("path", nargs="?", default="")

    p_read = sub.add_parser("read", help="Read a text file inside a project.")
    p_read.add_argument("project_id")
    p_read.add_argument("path")
    p_read.add_argument("--start", type=int, default=0)
    p_read.add_argument("--max-chars", type=int, default=24000)

    return p


def main(argv: list[str] | None = None) -> int:
    args = _parser().parse_args(argv)
    root = args.data_dir or DATA_ROOT

    if args.cmd == "mcp":
        run_mcp(transport="streamable-http" if args.http else "stdio", host=args.host, port=args.port, root=root)
        return 0

    if args.cmd == "serve":
        import uvicorn

        from .api import create_app

        app = create_app(root=root, autorun=True)
        uvicorn.run(app, host=args.host, port=args.port)
        return 0

    eng = BuildAnythingEngine(root=root)
    try:
        if args.cmd == "projects":
            _print(eng.list_projects(include_disconnected=args.all))
        elif args.cmd == "create":
            _print(eng.create_project(name=args.name, aim=args.aim, scope=args.scope, limit_usd=args.limit, actor="cli"))
        elif args.cmd == "status":
            _print(eng.status_snapshot(args.project_id))
        elif args.cmd == "advance":
            _print(asyncio.run(eng.advance_project(args.project_id, max_steps=args.max_steps, immediate=True)))
        elif args.cmd == "run":
            pid = args.project_id
            if not pid:
                if not args.name:
                    raise EngineError("Pass an existing project_id, or --name and --aim to create a new project.")
                created = eng.create_project(name=args.name, aim=args.aim, scope=args.scope, limit_usd=args.max_spend, actor="cli")
                pid = created["id"]
            team = [t.strip() for t in args.team.split(",") if t.strip()] if args.team else None
            policy = autopilot.AutopilotPolicy(
                target_gate=args.target_gate,
                max_spend_usd=args.max_spend,
                max_rounds=args.max_rounds,
                concept_answers=args.concept_answers,
                team=team,
                cost_budget_usd=args.cost_budget,
                cost_currency=args.currency,
                mass_budget_g=args.mass_budget,
                auto_confirm_unverified=args.confirm_unverified,
                auto_close_asks=args.close_asks,
                actor="autopilot",
            )
            _print(asyncio.run(autopilot.run_project(eng, pid, policy)))
        elif args.cmd == "confirm":
            ids = [x.strip() for x in args.ids.split(",") if x.strip()] if args.ids else None
            types = [x.strip() for x in args.types.split(",") if x.strip()] if args.types else None
            _print(eng.confirm_records(args.project_id, ids=ids, record_types=types, only_verified=not args.all_unverified, actor="cli"))
        elif args.cmd == "talk":
            if args.target.lower() == "concept":
                _print(asyncio.run(eng.talk_concept(args.project_id, args.message)))
            else:
                _print(asyncio.run(eng.talk_department(args.project_id, args.target, args.message, command_type=args.command, actor="cli")))
        elif args.cmd == "approve-gate":
            _print(eng.approve_gate(args.project_id, gate=args.gate, actor="cli"))
        elif args.cmd == "report":
            res = eng.get_gate_report(args.project_id, gate=args.gate)
            if args.markdown:
                print(res["report"])
            else:
                _print(res)
        elif args.cmd == "files":
            _print(eng.list_files(args.project_id, path=args.path))
        elif args.cmd == "read":
            _print(eng.read_file(args.project_id, path=args.path, start=args.start, max_chars=args.max_chars))
    except EngineError as exc:
        print(json.dumps({"error": str(exc)}), file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
