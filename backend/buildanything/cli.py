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
from .engine import BuildAnythingEngine, DATA_ROOT, EngineError, agent_params
from .extras import MissingLibrary


def _print(data: Any) -> None:
    print(json.dumps(data, indent=2, ensure_ascii=False, default=str))


def _params_text(value: str) -> str:
    """JSON as given, or @path to read it from a file, which avoids shell quoting (PowerShell mangles inner quotes)."""
    if not value.startswith("@"):
        return value
    try:
        return Path(value[1:]).read_text(encoding="utf-8-sig")
    except OSError as exc:
        raise argparse.ArgumentTypeError(f"can't read {value[1:]}: {exc}") from exc


def _latest_project(eng: BuildAnythingEngine) -> str:
    found = [p for p in eng.root.iterdir() if not p.name.startswith("_") and (p / "ledger" / "events.jsonl").is_file()] if eng.root.is_dir() else []
    if not found:
        raise EngineError("There are no projects yet.")
    return max(found, key=lambda p: (p / "ledger" / "events.jsonl").stat().st_mtime).name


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

    p_view = sub.add_parser("view", help="Open a small read-only page showing a project's state. Needs no server.")
    p_view.add_argument("project_id", nargs="?", default=None, help="Defaults to the project worked on most recently.")
    p_view.add_argument("--no-open", action="store_true", help="Write the page and print its path without opening a browser.")

    # create
    p_create = sub.add_parser("create", help="Create a new project.")
    p_create.add_argument("--name", required=True)
    p_create.add_argument("--aim", default="")
    p_create.add_argument("--scope", default="")
    p_create.add_argument("--limit", type=float, default=None, help="AI spend limit in USD.")
    p_create.add_argument("--gate-profile", choices=["rapid", "advisory", "strict"], default=None, help="Gate enforcement profile (rapid, advisory, strict).")
    p_create.add_argument("--builder-mode", choices=["hybrid", "external_ai", "internal_agents"], default=None, help="Builder mode (hybrid, external_ai, internal_agents).")

    # status
    p_status = sub.add_parser("status", help="Show compact project status snapshot.")
    p_status.add_argument("project_id")

    # advance
    p_adv = sub.add_parser("advance", help="Run Headquarters & parallel department steps synchronously.")
    p_adv.add_argument("project_id")
    p_adv.add_argument("--max-steps", type=int, default=24)
    p_adv.add_argument("--max-usd", type=float, default=None, help="Cap this round's AI spend; running jobs finish, nothing new starts.")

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
    p_talk.add_argument("--max-turns", type=int, default=None, help="Per-call turn budget override (clamped 4..24).")
    p_talk.add_argument("--tier", choices=["Fast", "Standard", "Deep"], default=None, help="Per-call model tier override.")

    # pending & retire
    p_pend = sub.add_parser("pending", help="List individual proposed records with IDs, summaries, and verified flags.")
    p_pend.add_argument("project_id")
    p_pend.add_argument("--types", default=None, help="Comma-separated record types to filter.")

    p_ret = sub.add_parser("retire", help="Retire/supersede obsolete confirmed or proposed records.")
    p_ret.add_argument("project_id")
    p_ret.add_argument("--ids", required=True, help="Comma-separated record IDs to retire.")
    p_ret.add_argument("--reason", required=True, help="Why these records are being retired.")
    p_ret.add_argument("--change-id", default="", help="Optional approved Change Request ID.")

    # team
    p_team = sub.add_parser("team", help="Add or remove a department on an existing project.")
    p_team.add_argument("project_id")
    p_team.add_argument("action", choices=["add", "remove"])
    p_team.add_argument("department", help="Department name (Mechanical, Electrical, Software, Simulation, Procurement).")
    p_team.add_argument("--reason", default="", help="Why the department is being added or removed.")

    # changes, tests, electrical, software, connections
    p_chg = sub.add_parser("changes", help="Manage Change Requests (list, propose, approve, reject, reopen).")
    p_chg.add_argument("project_id")
    p_chg.add_argument("action", choices=["list", "propose", "review", "approve", "reject", "reopen"])
    p_chg.add_argument("--params", type=_params_text, default="{}", help="JSON object of action parameters.")

    p_inb = sub.add_parser("inbox", help="List or decide everything waiting for a person (records, findings, questions, writes, tool requests, acks).")
    p_inb.add_argument("project_id")
    p_inb.add_argument("action", nargs="?", default="list", choices=["list", "decide"])
    p_inb.add_argument("--params", type=_params_text, default="{}", help='JSON, e.g. {"decisions":[{"id":"...","decision":"approve"}]}')

    p_tst = sub.add_parser("tests", help="Manage requirements traceability and tests.")
    p_tst.add_argument("project_id")
    p_tst.add_argument("action", choices=["summary", "approve_all", "accept_proposal", "dismiss_proposal", "record_result", "clarify", "propose_result", "blocked", "set_proof", "to_review", "review", "rewrite_test", "keep_test"])
    p_tst.add_argument("--params", type=_params_text, default="{}", help="JSON object of action parameters.")

    p_fct = sub.add_parser("facts", help="Outside facts, each sourced or a guess: find words in a source, add a fact, list them.")
    p_fct.add_argument("project_id")
    p_fct.add_argument("action", nargs="?", default="list", choices=["list", "find", "add"])
    p_fct.add_argument("--params", type=_params_text, default="{}", help="JSON object of action parameters.")

    p_mis = sub.add_parser("mistakes", help="Show that a check can fail: run it on copies of some files, one planted mistake each. Needs no project.")
    p_mis.add_argument("--root", default=".", help="The folder holding the files.")
    p_mis.add_argument("--params", type=_params_text, default="{}", help="JSON: command, files, mistakes, and optionally cwd_rel, timeout_s, fails_with.")

    for name, what in (("mechanical", "a Mechanical action (summary, add_part, ...)"), ("procurement", "a Procurement action (summary, set_budget with kind cost|owned_cost|mass_g, ...)")):
        p_dept = sub.add_parser(name, help=f"Run {what}.")
        p_dept.add_argument("project_id")
        p_dept.add_argument("action")
        p_dept.add_argument("--params", type=_params_text, default="{}", help="JSON object of action parameters.")

    p_ee = sub.add_parser("electrical", help="Run an Electrical action (summary, add_component, attach_datasheet_url, upsert_net, list_packets, etc.).")
    p_ee.add_argument("project_id")
    p_ee.add_argument("action")
    p_ee.add_argument("--params", type=_params_text, default="{}", help="JSON object of action parameters.")

    p_sw = sub.add_parser("software", help="Run a Software/Simulation action (summary, build, run_tests, set_autotest, list_packets, upsert_packet, etc.).")
    p_sw.add_argument("project_id")
    p_sw.add_argument("action")
    p_sw.add_argument("--params", type=_params_text, default="{}", help="JSON object of action parameters.")

    p_conn = sub.add_parser("connections", help="Manage external MCP/API connections (list, requests, call, approve_write, reject_write, set_trust, approve_connection, reject_connection, set_key, remove).")
    p_conn.add_argument("action", choices=["list", "requests", "call", "approve_write", "reject_write", "set_trust", "approve_connection", "reject_connection", "set_key", "remove"])
    p_conn.add_argument("--project-id", default=None)
    p_conn.add_argument("--params", type=_params_text, default="{}", help="JSON object of action parameters.")

    p_rec = sub.add_parser("reception", help="Ask External Service to connect or build an MCP bridge for any external app (Altium, Blender, Figma, KiCad, etc.).")
    p_rec.add_argument("message")
    p_rec.add_argument("--project-id", default=None)

    p_brg = sub.add_parser("bridges", help="Manage custom local FastMCP app bridges (list, inspect, draft, auto_connect, set_auto_connect, approve, reject, revoke).")
    p_brg.add_argument("action", choices=["list", "inspect", "draft", "auto_connect", "set_auto_connect", "approve", "reject", "revoke"])
    p_brg.add_argument("--params", type=_params_text, default="{}", help="JSON object of action parameters.")

    p_wf = sub.add_parser("workflow", help="Inspect or author workflow directives, autonomy policy, and live activity feed.")
    p_wf.add_argument("project_id")
    p_wf.add_argument("action", choices=["get", "set_policy", "list_directives", "save_directive", "remove_directive", "activity"])
    p_wf.add_argument("--params", type=_params_text, default="{}", help="JSON object of action parameters.")

    p_cb = sub.add_parser("cobuilder", help="External-AI Co-Builder loop (context, summary, plan, log, deliverable, verify).")
    p_cb.add_argument("project_id")
    p_cb.add_argument("action", choices=["context", "summary", "log", "deliverable", "verify", "plan"])
    p_cb.add_argument("--params", type=_params_text, default="{}", help="JSON object of action parameters.")
    p_cb.add_argument("--actor", default="external_ai", help="Co-Builder actor name (default external_ai).")

    p_mnt = sub.add_parser("mentor", help="Parallel interactive Mentor (summary, config, explain, record, ask).")
    p_mnt.add_argument("project_id")
    p_mnt.add_argument("action", choices=["summary", "config", "explain", "record", "ask"])
    p_mnt.add_argument("--params", type=_params_text, default="{}", help="JSON object of action parameters.")
    p_mnt.add_argument("--actor", default="human")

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
    try:
        return _main(argv)
    except ModuleNotFoundError as exc:  # the packaged skill carries the record keeping, not the whole application
        print(json.dumps({"error": f"This command needs the full BuildAnything install: {exc}"}), file=sys.stderr)
        return 1


