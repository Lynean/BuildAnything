"""Parallel Mentor agent: explains what each department just built and why, without ever blocking the build.

Runs strictly off the critical path in a background task whenever a department or Co-Builder finishes work
(or on demand from the UI). It only reads project files, their top-of-file description blocks, git summaries,
and ledger records — it never writes code, never mutates engineering records, and never holds up a gate.
Every explanation and follow-up Q&A is appended to the ledger (`mentor.explained`, `mentor.qa`) so it streams
live to the frontend and survives reloads.
"""
from __future__ import annotations

import asyncio
import ast
import json
import os
import re
import subprocess
import uuid
from pathlib import Path
from typing import Any

from pydantic import BaseModel, Field

from . import gates, workflow
from .ledger import Actor, Ledger, LedgerError

MENTOR_ACTOR = Actor.agent("mentor")
VALID_DEPTHS = ("plain", "engineer", "deep_dive")
DEFAULT_CONFIG: dict[str, Any] = {
    "enabled": True,
    "auto_explain": True,
    "depth": "plain",
    "max_spend_usd": 1.0,
}

# Event kinds that represent a completed unit of department/co-builder/milestone work.
EXPLAINABLE_KINDS = {
    "cobuilder.deliverable",
    "cobuilder.test_result",
    "cobuilder.completed",
    "gate.approved",
    "hq.finished",
    "dept.message",
    "protocol.report",
}

# In-flight dedup keys: (str(ledger.root), trigger_event_id)
_IN_FLIGHT: set[tuple[str, str]] = set()
_BG_TASKS: set[asyncio.Task[Any]] = set()


class MentorError(LedgerError):
    pass


class MentorExplanationOut(BaseModel):
    headline: str = Field(..., description="One-sentence plain-English headline explaining the key outcome.")
    what_happened: list[str] = Field(default_factory=list, description="2-4 concrete bullet points of what was done.")
    reasoning: str = Field(..., description="Why this engineering approach/trade-off was chosen over alternatives.")
    concepts: list[str] = Field(default_factory=list, description="1-4 bite-sized technical concepts worth knowing.")
    watch_out: str = Field(default="", description="One honest caveat, assumption, or thing to verify next.")


class MentorAnswerOut(BaseModel):
    answer: str = Field(..., description="Clear, grounded answer to the person's follow-up question.")
    related_files: list[str] = Field(default_factory=list, description="Relevant project file paths referenced.")
    suggested_followups: list[str] = Field(default_factory=list, description="1-2 natural next questions.")


# ---------------------------------------------------------------------------
# Configuration & Ledger Folding
# ---------------------------------------------------------------------------

def config(ledger: Ledger) -> dict[str, Any]:
    """Fold the project's Mentor settings from the ledger."""
    cfg = dict(DEFAULT_CONFIG)
    for ev in ledger.events():
        if ev["kind"] != "mentor.config":
            continue
        d = ev["data"]
        if "enabled" in d:
            cfg["enabled"] = bool(d["enabled"])
        if "auto_explain" in d:
            cfg["auto_explain"] = bool(d["auto_explain"])
        if d.get("depth") in VALID_DEPTHS:
            cfg["depth"] = str(d["depth"])
        if "max_spend_usd" in d:
            try:
                cfg["max_spend_usd"] = max(0.0, float(d["max_spend_usd"]))
            except (TypeError, ValueError):
                pass
    return cfg


def set_config(
    ledger: Ledger,
    *,
    enabled: bool | None = None,
    auto_explain: bool | None = None,
    depth: str | None = None,
    max_spend_usd: float | None = None,
    actor: Actor | None = None,
) -> dict[str, Any]:
    """Persist Mentor settings in the project's append-only ledger."""
    payload: dict[str, Any] = {}
    if enabled is not None:
        payload["enabled"] = bool(enabled)
    if auto_explain is not None:
        payload["auto_explain"] = bool(auto_explain)
    if depth is not None:
        d = str(depth).strip().lower()
        if d not in VALID_DEPTHS:
            raise MentorError(f"depth must be one of {', '.join(VALID_DEPTHS)}")
        payload["depth"] = d
    if max_spend_usd is not None:
        val = float(max_spend_usd)
        if val < 0:
            raise MentorError("max_spend_usd cannot be negative.")
        payload["max_spend_usd"] = round(val, 4)
    if payload:
        ledger.append(actor or Actor.human(), "mentor.config", **payload)
    return config(ledger)