def _main(argv: list[str] | None = None) -> int:
    args = _parser().parse_args(argv)
    root = args.data_dir or DATA_ROOT

    if args.cmd == "mcp":
        from .mcp_server import run_mcp  # slow to load, and only this command needs it

        run_mcp(transport="streamable-http" if args.http else "stdio", host=args.host, port=args.port, root=root)
        return 0

    if args.cmd == "serve":
        import uvicorn

        from .api import create_app

        app = create_app(root=root, autorun=True)
        uvicorn.run(app, host=args.host, port=args.port)
        return 0

    if args.cmd == "mistakes":  # keeps no record, so it starts no engine
        from . import control

        try:
            result = control.check(Path(args.root), agent_params(json.loads(args.params or "{}")))
        except (control.ControlError, json.JSONDecodeError) as exc:
            print(json.dumps({"error": str(exc)}), file=sys.stderr)
            return 1
        _print(result)
        return 0 if result["caught"] else 1

    eng = BuildAnythingEngine(root=root)
    try:
        if args.cmd == "projects":
            _print(eng.list_projects(include_disconnected=args.all))
        elif args.cmd == "view":
            from . import viewer

            pid = args.project_id or _latest_project(eng)
            page = viewer.write(eng.ledger(pid))
            opened = False
            if not args.no_open:
                import webbrowser

                opened = webbrowser.open(page.as_uri())
            _print({"project": pid, "page": str(page), "opened": opened})
        elif args.cmd == "create":
            _print(
                eng.create_project(
                    name=args.name,
                    aim=args.aim,
                    scope=args.scope,
                    limit_usd=args.limit,
                    gate_profile=args.gate_profile,
                    builder_mode=args.builder_mode,
                    actor="cli",
                )
            )
        elif args.cmd == "status":
            _print(eng.status_snapshot(args.project_id))
        elif args.cmd == "advance":
            _print(asyncio.run(eng.advance_project(args.project_id, max_steps=args.max_steps, immediate=True, max_usd=args.max_usd)))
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
                _print(
                    asyncio.run(
                        eng.talk_department(
                            args.project_id,
                            args.target,
                            args.message,
                            command_type=args.command,
                            max_turns=args.max_turns,
                            tier=args.tier,
                            actor="cli",
                        )
                    )
                )
        elif args.cmd == "pending":
            types = [x.strip() for x in args.types.split(",") if x.strip()] if args.types else None
            _print(eng.list_pending_records(args.project_id, record_types=types))
        elif args.cmd == "retire":
            ids = [x.strip() for x in args.ids.split(",") if x.strip()]
            _print(eng.retire_records(args.project_id, ids=ids, reason=args.reason, change_id=args.change_id, actor="cli"))
        elif args.cmd == "team":
            act = "add_department" if args.action == "add" else "remove_department"
            _print(eng.control_project(args.project_id, act, {"department": args.department, "reason": args.reason}, actor="cli"))
        elif args.cmd == "changes":
            _print(eng.changes_action(args.project_id, args.action, agent_params(json.loads(args.params or "{}")), actor="cli"))
        elif args.cmd in ("mechanical", "procurement"):
            method = eng.mechanical_action if args.cmd == "mechanical" else eng.procurement_action
            _print(method(args.project_id, args.action, agent_params(json.loads(args.params or "{}")), actor="cli"))
        elif args.cmd == "inbox":
            _print(asyncio.run(eng.inbox_action(args.project_id, args.action, agent_params(json.loads(args.params or "{}")), actor="cli")))
        elif args.cmd == "tests":
            _print(eng.tests_action(args.project_id, args.action, agent_params(json.loads(args.params or "{}")), actor="cli"))
        elif args.cmd == "facts":
            _print(eng.facts_action(args.project_id, args.action, agent_params(json.loads(args.params or "{}")), actor="cli"))
        elif args.cmd == "electrical":
            _print(asyncio.run(eng.electrical_action(args.project_id, args.action, agent_params(json.loads(args.params or "{}")), actor="cli")))
        elif args.cmd == "software":
            _print(asyncio.run(eng.software_action(args.project_id, args.action, agent_params(json.loads(args.params or "{}")), actor="cli")))
        elif args.cmd == "connections":
            _print(asyncio.run(eng.connections_action(args.project_id, args.action, agent_params(json.loads(args.params or "{}")), actor="cli")))
        elif args.cmd == "reception":
            _print(asyncio.run(eng.talk_external_service(args.message, project_id=args.project_id)))
        elif args.cmd == "bridges":
            _print(asyncio.run(eng.bridges_action(args.action, agent_params(json.loads(args.params or "{}")), actor="cli")))
        elif args.cmd == "workflow":
            _print(eng.workflow_action(args.project_id, args.action, agent_params(json.loads(args.params or "{}")), actor="cli"))
        elif args.cmd == "cobuilder":
            _print(eng.cobuilder_action(args.project_id, args.action, agent_params(json.loads(args.params or "{}")), actor=args.actor))
        elif args.cmd == "mentor":
            _print(asyncio.run(eng.mentor_action(args.project_id, args.action, agent_params(json.loads(args.params or "{}")), actor=args.actor)))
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
        if getattr(args, "project_id", None) and args.cmd != "view":
            from . import viewer

            viewer.refresh(eng.ledger(args.project_id))
    except EngineError as exc:
        print(json.dumps({"error": str(exc)}), file=sys.stderr)
        return 1
    except MissingLibrary as exc:
        print(json.dumps({"error": str(exc)}), file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