def is_explainable_event(ev: dict[str, Any]) -> bool:
    """Return True if an event represents a completed department or milestone task worth explaining."""
    kind = str(ev.get("kind", ""))
    if kind not in EXPLAINABLE_KINDS:
        return False
    d = ev.get("data") or {}
    if kind == "dept.message":
        if d.get("internal"):
            return False
        role = str(d.get("role", "")).lower()
        if role not in ("assistant", "department", "lead", "agent"):
            return False
        if len(str(d.get("text", "")).strip()) < 24:
            return False
    if kind == "hq.finished" and not d.get("label"):
        return False
    return True


def _department_for_event(ev: dict[str, Any]) -> str:
    kind = str(ev.get("kind", ""))
    d = ev.get("data") or {}
    if d.get("department"):
        return str(d["department"]).strip().title()
    if kind == "gate.approved":
        return "Gate"
    if kind.startswith("cobuilder."):
        return "Co-Builder"
    if kind == "hq.finished":
        lbl = str(d.get("label", ""))
        for dept in ("Mechanical", "Electrical", "Software", "Simulation", "Research", "Procurement"):
            if dept.lower() in lbl.lower():
                return dept
        return "Headquarters"
    return "Engineering"


def list_explainable_events(ledger: Ledger, *, only_unexplained: bool = False, limit: int = 20) -> list[dict[str, Any]]:
    """Return recent explainable events (newest first), optionally filtering out ones already explained."""
    events = ledger.events()
    explained_triggers: set[str] = set()
    for ev in events:
        if ev["kind"] == "mentor.explained":
            tid = str((ev.get("data") or {}).get("trigger_event_id", ""))
            if tid:
                explained_triggers.add(tid)

    out: list[dict[str, Any]] = []
    for ev in reversed(events):
        if not is_explainable_event(ev):
            continue
        if only_unexplained and ev["id"] in explained_triggers:
            continue
        d = ev.get("data") or {}
        title = str(
            d.get("title")
            or d.get("label")
            or (f"Gate {d.get('gate')} Approved" if ev["kind"] == "gate.approved" else "")
            or str(d.get("text", ""))[:80]
            or ev["kind"]
        ).strip()
        out.append({
            "id": ev["id"],
            "at": ev["at"],
            "kind": ev["kind"],
            "department": _department_for_event(ev),
            "title": title,
            "explained": ev["id"] in explained_triggers,
        })
        if len(out) >= limit:
            break
    return out


def summary(ledger: Ledger, limit: int = 30) -> dict[str, Any]:
    """Fold all Mentor explanations, Q&A threads, and settings for the UI & API."""
    cfg = config(ledger)
    events = ledger.events()
    notes_by_id: dict[str, dict[str, Any]] = {}
    note_order: list[str] = []
    general_qa: list[dict[str, Any]] = []
    mentor_spend = 0.0

    for ev in events:
        kind = ev["kind"]
        d = ev.get("data") or {}
        if kind == "mentor.explained":
            nid = str(d.get("note_id") or ev["id"])
            mentor_spend += float(d.get("cost_usd", 0.0) or 0.0)
            note = {
                "id": nid,
                "eventId": ev["id"],
                "triggerEventId": str(d.get("trigger_event_id", "")),
                "triggerKind": str(d.get("trigger_kind", "")),
                "at": ev["at"],
                "department": str(d.get("department", "Engineering")),
                "depth": str(d.get("depth", "plain")),
                "source": str(d.get("source", "grounded_local")),
                "headline": str(d.get("headline", "")),
                "whatHappened": list(d.get("what_happened") or []),
                "reasoning": str(d.get("reasoning", "")),
                "concepts": list(d.get("concepts") or []),
                "watchOut": str(d.get("watch_out", "")),
                "files": list(d.get("files") or []),
                "qa": notes_by_id[nid]["qa"] if nid in notes_by_id else [],
            }
            if nid not in notes_by_id:
                note_order.append(nid)
            notes_by_id[nid] = note
        elif kind == "mentor.qa":
            mentor_spend += float(d.get("cost_usd", 0.0) or 0.0)
            qa_item = {
                "id": ev["id"],
                "at": ev["at"],
                "noteId": str(d.get("note_id", "")),
                "question": str(d.get("question", "")),
                "answer": str(d.get("answer", "")),
                "relatedFiles": list(d.get("related_files") or []),
                "suggestedFollowups": list(d.get("suggested_followups") or []),
                "source": str(d.get("source", "grounded_local")),
            }
            nid = qa_item["noteId"]
            if nid and nid in notes_by_id:
                notes_by_id[nid]["qa"].append(qa_item)
            else:
                general_qa.append(qa_item)

    ordered = [notes_by_id[nid] for nid in reversed(note_order)][:limit]
    unexplained = list_explainable_events(ledger, only_unexplained=True, limit=12)
    return {
        "config": cfg,
        "notes": ordered,
        "generalQa": general_qa[-20:],
        "unexplainedCount": len(unexplained),
        "unexplained": unexplained,
        "spendUsd": round(mentor_spend, 4),
        "inFlight": sum(1 for root_s, _ in _IN_FLIGHT if root_s == str(ledger.root)),
    }


# ---------------------------------------------------------------------------
# Grounded Evidence Collection (Reads Top-of-File Description Blocks & Diffs)
# ---------------------------------------------------------------------------

def _extract_description_block(path: Path) -> str:
    """Read the top-of-file description block (docstring or header comment) from a source file."""
    if not path.is_file() or path.stat().st_size > 400_000:
        return ""
    ext = path.suffix.lower()
    try:
        raw = path.read_text(encoding="utf-8", errors="replace")[:4000]
    except OSError:
        return ""

    if ext == ".py":
        try:
            mod = ast.parse(raw)
            doc = ast.get_docstring(mod)
            if doc:
                return doc.strip()[:600]
        except SyntaxError:
            pass
        m = re.match(r'\s*(?:"""([\s\S]*?)"""|\'\'\'([\s\S]*?)\'\'\')', raw)
        if m:
            return (m.group(1) or m.group(2) or "").strip()[:600]

    if ext in (".pas",):
        m = re.match(r"\s*\{([\s\S]*?)\}", raw)
        if m:
            return m.group(1).strip()[:600]

    if ext in (".js", ".ts", ".css", ".c", ".cpp", ".h", ".hpp"):
        m = re.match(r"\s*/\*+([\s\S]*?)\*/", raw)
        if m:
            cleaned = re.sub(r"^\s*\*\s?", "", m.group(1), flags=re.MULTILINE).strip()
            return cleaned[:600]
        comment_lines: list[str] = []
        for line in raw.splitlines()[:12]:
            s = line.strip()
            if s.startswith("//"):
                comment_lines.append(s[2:].strip())
            elif comment_lines:
                break
        if comment_lines:
            return " ".join(comment_lines)[:600]

    if ext in (".md", ".txt"):
        paras = [p.strip() for p in raw.split("\n\n") if p.strip()]
        return "\n".join(paras[:2])[:600]

    if ext == ".html":
        title_m = re.search(r"<title>(.*?)</title>", raw, re.IGNORECASE | re.DOTALL)
        comment_m = re.search(r"<!--([\s\S]*?)-->", raw)
        parts = []
        if title_m:
            parts.append(title_m.group(1).strip())
        if comment_m:
            parts.append(comment_m.group(1).strip())
        return " — ".join(parts)[:600]

    return ""


def _git_commit_stat(root: Path, commit: str) -> str:
    if not commit or not (root / ".git").exists():
        return ""
    try:
        res = subprocess.run(
            ["git", "show", "--stat", "--oneline", commit],
            cwd=str(root),
            capture_output=True,
            text=True,
            timeout=5,
        )
        if res.returncode == 0:
            return res.stdout.strip()[:800]
    except Exception:
        pass
    return ""


def _project_meta(state: Any, ledger: Ledger) -> tuple[str, str]:
    proj = getattr(state, "project", None) or {}
    if isinstance(proj, dict):
        name = str(proj.get("name") or ledger.root.name)
        aim = str(proj.get("aim") or "")
    else:
        name = str(getattr(state, "name", None) or ledger.root.name)
        aim = str(getattr(state, "aim", None) or "")
    return name, aim


def build_evidence_bundle(ledger: Ledger, trigger_event: dict[str, Any]) -> dict[str, Any]:
    """Gather factual, read-only evidence for a completed event so the Mentor never guesses."""
    state = ledger.state()
    proj_name, proj_aim = _project_meta(state, ledger)
    d = trigger_event.get("data") or {}
    dept = _department_for_event(trigger_event)
    rel_files = [str(f) for f in (d.get("files") or []) if str(f).strip()][:12]

    file_descriptions: list[dict[str, str]] = []
    for rel in rel_files:
        p = (ledger.root / rel).resolve()
        try:
            p.relative_to(ledger.root.resolve())
        except ValueError:
            continue
        desc = _extract_description_block(p)
        file_descriptions.append({
            "path": rel,
            "exists": str(p.exists()),
            "description_block": desc,
        })

    # If event didn't carry explicit files, look at recent git/deliverable clues in text
    if not file_descriptions and d.get("text"):
        found_paths = re.findall(r"[A-Za-z0-9_./-]+\.(?:py|js|html|css|cpp|h|pas|md|json|step|stl|dxf|csv)", str(d["text"]))
        for fp in list(dict.fromkeys(found_paths))[:6]:
            p = (ledger.root / fp).resolve()
            if p.is_file():
                file_descriptions.append({
                    "path": fp,
                    "exists": "True",
                    "description_block": _extract_description_block(p),
                })

    active_dirs = [
        {"title": x["title"], "target": x["target"], "instruction": x["instruction"][:200]}
        for x in workflow.directives(ledger, only_enabled=True)[:6]
    ]

    return {
        "project_name": proj_name,
        "project_aim": proj_aim,
        "current_gate": gates.current_gate(state),
        "department": dept,
        "event_id": trigger_event["id"],
        "event_kind": trigger_event["kind"],
        "event_at": trigger_event["at"],
        "actor": (trigger_event.get("actor") or {}).get("name", "agent"),
        "title": str(d.get("title") or d.get("label") or trigger_event["kind"]),
        "summary": str(d.get("summary") or d.get("text") or d.get("outputTail") or "")[:2000],
        "status": str(d.get("status") or ("ok" if d.get("ok", True) else "failed")),
        "metrics": dict(d.get("metrics") or {}),
        "files": [f["path"] for f in file_descriptions],
        "file_descriptions": file_descriptions,
        "git_stat": _git_commit_stat(ledger.root, str(d.get("commit", ""))),
        "active_directives": active_dirs,
    }


# ---------------------------------------------------------------------------
# Explanation Synthesis (Fast LLM when keyed + Grounded Local Fallback)
# ---------------------------------------------------------------------------

_CONCEPT_HINTS: list[tuple[str, str]] = [
    (r"l-system|branch|pipe|taper", "Parametric 3D L-System & Pipe-Model Tapering"),
    (r"pepper|pyramid|45|acrylic|hologram", "45° Pepper's Ghost Optical Reflection"),
    (r"esp32|st7701|ips|rgb565|fpc", "ESP32-S3 RGB565 Display Pipeline"),
    (r"i2c|pull-up|apds|veml|0x39|0x10", "Shared I²C Bus & 4.7 kΩ Pull-Ups"),
    (r"buck|sy8089|ldo|vbus|usb-c|esd", "Synchronous Buck Regulation & USB-C ESD Protection"),
    (r"i2s|max98357|audio|speaker|ambience", "Class-D I²S Audio Synthesis"),
    (r"sk6812|rgbw|underglow|led", "Addressable RGBW Timing & Diffuser Optics"),
    (r"altium|delphi|schserver|pcbserver|x2\.exe|runscript", "Altium DelphiScript IPC Automation"),
    (r"fusion|step|stl|dxf|cad|enclosure", "Parametric CAD & Manufacturing Exports (STEP/STL/DXF)"),
    (r"pytest|verify|test|assert", "Deterministic Verification & Regression Testing"),
    (r"fps|sprite|canvas|filter|render", "Zero-Filter Pre-Baked Sprite Rendering (60 FPS)"),
    (r"gate|ledger|event|sse|directive", "Event-Sourced Engineering Ledger & Human Authority"),
]


def _extract_concepts(text: str) -> list[str]:
    low = text.lower()
    hits: list[str] = []
    for pattern, label in _CONCEPT_HINTS:
        if re.search(pattern, low):
            hits.append(label)
        if len(hits) >= 4:
            break
    if not hits:
        hits.append("Engineering Traceability & Design Verification")
    return hits


def _local_grounded_explanation(bundle: dict[str, Any], depth: str) -> MentorExplanationOut:
    """Synthesize a crisp, evidence-grounded explanation directly from real artifacts & description blocks."""
    dept = bundle["department"]
    title = bundle["title"]
    raw_summary = bundle["summary"].strip()
    kind = bundle["event_kind"]
    files = bundle["file_descriptions"]

    if kind == "cobuilder.test_result":
        ok = bundle["status"] == "ok"
        headline = f"{dept} verification {'passed' if ok else 'flagged a failure'}: {title}"
    elif kind == "gate.approved":
        headline = f"Milestone locked: {title} — ready to proceed with verified artifacts"
    else:
        headline = f"{dept} completed: {title}"

    what_happened: list[str] = []
    if raw_summary:
        # Split into crisp sentences (up to 3)
        sents = [s.strip() for s in re.split(r"(?<=[.!?])\s+", raw_summary) if len(s.strip()) > 12]
        for s in sents[:3]:
            what_happened.append(s[:220])
    if files:
        file_names = ", ".join(Path(f["path"]).name for f in files[:5])
        more = f" (+{len(files) - 5} more)" if len(files) > 5 else ""
        what_happened.append(f"Produced/updated {len(files)} artifact(s): {file_names}{more}.")
    for f in files[:2]:
        if f["description_block"]:
            first_line = f["description_block"].splitlines()[0].strip()[:180]
            what_happened.append(f"{Path(f['path']).name}: {first_line}")
    if not what_happened:
        what_happened.append(f"{dept} recorded `{kind}` against project {bundle['project_name']}.")

    # Build tailored reasoning by depth level
    combined_corpus = " ".join(
        [title, raw_summary, bundle["project_aim"]] + [f["description_block"] for f in files]
    )
    concepts = _extract_concepts(combined_corpus)

    if depth == "deep_dive":
        desc_notes = " | ".join(
            f"{Path(f['path']).name}: {f['description_block'][:160]}"
            for f in files if f["description_block"]
        )
        reasoning = (
            f"Architectural rationale for {bundle['project_name']} at {bundle['current_gate']}: "
            f"this {dept.lower()} step anchors the design directly to verifiable files and deterministic checks "
            f"rather than unverified prose. "
            + (f"Module description blocks confirm scope: {desc_notes}. " if desc_notes else "")
            + (f"Git summary: {bundle['git_stat'][:220]}." if bundle["git_stat"] else "Changes were recorded atomically in the project ledger so downstream departments share a single source of truth.")
        )
    elif depth == "engineer":
        reasoning = (
            f"At {bundle['current_gate']}, {dept} locked down {title} to reduce cross-discipline integration risk "
            f"for \"{bundle['project_aim'][:140]}\". Key technical pillars involved: {', '.join(concepts[:3])}."
        )
    else:
        reasoning = (
            f"This step moves \"{bundle['project_name']}\" forward cleanly at {bundle['current_gate']}: "
            f"instead of guessing later, {dept} captured concrete, testable artifacts now so every other part "
            f"(mechanics, electronics, software) stays aligned on the exact same specs."
        )

    if kind == "cobuilder.test_result" and bundle["status"] != "ok":
        watch_out = "This verification failed — inspect the output log and fix the root cause before treating the deliverable as ready."
    elif files:
        watch_out = f"Double-check that changes in {Path(files[0]['path']).name} still match downstream mechanical/electrical tolerances before the next gate."
    else:
        watch_out = "Review the recorded output and ask a follow-up below if any assumption or trade-off feels unclear."

    return MentorExplanationOut(
        headline=headline[:200],
        what_happened=what_happened[:4],
        reasoning=reasoning[:900],
        concepts=concepts,
        watch_out=watch_out[:300],
    )


def _local_grounded_answer(
    ledger: Ledger,
    question: str,
    note: dict[str, Any] | None,
    depth: str,
) -> MentorAnswerOut:
    """Answer a follow-up question locally from project files, description blocks, and Mentor context."""
    q_low = question.lower()
    state = ledger.state()
    related_files: list[str] = []
    evidence_bits: list[str] = []

    if note:
        related_files.extend(note.get("files") or [])
        evidence_bits.append(f"Context from '{note['headline']}': {note['reasoning']}")
        for rel in (note.get("files") or [])[:5]:
            p = (ledger.root / rel).resolve()
            desc = _extract_description_block(p)
            if desc:
                evidence_bits.append(f"{rel} header block: {desc[:260]}")

    # Search project files for keywords from the user's question
    keywords = [w for w in re.findall(r"[a-z0-9_+-]{3,}", q_low) if w not in {"what", "why", "how", "does", "this", "that", "with", "from", "the", "and", "for", "about", "explain"}]
    matched_snippets: list[str] = []
    if keywords:
        for p in sorted(ledger.root.rglob("*")):
            if len(matched_snippets) >= 3:
                break
            if not p.is_file() or p.suffix.lower() not in (".py", ".js", ".html", ".md", ".pas", ".cpp", ".h", ".csv", ".ini"):
                continue
            if ".git" in p.parts or "__pycache__" in p.parts:
                continue
            try:
                text = p.read_text(encoding="utf-8", errors="replace")[:12000]
            except OSError:
                continue
            score = sum(1 for kw in keywords if kw in text.lower())
            if score >= max(1, min(2, len(keywords))):
                rel = p.relative_to(ledger.root).as_posix()
                if rel not in related_files:
                    related_files.append(rel)
                desc = _extract_description_block(p)
                if desc:
                    matched_snippets.append(f"`{rel}`: {desc[:240]}")
                else:
                    # Extract first matching line
                    for line in text.splitlines():
                        if any(kw in line.lower() for kw in keywords):
                            matched_snippets.append(f"`{rel}` -> {line.strip()[:180]}")
                            break

    parts: list[str] = []
    if matched_snippets:
        parts.append("Here is what the project files actually implement:\n- " + "\n- ".join(matched_snippets))
    if note and note.get("whatHappened"):
        parts.append("From this task: " + " ".join(note["whatHappened"][:2]))
    if note and note.get("reasoning"):
        parts.append("Reasoning: " + note["reasoning"])
    if not parts:
        proj_name, _proj_aim = _project_meta(state, ledger)
        parts.append(
            f"For project {proj_name} ({gates.current_gate(state)}), "
            f"I searched the project artifacts for \"{question}\" but didn't find a direct code match yet. "
            f"Try mentioning a specific file, component, or department name, or add an OpenAI API key under Connectors for deeper free-form Mentor reasoning."
        )

    depth_hint = ""
    if depth == "deep_dive" and related_files:
        depth_hint = f"\n\nDeep-dive pointer: inspect {', '.join(related_files[:3])} in Deliverables & Visuals to see exact parameters and tolerances."

    return MentorAnswerOut(
        answer=("\n\n".join(parts) + depth_hint)[:1800],
        related_files=related_files[:6],
        suggested_followups=[
            "What trade-offs or alternatives could we consider here?",
            "What could fail in real hardware or testing for this step?",
        ],
    )


async def _try_llm_explain(bundle: dict[str, Any], depth: str) -> tuple[MentorExplanationOut | None, float]:
    """Use the cheapest Fast-tier OpenAI model if an API key is configured; otherwise return (None, 0.0)."""
    if os.environ.get("BUILDANYTHING_MENTOR_LOCAL_ONLY") == "1":
        return None, 0.0
    try:
        from agents import Agent, AgentOutputSchema, ModelSettings, OpenAIProvider, RunConfig, Runner
        from openai.types.shared import Reasoning
        from .gateway import OPENAI_TIERS, PRICES, cost_usd
        from .providers import KeyringStore, find_key

        key, _src = find_key(KeyringStore(), "OPENAI_API_KEY")
        if not key:
            return None, 0.0

        depth_guide = {
            "plain": "Write in crystal-clear, jargon-free plain English so a maker/student immediately grasps what happened and why.",
            "engineer": "Write like a senior hardware/software mentor explaining engineering trade-offs, specs, and integration choices concisely.",
            "deep_dive": "Give a rich technical deep-dive referencing exact interfaces, constraints, edge cases, and failure modes.",
        }[depth]

        instructions = (
            "You are BuildAnything's parallel Mentor agent. Your ONLY job is to teach the human what a department "
            "just completed and explain the real engineering reasoning behind it. Stay 100% grounded in the provided "
            "evidence bundle — never invent files, numbers, or tests that aren't in the evidence. "
            + depth_guide
        )
        model_name = OPENAI_TIERS["Fast"]
        agent = Agent(
            name="Mentor",
            instructions=instructions,
            model=model_name,
            output_type=AgentOutputSchema(MentorExplanationOut, strict_json_schema=False),
            model_settings=ModelSettings(reasoning=Reasoning(effort="low")),
        )
        result = await asyncio.wait_for(
            Runner.run(
                agent,
                json.dumps(bundle, ensure_ascii=False, indent=1)[:14000],
                max_turns=2,
                run_config=RunConfig(model_provider=OpenAIProvider(api_key=key, use_responses=True), tracing_disabled=True),
            ),
            timeout=25.0,
        )
        cost = 0.0
        price = PRICES.get(model_name)
        if price and getattr(result, "context_wrapper", None):
            usage = getattr(result.context_wrapper, "usage", None)
            if usage:
                cost = cost_usd(price, usage)
        out = result.final_output
        if isinstance(out, MentorExplanationOut):
            return out, cost
    except Exception:
        pass
    return None, 0.0


async def _try_llm_ask(
    question: str,
    context_payload: dict[str, Any],
    depth: str,
) -> tuple[MentorAnswerOut | None, float]:
    """Answer a follow-up question via Fast-tier LLM if keyed; otherwise return (None, 0.0)."""
    if os.environ.get("BUILDANYTHING_MENTOR_LOCAL_ONLY") == "1":
        return None, 0.0
    try:
        from agents import Agent, AgentOutputSchema, ModelSettings, OpenAIProvider, RunConfig, Runner
        from openai.types.shared import Reasoning
        from .gateway import OPENAI_TIERS, PRICES, cost_usd
        from .providers import KeyringStore, find_key

        key, _src = find_key(KeyringStore(), "OPENAI_API_KEY")
        if not key:
            return None, 0.0

        instructions = (
            f"You are BuildAnything's interactive Mentor (depth={depth}). Answer the person's question clearly, "
            "honestly, and concisely using ONLY the grounded project evidence provided. Explain *why* decisions "
            "were made and name concrete alternatives or trade-offs when asked."
        )
        model_name = OPENAI_TIERS["Fast"]
        agent = Agent(
            name="MentorQA",
            instructions=instructions,
            model=model_name,
            output_type=AgentOutputSchema(MentorAnswerOut, strict_json_schema=False),
            model_settings=ModelSettings(reasoning=Reasoning(effort="low")),
        )
        prompt = f"Question:\n{question}\n\nGrounded Project Context:\n{json.dumps(context_payload, ensure_ascii=False, indent=1)[:14000]}"
        result = await Runner.run(
            agent,
            prompt,
            max_turns=2,
            run_config=RunConfig(model_provider=OpenAIProvider(api_key=key, use_responses=True), tracing_disabled=True),
        )
        cost = 0.0
        price = PRICES.get(model_name)
        if price and getattr(result, "context_wrapper", None):
            usage = getattr(result.context_wrapper, "usage", None)
            if usage:
                cost = cost_usd(price, usage)
        out = result.final_output
        if isinstance(out, MentorAnswerOut):
            return out, cost
    except Exception:
        pass
    return None, 0.0


# ---------------------------------------------------------------------------
# Public Operations (Explain, Batch-Explain, Ask, Parallel Scheduler)
# ---------------------------------------------------------------------------

async def explain_event(
    ledger: Ledger,
    trigger_event_id: str,
    *,
    depth: str | None = None,
    force: bool = False,
    use_llm: bool = True,
) -> dict[str, Any]:
    """Generate and persist a grounded Mentor explanation for one ledger event."""
    events = ledger.events()
    target = next((e for e in events if e["id"] == trigger_event_id), None)
    if not target:
        raise MentorError(f"Event not found: {trigger_event_id}")

    cfg = config(ledger)
    chosen_depth = depth if depth in VALID_DEPTHS else cfg["depth"]

    # Check for existing explanation unless forced (e.g. user clicked "Re-explain at Deep Dive")
    existing_note_id = ""
    for ev in reversed(events):
        if ev["kind"] == "mentor.explained" and (ev.get("data") or {}).get("trigger_event_id") == trigger_event_id:
            existing_note_id = str((ev.get("data") or {}).get("note_id") or ev["id"])
            if not force and (ev.get("data") or {}).get("depth") == chosen_depth:
                return summary(ledger)
            break

    bundle = build_evidence_bundle(ledger, target)
    cur_spend = summary(ledger)["spendUsd"]
    allow_llm = use_llm and cur_spend < float(cfg.get("max_spend_usd", 1.0))

    parsed: MentorExplanationOut | None = None
    cost = 0.0
    source = "grounded_local"
    if allow_llm:
        parsed, cost = await _try_llm_explain(bundle, chosen_depth)
        if parsed is not None:
            source = "llm_fast"

    if parsed is None:
        parsed = _local_grounded_explanation(bundle, chosen_depth)

    note_id = existing_note_id or f"mnt_{uuid.uuid4().hex[:10]}"
    ledger.append(
        MENTOR_ACTOR,
        "mentor.explained",
        note_id=note_id,
        trigger_event_id=target["id"],
        trigger_kind=target["kind"],
        department=bundle["department"],
        depth=chosen_depth,
        source=source,
        headline=parsed.headline,
        what_happened=parsed.what_happened,
        reasoning=parsed.reasoning,
        concepts=parsed.concepts,
        watch_out=parsed.watch_out,
        files=bundle["files"],
        cost_usd=round(cost, 6),
    )
    return summary(ledger)


async def explain_recent(
    ledger: Ledger,
    *,
    limit: int = 5,
    depth: str | None = None,
    use_llm: bool = True,
) -> dict[str, Any]:
    """Backfill explanations for up to `limit` recent unexplained department/deliverable tasks."""
    pending = list_explainable_events(ledger, only_unexplained=True, limit=max(1, min(limit, 12)))
    for item in reversed(pending):  # oldest-first so timeline reads naturally
        await explain_event(ledger, item["id"], depth=depth, force=False, use_llm=use_llm)
    return summary(ledger)


def record_explanation(
    ledger: Ledger,
    *,
    department: str,
    headline: str,
    what_happened: list[str],
    reasoning: str,
    concepts: list[str] | None = None,
    watch_out: str = "",
    files: list[str] | None = None,
    trigger_event_id: str = "",
    depth: str = "plain",
    actor: Actor | None = None,
) -> dict[str, Any]:
    """Allow an external Co-Builder (or human) to post a rich Mentor note directly at $0 inner-LLM cost."""
    if not headline.strip():
        raise MentorError("headline is required.")
    note_id = f"mnt_{uuid.uuid4().hex[:10]}"
    ledger.append(
        actor or MENTOR_ACTOR,
        "mentor.explained",
        note_id=note_id,
        trigger_event_id=trigger_event_id,
        trigger_kind="cobuilder.mentor",
        department=department or "Co-Builder",
        depth=depth if depth in VALID_DEPTHS else "plain",
        source="cobuilder",
        headline=headline.strip()[:220],
        what_happened=[str(x).strip()[:240] for x in (what_happened or []) if str(x).strip()][:5],
        reasoning=reasoning.strip()[:1200],
        concepts=[str(x).strip()[:80] for x in (concepts or []) if str(x).strip()][:5],
        watch_out=watch_out.strip()[:300],
        files=[str(x).strip() for x in (files or []) if str(x).strip()][:12],
        cost_usd=0.0,
    )
    return summary(ledger)


async def ask_mentor(
    ledger: Ledger,
    question: str,
    *,
    note_id: str = "",
    depth: str | None = None,
    use_llm: bool = True,
) -> dict[str, Any]:
    """Interactive read-only Q&A anchored to a Mentor note or the whole project."""
    q = question.strip()
    if not q:
        raise MentorError("Ask a question first.")

    snap = summary(ledger)
    cfg = snap["config"]
    chosen_depth = depth if depth in VALID_DEPTHS else cfg["depth"]
    note = next((n for n in snap["notes"] if n["id"] == note_id), None) if note_id else None

    file_blocks: list[dict[str, str]] = []
    for rel in (note.get("files") or [])[:5] if note else []:
        p = (ledger.root / rel).resolve()
        file_blocks.append({"path": rel, "description_block": _extract_description_block(p)})

    state = ledger.state()
    proj_name, proj_aim = _project_meta(state, ledger)
    ctx = {
        "project_name": proj_name,
        "project_aim": proj_aim,
        "current_gate": gates.current_gate(state),
        "note": note,
        "file_description_blocks": file_blocks,
        "recent_notes": [{"headline": n["headline"], "department": n["department"], "files": n["files"]} for n in snap["notes"][:5]],
    }

    parsed: MentorAnswerOut | None = None
    cost = 0.0
    source = "grounded_local"
    if use_llm and snap["spendUsd"] < float(cfg.get("max_spend_usd", 1.0)):
        parsed, cost = await _try_llm_ask(q, ctx, chosen_depth)
        if parsed is not None:
            source = "llm_fast"

    if parsed is None:
        parsed = _local_grounded_answer(ledger, q, note, chosen_depth)

    ev = ledger.append(
        MENTOR_ACTOR,
        "mentor.qa",
        note_id=note["id"] if note else "",
        question=q[:600],
        answer=parsed.answer[:2400],
        related_files=parsed.related_files[:8],
        suggested_followups=parsed.suggested_followups[:3],
        source=source,
        cost_usd=round(cost, 6),
    )
    return {
        "ok": True,
        "qaEventId": ev["id"],
        "answer": parsed.answer,
        "relatedFiles": parsed.related_files,
        "suggestedFollowups": parsed.suggested_followups,
        "source": source,
        "mentor": summary(ledger),
    }


def schedule_for_event(ledger: Ledger, trigger_event_id: str) -> bool:
    """Fire-and-forget parallel Mentor trigger. Never raises and never blocks the build workflow."""
    try:
        cfg = config(ledger)
        if not cfg.get("enabled") or not cfg.get("auto_explain"):
            return False
        key = (str(ledger.root), trigger_event_id)
        if key in _IN_FLIGHT:
            return False
        loop = asyncio.get_running_loop()
    except RuntimeError:
        # No active event loop (e.g., synchronous CLI call) — never block or fail.
        return False
    except Exception:
        return False

    _IN_FLIGHT.add(key)

    async def _worker() -> None:
        try:
            await explain_event(ledger, trigger_event_id, force=False, use_llm=True)
        except Exception:
            # Mentor is strictly best-effort and must never crash the main engineering workflow.
            pass
        finally:
            _IN_FLIGHT.discard(key)

    task = loop.create_task(_worker())
    _BG_TASKS.add(task)
    task.add_done_callback(_BG_TASKS.discard)
    return True
