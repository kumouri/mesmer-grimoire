"""Mnemosyne CLI — argument parsing + human/JSON formatting over the engine (core.py).

Axis flags are generated from the active config, so a config that adds a `components` axis
automatically gets `--components` on recall/capture with no code change.
"""
from __future__ import annotations

import argparse
import datetime as _dt
import json
import os
import sys
from pathlib import Path

from . import core
from .config import Config, ConfigError, load_config

PROG = "mnemosyne"


def _recall_flag(ax: dict) -> str:
    key = ax["context"] if ax["match"] == "glob_scalar" else ax["name"]
    return "--" + key.replace("_", "-")


def _recall_dest(ax: dict) -> str:
    key = ax["context"] if ax["match"] == "glob_scalar" else ax["name"]
    return "ax__" + key


def _capture_dest(ax: dict) -> str:
    return "tg__" + ax["name"]


# ----------------------------------------------------------------------------- parser


def build_parser(cfg: Config) -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog=PROG, description="Mnemosyne reflexion memory engine (stdlib, config-driven).")
    p.add_argument("--repo", help="memory repo path (else $MNEMOSYNE_REPO, else cwd)")
    p.add_argument("--config", help="config path (else $MNEMOSYNE_CONFIG, else <repo>/mnemosyne.config.json, else bundled default)")
    p.add_argument("--format", choices=["text", "json"], default="text")
    sub = p.add_subparsers(dest="cmd", required=True)

    r = sub.add_parser("recall", help="context in -> ranked, budgeted lesson digest out (the hot path)")
    r.add_argument("--from-brief", help="path to a brief (or '-' for stdin); auto-extracts context")
    r.add_argument("--query", help="free-text context; keywords + signals are extracted")
    for ax in cfg.axes:
        r.add_argument(_recall_flag(ax), dest=_recall_dest(ax),
                       help=f"{ax['name']} context ({ax['match']}, csv)")
    r.add_argument("--stage", choices=cfg.stages, help="current lifecycle stage; boosts lessons scoped to it")
    r.add_argument("--top", type=int, default=cfg.recall_top)
    r.add_argument("--min-score", type=float, default=cfg.recall_min_score)
    r.add_argument("--budget", type=int, default=cfg.recall_budget, help="max chars in the text digest (0 = unlimited)")
    r.set_defaults(func=cmd_recall)

    def add_capture_args(cp):
        cp.add_argument("--json", help="read a full lesson JSON object from FILE or '-' (stdin)")
        cp.add_argument("--title")
        cp.add_argument("--lesson", help="the actionable guidance to apply next time")
        cp.add_argument("--category", choices=cfg.categories)
        cp.add_argument("--memory-type", dest="memory_type", choices=cfg.memory_types)
        cp.add_argument("--confidence", choices=cfg.confidence_levels)
        cp.add_argument("--rationale")
        for ax in cfg.axes:
            cp.add_argument("--" + ax["name"].replace("_", "-"), dest=_capture_dest(ax),
                            help=f"trigger.{ax['name']} (csv)")
        cp.add_argument("--stage", choices=cfg.stages, help="lifecycle stage this lesson was learned in (provenance)")
        cp.add_argument("--stages", help="lifecycle stage(s) to recall it in, csv (default: --stage + the front stage; empty = all)")
        cp.add_argument("--spec", help="originating spec/ticket id")
        cp.add_argument("--anchors", help="file:line / url anchors, csv")
        cp.add_argument("--related", help="related lesson ids, csv")
        cp.add_argument("--supersedes", help="lesson ids this replaces, csv (metadata only)")
        cp.add_argument("--supersede", help="single lesson id to mark superseded by this one")
        cp.add_argument("--shared", action="store_true", help="write straight to the shared tier (admin/seed; normally promote instead)")
        cp.add_argument("--captured-by", dest="captured_by",
                        help="provenance for an automated capture, e.g. hook:S1 — pins confidence=medium and "
                             "enforces the auto-store rules (local tier only, never security/supersede/secret)")
        cp.add_argument("--candidate", help="spool candidate id this capture resolves; marks it stored")
        cp.add_argument("--decision-class", dest="decision_class",
                        help="a decision's question class (with --decision-option): a repeat of the same pair "
                             "reinforces this lesson whatever the wording, and counts towards a standard")
        cp.add_argument("--decision-option", dest="decision_option", help="the option the decision chose")
        cp.add_argument("--config-key", dest="config_key",
                        help="the config key this answer maps to, e.g. branchModel.maxBehind (a proposal only)")
        cp.add_argument("--config-value", dest="config_value", help="that key's value, as JSON")
        cp.add_argument("--force", action="store_true", help="bank even if it looks like a transient failure or a near-duplicate (skips hygiene guards)")

    c = sub.add_parser("capture", aliases=["add"], help="save a lesson (decision/convention/...) to the local tier")
    add_capture_args(c)
    c.set_defaults(func=cmd_capture)

    rf = sub.add_parser("reflect", help="save a reflexion lesson from feedback on a prior run (category=failure)")
    add_capture_args(rf)
    rf.add_argument("--reflection-of", dest="reflection_of", help="what went wrong (the feedback that triggered this)")
    rf.set_defaults(func=cmd_reflect)

    store_tiers = [s["tier"] for s in cfg.stores]
    pr = sub.add_parser("promote", help="promote lesson(s) to shared / a broader store + stage the review PR")
    pr.add_argument("id", nargs="*", help="lesson id(s); one or many")
    pr.add_argument("--to", choices=["shared"] + store_tiers, default="shared",
                    help="destination tier: 'shared' (this repo, default) or a configured store (e.g. team)")
    pr.add_argument("--from-file", dest="from_file",
                    help="manifest JSON mapping tiers to id lists: [{\"tier\":\"team\",\"lessons\":[\"L-0007\"]}]")
    pr.add_argument("--push", action="store_true", help="also create the branch, commit, and push (needs git+remote)")
    pr.set_defaults(func=cmd_promote)

    s = sub.add_parser("sync", help="git pull the shared memory + every configured store (refresh before work)")
    s.set_defaults(func=cmd_sync)

    st_ = sub.add_parser("stores", help="list configured shared stores (broader tiers) + their clone/pull status")
    st_.set_defaults(func=cmd_stores)

    rn = sub.add_parser("render", help="regenerate memory/LESSONS.md from the JSONL")
    rn.set_defaults(func=cmd_render)

    li = sub.add_parser("list", help="list lessons (filterable)")
    li.add_argument("--category", choices=cfg.categories)
    li.add_argument("--status", choices=["active", "superseded", "retired"])
    li.add_argument("--tier", choices=["local", "shared"] + store_tiers)
    li.add_argument("--store", choices=["primary"] + store_tiers, help="filter by origin repo")
    li.set_defaults(func=cmd_list)

    sh = sub.add_parser("show", help="print one lesson as JSON")
    sh.add_argument("id")
    sh.set_defaults(func=cmd_show)

    st = sub.add_parser("stats", help="counts by category/tier/status")
    st.set_defaults(func=cmd_stats)

    v = sub.add_parser("validate", help="schema + spine consistency; exit 0 ok / 1 problems")
    v.set_defaults(func=cmd_validate)

    pn = sub.add_parser("prune", help="retire (never delete) low-value lessons + enforce the cap; dry-run unless --apply")
    pn.add_argument("--apply", action="store_true", help="actually retire candidates (default: dry-run preview)")
    pn.add_argument("--cap", type=int, default=cfg.prune_cap)
    pn.add_argument("--max-age-days", dest="max_age_days", type=int, default=cfg.prune_max_age_days)
    pn.set_defaults(func=cmd_prune)

    hy = sub.add_parser("hygiene", help="health report: duplicates, never-recalled, cap headroom, prune candidates")
    hy.add_argument("--cap", type=int, default=cfg.prune_cap)
    hy.add_argument("--max-age-days", dest="max_age_days", type=int, default=cfg.prune_max_age_days)
    hy.set_defaults(func=cmd_hygiene)

    rt = sub.add_parser("retire", help="retire ONE lesson (status->retired + reason); undoes an auto-capture")
    rt.add_argument("id")
    rt.add_argument("--reason", required=True, help="why it is being retired (kept for audit, never deleted)")
    rt.set_defaults(func=cmd_retire)

    from .candidates import RESOLUTIONS, SIGNALS, VERDICTS
    ca = sub.add_parser("candidate", help="the lessons-capture candidate spool (shadow mode: recorded, never stored)")
    csub = ca.add_subparsers(dest="candidate_cmd", required=True)
    cl = csub.add_parser("list", help="list recorded candidates, oldest first")
    cl.add_argument("--signal", choices=sorted(SIGNALS))
    cl.add_argument("--pending", action="store_true", help="only candidates not labelled yet")
    cl.add_argument("--limit", type=int, default=50, help="show the newest N (0 = all)")
    cl.set_defaults(func=cmd_candidate_list)
    cad = csub.add_parser("add", help="record a candidate by hand (or from a script)")
    cad.add_argument("--signal", required=True, choices=sorted(SIGNALS))
    cad.add_argument("--evidence", help="JSON object of pointers (path, tool, exit code); never pasted output")
    cad.add_argument("--session", default="")
    cad.set_defaults(func=cmd_candidate_add)
    clb = csub.add_parser("label", help="record whether a candidate was worth a lesson (precision data)")
    clb.add_argument("id")
    clb.add_argument("verdict", choices=VERDICTS)
    clb.add_argument("--note", default="")
    clb.set_defaults(func=cmd_candidate_label)
    cs = csub.add_parser("stats", help="count and precision of each signal")
    cs.add_argument("--days", type=int, help="only candidates from the last N days")
    cs.add_argument("--current", action="store_true",
                    help="only candidates from the current detectors (older ones don't count towards a signal's precision)")
    cs.set_defaults(func=cmd_candidate_stats)
    ct = csub.add_parser("triage", help="the triage plan for this project's untriaged candidates (read-only)")
    ct.add_argument("--project", help="project to scope to (default: the cwd's repo name)")
    ct.add_argument("--branch", help="branch to scope to (default: the cwd's branch)")
    ct.add_argument("--numbered", action="store_true",
                    help="print the ask items as one numbered question set, for a host with no question tool")
    ct.set_defaults(func=cmd_candidate_triage)
    cre = csub.add_parser("resolve", help="record a triage outcome so a candidate leaves the untriaged set")
    cre.add_argument("id")
    cre.add_argument("outcome", choices=RESOLUTIONS,
                     help="'never' skips the candidate and mutes its kind (never ask about it again)")
    cre.add_argument("--lesson", default="", help="the lesson id a 'stored' outcome produced")
    cre.add_argument("--note", default="")
    cre.set_defaults(func=cmd_candidate_resolve)

    sd = sub.add_parser("standard", help="standards: lessons that recurred across contexts, and promoting them")
    ssub = sd.add_subparsers(dest="standard_cmd", required=True)
    sdl = ssub.add_parser("list", help="lessons carrying context fingerprints: occurrences, contexts, and whether they qualify")
    sdl.set_defaults(func=cmd_standard_list)
    sds = ssub.add_parser("scan", help="raise the S7 'promote to standard?' candidate for every qualifying lesson not yet raised")
    sds.set_defaults(func=cmd_standard_scan)
    sdp = ssub.add_parser("promote", help="promote a recurring local lesson as a standard (a review PR in the shared tier or a store)")
    sdp.add_argument("id", help="local lesson id")
    sdp.add_argument("--to", choices=["shared"] + store_tiers, default="shared",
                     help="destination tier: 'shared' (this repo, default) or a configured store")
    sdp.add_argument("--push", action="store_true", help="also push the review branch (needs git+remote)")
    sdp.add_argument("--candidate", help="the S7 candidate this answers; marks it stored")
    sdp.add_argument("--force", action="store_true", help="promote though the lesson has not met the standard rule")
    sdp.set_defaults(func=cmd_standard_promote)
    sdc = ssub.add_parser("config", help="print the config default a lesson proposes (never written anywhere)")
    sdc.add_argument("id", help="lesson id")
    sdc.set_defaults(func=cmd_standard_config)

    dr = sub.add_parser("doctor", help="what the capture hooks recorded and decided, newest last")
    dr.add_argument("--last", type=int, default=10, help="how many recent decisions to show")
    dr.set_defaults(func=cmd_doctor)

    it = sub.add_parser("init", help="scaffold a memory repo (memory/ + .gitignore [+ config])")
    it.add_argument("--example", help="copy a bundled example config into the repo (e.g. software-eng)")
    it.set_defaults(func=cmd_init)

    cf = sub.add_parser("config", help="print the resolved active config (and its source)")
    cf.set_defaults(func=cmd_config)

    wz = sub.add_parser("wizard", help="interactively build a documented mnemosyne.config.json (self-documenting)")
    wz.add_argument("--output", help="where to write it (default: <repo>/mnemosyne.config.json)")
    wz.add_argument("--force", action="store_true", help="overwrite an existing config without asking")
    wz.set_defaults(func=cmd_wizard)

    se = sub.add_parser("selftest", help="run the zero-dep test suite")
    se.set_defaults(func=cmd_selftest)

    return p


# ----------------------------------------------------------------------------- command handlers


def cmd_recall(cfg, repo, args):
    axes = {}
    for ax in cfg.axes:
        val = getattr(args, _recall_dest(ax), None)
        if val:
            axes[ax["name"]] = val
    from_text = None
    if args.from_brief:
        from_text = sys.stdin.read() if args.from_brief == "-" else Path(args.from_brief).read_text(encoding="utf-8")
    ctx = core.build_recall_context(cfg, from_text=from_text, query=args.query, axes=axes,
                                    stage=args.stage, repo=repo)
    notes = []
    ranked, tier = core.recall(cfg, repo, ctx, top=args.top, min_score=args.min_score, notes=notes)
    print(core.render_digest(cfg, ranked, repo, tier, args.format, args.budget))
    for n in notes:  # unreachable stores never fail recall — just report them
        print(f"  note: {n}", file=sys.stderr)
    return 0


def _capture_fields(cfg, args):
    base = None
    if getattr(args, "json", None):
        raw = sys.stdin.read() if args.json == "-" else Path(args.json).read_text(encoding="utf-8")
        base = json.loads(raw)
    trigger = {}
    for ax in cfg.axes:
        v = getattr(args, _capture_dest(ax), None)
        if v:
            trigger[ax["name"]] = v
    return {
        "base": base, "title": args.title, "lesson": args.lesson, "category": args.category,
        "memory_type": args.memory_type, "confidence": args.confidence, "rationale": args.rationale,
        "trigger": trigger, "stage": args.stage, "stages": args.stages, "spec": args.spec,
        "anchors": args.anchors, "reflection_of": getattr(args, "reflection_of", None),
        "related": args.related, "supersedes": args.supersedes, "shared": args.shared,
        "captured_by": getattr(args, "captured_by", None),
    }


def _fields_with_standards(cfg, repo, args):
    """The capture fields plus Phase 3's: the decision key, the config default, and (in active mode
    only) this capture's context fingerprint. Returns (fields, the project's memory config)."""
    from . import candidates as cd
    from . import standards
    fields = _capture_fields(cfg, args)
    mem_cfg = cd.project_memory_config(Path.cwd())
    cand = None
    if getattr(args, "candidate", None):
        cand = next((c for c in cd.candidates(repo) if c["id"] == args.candidate), None)
    fields.update(standards.capture_fields(
        repo, mem_cfg, candidate=cand, spec=args.spec, stage=args.stage,
        signal=(getattr(args, "captured_by", None) or "").split(":")[-1], cwd=Path.cwd(),
        decision_class=args.decision_class, decision_option=args.decision_option,
        config_key=args.config_key, config_value=args.config_value))
    return fields, mem_cfg


def _after_capture(cfg, repo, res, mem_cfg):
    """Raise S7 if the lesson this capture landed on now meets the standard rule (active mode)."""
    from . import candidates as cd
    from . import standards
    lid = res.get("id") if res.get("action") == "saved" else res.get("dup_id")
    cand = standards.after_capture(cfg, repo, lid, mem_cfg, cd.project_context(Path.cwd()))
    if cand:
        res["standard_candidate"] = cand["id"]


def _resolve_candidate(repo, args, res):
    """If --candidate was given and the capture landed, mark that spool candidate stored."""
    cid = getattr(args, "candidate", None)
    if not cid:
        return
    from . import candidates as cd
    lesson_id = res.get("id") or res.get("dup_id") or ""
    try:
        cd.resolve(repo, cid, "stored", lesson=lesson_id)
    except core.EngineError as e:
        print(f"  note: candidate {cid} not resolved: {e}", file=sys.stderr)


def _print_standard_note(res):
    if res.get("standard_candidate"):
        lid = res.get("id") or res.get("dup_id")
        print(f"  STANDARD?: {lid} has met the standard rule; the next triage asks whether to promote it "
              f"(candidate {res['standard_candidate']}). Nothing is promoted until the answer is yes.")


def _print_capture_result(cfg, res, fmt, kind_label=None):
    if fmt == "json":
        print(json.dumps(res, indent=2))
        return 0
    if res["action"] == "reinforced":
        how = ("the same decision (question class and chosen option)" if res.get("by") == "decision"
               else f"similarity {res['similarity']:.2f} >= {res['threshold']}")
        print(f"REINFORCED: {res['dup_id']} ({how}) — not banking a "
              f"duplicate; its reinforced-count grew, and repeated reinforcement can earn higher confidence.")
        print(f"  If this is genuinely different, re-run with --force; to replace it, use --supersede {res['dup_id']}.")
        print(f"  Announce: reflexion reinforced an existing lesson ({res['dup_id']}) rather than adding a new one.")
        _print_standard_note(res)
        return 0
    where = "SHARED" if res["shared"] else "LOCAL"
    print(f"SAVED: {res['id']} captured to {where} reflexion memory — \"{res['title']}\" "
          f"[{res['category']}/{res['memory_type']}].")
    if kind_label:
        print(f"  ({kind_label})")
    if not res["shared"]:
        print(f"  Not yet shared with the team. Promote for PR review with: {PROG} promote {res['id']}")
    print(f"  Announce: a new lesson was saved to reflexion memory ({res['id']}).")
    _print_standard_note(res)
    return 0


def cmd_capture(cfg, repo, args):
    fields, mem_cfg = _fields_with_standards(cfg, repo, args)
    try:
        res = core.capture(cfg, repo, fields, force=args.force, supersede=args.supersede)
    except core.LowValueError as e:
        print(f"error: {e}", file=sys.stderr)
        return 3
    _resolve_candidate(repo, args, res)
    _after_capture(cfg, repo, res, mem_cfg)
    return _print_capture_result(cfg, res, args.format)


def cmd_reflect(cfg, repo, args):
    fields, mem_cfg = _fields_with_standards(cfg, repo, args)
    try:
        res = core.reflect(cfg, repo, fields, force=args.force, supersede=args.supersede)
    except core.LowValueError as e:
        print(f"error: {e}", file=sys.stderr)
        return 3
    _resolve_candidate(repo, args, res)
    _after_capture(cfg, repo, res, mem_cfg)
    return _print_capture_result(cfg, res, args.format,
                                 kind_label="reflexion: captured from feedback on a prior run")


def _load_manifest(path):
    """Read a promote manifest and normalize to [{'tier':.., 'lessons':[..]}, ..].

    Accepts the array form or a loose {tier: [ids]} object."""
    raw = sys.stdin.read() if path == "-" else Path(path).read_text(encoding="utf-8")
    doc = json.loads(raw)
    if isinstance(doc, dict):
        return [{"tier": t, "lessons": core.csv(ids)} for t, ids in doc.items()]
    groups = []
    for g in doc:
        groups.append({"tier": g["tier"], "lessons": core.csv(g.get("lessons"))})
    return groups


def _print_pr(pr, push, header, where=""):
    """Print the engine's stage_review_pr report: the push outcome, or the steps to run by hand."""
    if pr.get("has_origin") is False:
        print(f"  {pr['error']}")
        return
    if push:
        if pr["pushed"]:
            print(f"  pushed branch {pr['branch']}{where}")
            print(f"  open the PR: gh pr create --fill --head {pr['branch']}")
        else:
            print(f"  {pr['error']}")  # e.g. "git push failed: <stderr>"
    else:
        print(header)
        for cmd in pr["commands"]:
            print(f"    {cmd}")


def _print_shared_promote(res, push):
    pr = res["pr"]
    if pr["is_git"]:
        renamed = f" as {res['shared_id']}" if res["shared_id"] != res["id"] else ""
        print(f"PROMOTED: {res['id']} committed alone{renamed} on review branch {res['branch']} "
              f"(cut from {pr['base']}) — \"{res['title']}\".")
        _print_pr(pr, push, "  Push it and open the review PR:")
        print("  Merging the PR is the approval; the next `mnemosyne sync` retires the local copy.")
    else:
        print(f"PROMOTED: {res['id']} moved local -> shared and marked review=proposed — \"{res['title']}\".")
        print("  note: not a git repo yet — `git init` the memory repo to enable PR promotion.")
    print(f"  Announce: {res['id']} was promoted for team review.")


def _print_export(res, push):
    tier = res["tier"]
    exported = res.get("exported", [])
    if not exported and res.get("skipped"):
        print(f"EXPORT: nothing exported to {tier}.")
    else:
        ids = ", ".join(f"{e['local_id']}->{e['remote_id']}" for e in exported)
        print(f"EXPORTED: {len(exported)} lesson(s) to the '{tier}' store as proposed ({ids}).")
        print("  local originals kept + marked proposed; they retire automatically on `sync` once merged upstream.")
    for sk in res.get("skipped", []):
        print(f"  skipped {sk['id']}: {sk['reason']}")
    pr = res.get("pr")
    if exported and pr:
        if pr["is_git"]:
            _print_pr(pr, push, f"  Push the review branch and open its PR in the '{tier}' store repo:",
                      where=f" in the {tier} store")
        else:
            print(f"  note: the {tier} store is not a git repo — `git init` it to enable PR promotion.")


def cmd_promote(cfg, repo, args):
    # Build the list of (tier, [ids]) groups to promote.
    if args.from_file:
        groups = _load_manifest(args.from_file)
    else:
        if not args.id:
            print("error: give one or more lesson ids, or --from-file a manifest", file=sys.stderr)
            return 2
        groups = [{"tier": args.to, "lessons": list(args.id)}]

    results = []
    for g in groups:
        tier, ids = g["tier"], g["lessons"]
        try:
            res = core.export(cfg, repo, ids, tier, push=args.push)
        except core.EngineError as e:
            print(f"error: {e}", file=sys.stderr)
            return getattr(e, "code", 2)
        results.append(res)

    if args.format == "json":
        print(json.dumps(results if args.from_file else results[0], indent=2))
        return 0

    for res in results:
        if res.get("same_repo"):
            for r in res["results"]:
                _print_shared_promote(r, args.push)
        else:
            _print_export(res, args.push)
    return 0


def cmd_stores(cfg, repo_arg, args):
    from . import stores as _stores
    sts = _stores.resolve_stores(cfg)
    if args.format == "json":
        out = []
        for st in sts:
            d = _stores.store_dir(st)
            out.append({"tier": st.tier, "prefix": st.prefix, "url": st.url, "path": st.path,
                        "readonly": st.readonly, "cache_dir": str(d),
                        "cloned": d.exists() and _stores.is_memory_repo(d)})
        print(json.dumps(out, indent=2))
        return 0
    if not sts:
        print("STORES: none configured. Add a `stores` array to mnemosyne.config.json to federate "
              "with team/enterprise memory repos.")
        return 0
    print(f"STORES: {len(sts)} configured shared tier(s):")
    for st in sts:
        d = _stores.store_dir(st)
        where = st.path or st.url
        status = "ready" if (d.exists() and _stores.is_memory_repo(d)) else ("not fetched" if st.url else "missing")
        ro = " [readonly]" if st.readonly else ""
        print(f"  {st.tier:<12} ({st.prefix}-) {status:<11} {where}{ro}")
        print(f"               cache: {d}")
    if any(st.url and not _stores.store_dir(st).exists() for st in sts):
        print("  Recall reads only fetched stores; run `mnemosyne sync` to clone the rest.")
    return 0


def cmd_sync(cfg, repo, args):
    res = core.sync(cfg, repo)
    if res["ok"]:
        print(f"SYNC: shared reflexion memory up to date @ {res['sha']} — {res['out']}")
    else:
        print(f"SYNC: primary git pull failed: {res['error']}")
    for s in res.get("stores", []):
        state = f"ok @ {s['sha']}" if s["ok"] else f"skipped: {s['note']}"
        print(f"  store {s['tier']}: {state}")
    if res.get("retired"):
        print(f"  retired-on-merge (review PR merged): {', '.join(res['retired'])}")
    return 0 if res["ok"] else 1


def cmd_render(cfg, repo, args):
    p = core.render_lessons_md(cfg, repo)
    n = sum(1 for l in core.load_all(repo)[0] if l.get("status") == "active")
    print(f"RENDER: wrote {p} ({n} active lessons).")
    return 0


def cmd_list(cfg, repo, args):
    rows = core.list_lessons(cfg, repo, category=args.category, status=args.status,
                             tier_filter=args.tier, store_filter=getattr(args, "store", None))
    if args.format == "json":
        print(json.dumps([{"id": l["id"], "category": l["category"], "tier": t, "status": l.get("status"),
                           "confidence": l["confidence"], "title": l["title"]} for l, t in rows], indent=2))
    else:
        print(f"{len(rows)} lesson(s):")
        for l, t in rows:
            print(f"  {l['id']} [{l['category']:<12} {t:<6} {l.get('status', 'active'):<10} {l['confidence']:<6}] {l['title']}")
    return 0


def cmd_show(cfg, repo, args):
    print(json.dumps(core.show(cfg, repo, args.id), indent=2))
    return 0


def cmd_stats(cfg, repo, args):
    s = core.stats(cfg, repo)
    if args.format == "json":
        print(json.dumps(s, indent=2))
        return 0
    print(f"STATS: {s['total']} lessons ({s['active']} active, {s['retired']} retired) @ {s['sha']}")
    print("  tiers: " + ", ".join(f"{k}={v}" for k, v in sorted(s.get("by_tier", {}).items())))
    print("  by category: " + ", ".join(f"{k}={v}" for k, v in sorted(s["by_category"].items())))
    if s["most_used"]:
        print("  most-used: " + ", ".join(f"{i}({n})" for i, n in s["most_used"]))
    if s["most_reinforced"]:
        print("  most-reinforced: " + ", ".join(f"{i}({n})" for i, n in s["most_reinforced"]))
    return 0


def cmd_validate(cfg, repo, args):
    res = core.validate(cfg, repo)
    if args.format == "json":
        print(json.dumps(res, indent=2))
    else:
        print(f"VALIDATE: {'OK' if res['ok'] else str(len(res['problems'])) + ' problem(s)'} — "
              f"{res['counts']['total']} lessons ({res['counts']['shared']} shared, "
              f"{res['counts']['local']} local) @ {res['sha']}")
        for pb in res["problems"]:
            print(f"  - {pb}")
        if res["render_stale"]:
            print("  - note: LESSONS.md is stale; run `mnemosyne render`")
    return 0 if res["ok"] else 1


def cmd_prune(cfg, repo, args):
    res = core.prune(cfg, repo, apply=args.apply, cap=args.cap, max_age_days=args.max_age_days)
    if args.format == "json":
        print(json.dumps(res, indent=2))
        return 0
    if res["count"] == 0:
        print(f"PRUNE: nothing to retire — {res['active']} active lesson(s) within cap {res['cap']}, none aged out.")
        return 0
    verb = "RETIRED" if res["applied"] else "would retire (dry-run — pass --apply to commit)"
    print(f"PRUNE: {res['count']} candidate(s) {verb}:")
    for lid, d in sorted(res["candidates"].items()):
        print(f"  {lid} [{d['category']}/{d['tier']}] \"{d['title']}\" — {d['reason']}")
    if not res["applied"]:
        print("  (retire = status->retired + reason; the record is KEPT for audit, never deleted.)")
        return 0
    print(f"  retired {res['count']} lesson(s) (kept for audit); LESSONS.md re-rendered.")
    if res["shared_touched"]:
        print("  note: shared lessons changed — commit memory/lessons.jsonl (a reviewed change, like a promotion).")
    print(f"  Announce: reflexion retired {res['count']} low-value lesson(s).")
    return 0


def cmd_hygiene(cfg, repo, args):
    h = core.hygiene(cfg, repo, cap=args.cap, max_age_days=args.max_age_days)
    if args.format == "json":
        print(json.dumps(h, indent=2))
        return 0
    print(f"HYGIENE: {h['active']} active / {h['total']} total @ {h['sha']} (cap {h['cap']}, max-age {h['max_age_days']}d)")
    over = h["over"]
    print(f"  cap: {'OVER by ' + str(over) if over > 0 else 'within (' + str(-over) + ' headroom)'}")
    never = h["never_recalled"]
    print(f"  never-recalled active: {len(never)}"
          + (f" — {', '.join(never[:8])}{'...' if len(never) > 8 else ''}" if never else ""))
    dups = h["duplicate_pairs"]
    if dups:
        print(f"  near-duplicate pairs (>={cfg.dup_threshold}): "
              + ", ".join(f"{a}~{b}({sc:.2f})" for a, b, sc in dups[:8])
              + (f" (+{len(dups) - 8} more)" if len(dups) > 8 else ""))
    else:
        print("  near-duplicate pairs: none")
    print(f"  prune candidates: {h['prune_candidates']}"
          + (" — run `mnemosyne prune` to review" if h["prune_candidates"] else ""))
    return 0


def _candidate_line(c):
    ctx = c.get("context") or {}
    where = ctx.get("repo", "") + (f"@{ctx['branch']}" if ctx.get("branch") else "")
    state = c.get("verdict") or "pending"
    head = (f"  {c['id']}  {c['signal']} {c.get('name', '')}  {state}  {c.get('ts', '')[:16].replace('T', ' ')}"
            f"  {c.get('host', '')}  {where}").rstrip()
    ev = c.get("evidence") or {}
    if ev.get("match"):
        detail = f"match \"{ev['match']}\": \"{ev.get('excerpt', '')}\""
    else:
        detail = ", ".join(f"{k}={v}" for k, v in ev.items())
    lines = [head] + ([f"      {detail}"] if detail else [])
    if c.get("note"):
        lines.append(f"      note: {c['note']}")
    return lines


def cmd_candidate_list(cfg, repo, args):
    from . import candidates as cd
    rows = cd.candidates(repo)
    if args.signal:
        rows = [c for c in rows if c["signal"] == args.signal]
    if args.pending:
        rows = [c for c in rows if not c.get("verdict")]
    shown = rows[-args.limit:] if args.limit else rows
    if args.format == "json":
        print(json.dumps(shown, indent=2))
        return 0
    pending = sum(1 for c in rows if not c.get("verdict"))
    print(f"CANDIDATES: {len(rows)} ({pending} pending, {len(rows) - pending} labelled) — shadow mode: "
          f"none was stored as a lesson or asked about.")
    if len(shown) < len(rows):
        print(f"  (showing the newest {len(shown)}; --limit 0 shows all)")
    for c in shown:
        for ln in _candidate_line(c):
            print(ln)
    if pending:
        print(f"  Label each with: {PROG} candidate label <id> lesson|noise [--note \"...\"]")
    return 0


def cmd_candidate_add(cfg, repo, args):
    from . import candidates as cd
    try:
        evidence = json.loads(args.evidence) if args.evidence else {}
    except ValueError as e:
        raise core.EngineError(f"--evidence is not valid JSON: {e}")
    if not isinstance(evidence, dict):
        raise core.EngineError("--evidence must be a JSON object")
    shape = core.find_secret(json.dumps(evidence))
    if shape:
        raise core.EngineError(f"--evidence carries a credential shape ({shape}); nothing recorded")
    c = cd.add_candidate(repo, args.signal, host="cli", event="manual", session=args.session,
                         evidence=evidence)
    if args.format == "json":
        print(json.dumps(c, indent=2))
    else:
        print(f"CANDIDATE: {c['id']} recorded for {c['signal']} {c['name']} (shadow: not stored as a lesson).")
    return 0


def cmd_candidate_label(cfg, repo, args):
    from . import candidates as cd
    rec = cd.label(repo, args.id, args.verdict, args.note)
    if args.format == "json":
        print(json.dumps(rec, indent=2))
    else:
        print(f"LABELLED: {rec['id']} as {rec['verdict']}.")
    return 0


def cmd_candidate_stats(cfg, repo, args):
    from . import candidates as cd
    s = cd.stats(repo, args.days, current=args.current)
    if args.format == "json":
        print(json.dumps(s, indent=2))
        return 0
    window = f"last {s['days']} day(s)" if s["days"] else "all time"
    print(f"CANDIDATE STATS ({window}): {s['total']} candidate(s) across {len(s['signals'])} signal(s)")
    if s["signals"]:
        print(f"  {'signal':<26} {'count':>5} {'lesson':>6} {'noise':>5} {'unlabelled':>10} {'precision':>9}")
    for r in s["signals"]:
        prec = "-" if r["precision"] is None else f"{r['precision']:.2f}"
        print(f"  {(r['signal'] + ' ' + r['name']):<26} {r['count']:>5} {r['lesson']:>6} {r['noise']:>5} "
              f"{r['unlabelled']:>10} {prec:>9}")
    return 0


def cmd_candidate_triage(cfg, repo, args):
    from . import candidates as cd
    project, branch = args.project, args.branch
    if project is None:
        ctx = cd.project_context(Path.cwd())
        project = ctx.get("repo")
        if branch is None:
            branch = ctx.get("branch")
    from . import standards
    mem_cfg = cd.project_memory_config(Path.cwd())
    plan = cd.triage(repo, mem_cfg, project=project, branch=branch,
                     tiers=standards.offer_tiers(cfg, mem_cfg))
    if args.format == "json":
        print(json.dumps(plan, indent=2))
        return 0
    if args.numbered:
        text = cd.render_questions(plan)
        print(text if text else "TRIAGE: no questions to ask.")
        return 0
    where = (project or "(all projects)") + (f"@{branch}" if branch else "")
    print(f"TRIAGE: {plan['untriaged']} untriaged candidate(s) in {where} — {plan['auto']} auto, "
          f"{plan['ask']} ask (auto signals: {', '.join(plan['auto_signals']) or 'none'}; "
          f"per-session budget {plan['budget']}).")
    for it in plan["items"]:
        ev = it.get("evidence") or {}
        detail = ", ".join(f"{k}={v}" for k, v in ev.items())
        print(f"  {it['id']}  {it['signal']} {it['name']} [{it['kind']}]  -> {it['outcome'].upper()}"
              f"  ({it['reason']})")
        if detail:
            print(f"      {detail}")
    if plan["auto"]:
        print("  AUTO: write the distilled one-line lesson yourself (never paste tool/ADR text), then "
              "`mnemosyne capture --category <cat> --captured-by hook:<signal> --candidate <id> "
              "--title ... --lesson ...` (the engine refuses security / supersede / shared / secret).")
    if plan["ask"]:
        print("  ASK: put every question in one batched set (`--numbered` prints one). On save add "
              "--candidate <id>; on skip run `mnemosyne candidate resolve <id> skipped`; on \"never ask "
              "about this kind\" run `mnemosyne candidate resolve <id> never`. An S7 question is answered "
              "with `mnemosyne standard promote <lesson> --to <tier> --candidate <id>` (a review PR; "
              "nothing is promoted without a yes).")
    if plan.get("suppressed"):
        print("  left out: " + ", ".join(f"{n} {why}" for why, n in sorted(plan["suppressed"].items()))
              + "  (shadow = a signal that hasn't earned a question yet; see `mnemosyne doctor`)")
    return 0


def cmd_candidate_resolve(cfg, repo, args):
    from . import candidates as cd
    rec = cd.resolve(repo, args.id, args.outcome, lesson=args.lesson, note=args.note)
    if args.format == "json":
        print(json.dumps(rec, indent=2))
        return 0
    extra = f" (lesson {rec['lesson']})" if rec.get("lesson") else ""
    print(f"RESOLVED: {rec['id']} as {rec['as']}{extra}.")
    return 0


def cmd_standard_list(cfg, repo, args):
    from . import candidates as cd
    from . import standards
    mem_cfg = cd.project_memory_config(Path.cwd())
    st = standards.settings(cfg, mem_cfg)
    rows = standards.report(cfg, repo, mem_cfg)
    if args.format == "json":
        print(json.dumps({"rule": st, "mode": cd.capture_mode(mem_cfg), "lessons": rows}, indent=2))
        return 0
    print(f"STANDARDS: rule = {st['minOccurrences']} occurrences across {st['minContexts']}+ contexts within "
          f"{st['windowDays']} days; fingerprints are recorded only in active capture mode "
          f"(now: {cd.capture_mode(mem_cfg)}).")
    if not rows:
        print("  no lesson carries a context fingerprint yet.")
    for r in rows:
        flag = "standard" if r["standard"] else ("QUALIFIES" if r["qualifies"] else "below the rule")
        asked = f", asked: {r['asked']}" if r["asked"] else ""
        cfgk = f", config {r['config']}" if r["config"] else ""
        print(f"  {r['id']}  {r['occurrences']} occurrence(s) / {r['contexts']} context(s)  [{flag}{asked}{cfgk}]  {r['title']}")
    return 0


def cmd_standard_scan(cfg, repo, args):
    from . import candidates as cd
    from . import standards
    mem_cfg = cd.project_memory_config(Path.cwd())
    raised = standards.scan(cfg, repo, mem_cfg, cd.project_context(Path.cwd()))
    if args.format == "json":
        print(json.dumps(raised, indent=2))
        return 0
    if not raised:
        print("STANDARDS: no lesson newly qualifies.")
    for c in raised:
        ev = c["evidence"]
        print(f"STANDARD?: {ev['lesson']} ({ev['occurrences']} occurrences across {ev['contexts']} contexts) "
              f"raised as {c['id']}; the next triage asks whether to promote it.")
    return 0


def cmd_standard_promote(cfg, repo, args):
    from . import candidates as cd
    from . import standards
    res = standards.promote(cfg, repo, args.id, args.to, cd.project_memory_config(Path.cwd()),
                            push=args.push, force=args.force)
    if args.candidate:
        try:
            cd.resolve(repo, args.candidate, "stored", lesson=args.id)
        except core.EngineError as e:
            print(f"  note: candidate {args.candidate} not resolved: {e}", file=sys.stderr)
    if args.format == "json":
        print(json.dumps(res, indent=2))
        return 0
    if res.get("same_repo"):
        for r in res["results"]:
            _print_shared_promote(r, args.push)
    else:
        _print_export(res, args.push)
    n = res["standard"]
    print(f"STANDARD: {args.id} goes up as a procedural convention at high confidence, marked standard "
          f"({n['occurrences']} occurrences across {n['contexts']} contexts); its review PR decides it.")
    _print_config_proposal(res.get("config_proposal"))
    return 0


def _print_config_proposal(prop):
    if not prop:
        return
    print(f"  CONFIG DEFAULT (proposal, nothing was written): {prop['key']} = {json.dumps(prop['value'])}")
    print("    " + json.dumps(prop["snippet"]))
    print(f"    {prop['note']}")


def cmd_standard_config(cfg, repo, args):
    from . import standards
    lessons, _tier = core.load_all(repo)
    lesson = next((l for l in lessons if l.get("id") == args.id), None)
    if lesson is None:
        raise core.EngineError(f"{args.id} not found in the local or shared tier")
    prop = standards.config_proposal(lesson)
    if args.format == "json":
        print(json.dumps(prop, indent=2))
        return 0
    if not prop:
        print(f"{args.id} proposes no config default (it carries no config_default key).")
        return 0
    _print_config_proposal(prop)
    return 0


def cmd_retire(cfg, repo, args):
    res = core.retire(cfg, repo, args.id, args.reason)
    if args.format == "json":
        print(json.dumps(res, indent=2))
        return 0
    print(f"RETIRED: {res['id']} [{res['tier']}] — \"{res['title']}\" ({res['reason']}).")
    print("  the record is KEPT for audit (status=retired), never deleted.")
    if res["shared_touched"]:
        print("  note: a shared lesson changed — commit memory/lessons.jsonl (a reviewed change).")
    print(f"  Announce: reflexion retired a lesson ({res['id']}).")
    return 0


def cmd_doctor(cfg, repo, args):
    from . import candidates as cd
    d = cd.doctor(repo, args.last, cd.project_memory_config(Path.cwd()))
    if args.format == "json":
        print(json.dumps(d, indent=2))
        return 0
    if not d["exists"]:
        print(f"DOCTOR: no capture activity recorded in {d['dir']}. If the hooks are installed, check that "
              f"MNEMOSYNE_REPO points at this memory repo and MNEMOSYNE_CAPTURE isn't off.")
        return 0
    print(f"DOCTOR: capture spool at {d['dir']} (self-ignored: {'yes' if d['self_ignored'] else 'NO'}) "
          f"— nothing is stored or asked here; the hooks only record.")
    print(f"  candidates: {d['candidates']} ({d['pending']} unlabelled, {d.get('untriaged', d['pending'])} "
          f"would be triaged, {d.get('unresolved', 0)} unresolved)   decisions logged: {d['decisions']}")
    if d.get("signals"):
        print("  signals: " + ", ".join(f"{k} {v['status']}" for k, v in sorted(d["signals"].items())))
    if d["by_decision"]:
        print("  by decision: " + ", ".join(f"{k}={v}" for k, v in sorted(d["by_decision"].items())))
    if d["last_by_mode"]:
        print("  last run per mode: " + ", ".join(f"{k} {v}" for k, v in sorted(d["last_by_mode"].items())))
    if d["slowest"]:
        print(f"  slowest hook body: {d['slowest']['ms']} ms ({d['slowest']['mode']}, {d['slowest']['ts']})")
    if d["contended"]:
        print(f"  contention: {d['contended']} line(s) written past a busy lock; they may have raced")
    if d["recent"]:
        print(f"  last {len(d['recent'])} decision(s):")
    for r in d["recent"]:
        sig = (" " + ",".join(r["signals"])) if r.get("signals") else ""
        extra = f" — {r['detail']}" if r.get("detail") else ""
        print(f"    {r.get('ts', '')} {r.get('host', ''):<12} {r.get('mode', ''):<13} "
              f"{r.get('decision', '')}{sig}{extra} ({r.get('ms', '?')} ms)")
    if not d["self_ignored"]:
        print(f"  WARNING: {d['dir']}/.gitignore is missing or doesn't ignore '*'; the spool could be committed.")
    return 0


def cmd_init(cfg, repo_arg, args):
    # init doesn't require an existing memory/, so resolve loosely
    repo = Path(repo_arg or os.environ.get("MNEMOSYNE_REPO") or os.getcwd()).expanduser().resolve()
    res = core.init_repo(repo, args.example)
    print(f"INIT: memory repo ready at {res['repo']}"
          + (f" (wrote mnemosyne.config.json from '{args.example}')" if res["wrote_config"] else ""))
    print("  next: capture a lesson, then `mnemosyne recall`. `git init` to enable shared promotion.")
    return 0


def cmd_config(cfg, repo, args):
    print(json.dumps({"source": cfg.source, **cfg.as_dict()}, indent=2))
    return 0


def cmd_wizard(cfg, repo_arg, args):
    from . import wizard as wz
    from .color import palette
    from .config import ConfigError

    c = palette()
    if args.output:
        out = Path(args.output).expanduser()
    else:
        base = Path(repo_arg or os.environ.get("MNEMOSYNE_REPO") or os.getcwd()).expanduser()
        out = base / "mnemosyne.config.json"

    if not sys.stdin.isatty():
        print(c.warn("error: the wizard needs an interactive terminal.") + " In a non-interactive "
              "shell, seed a config from a bundled example instead:\n  mnemosyne init --example software-eng",
              file=sys.stderr)
        return 2

    try:
        doc = wz.run_wizard()
    except (KeyboardInterrupt, EOFError):
        print("\n" + c.dim("wizard cancelled — nothing written."))
        return 1
    except ConfigError as e:
        print(c.warn(f"error: could not build a valid config: {e}"), file=sys.stderr)
        return 2

    if out.exists() and not args.force:
        ans = input(f"\n{c.value(str(out))} already exists — overwrite it? [y/N]: ").strip().lower()
        if ans not in ("y", "yes"):
            print("Not written. Re-run with --output <path> to write elsewhere, or --force to overwrite.")
            return 1

    wz.write_config(doc, out)
    print("\n" + c.ok(f"WROTE: {out}"))
    print(c.dim("  It carries an `_about` block documenting every field (the engine ignores it)."))
    print(c.dim("  Next: `mnemosyne validate` to check it, then capture a lesson and `mnemosyne recall`."))
    return 0


# ----------------------------------------------------------------------------- selftest


def cmd_selftest(cfg, repo, args):
    return run_selftest()


def run_selftest() -> int:
    import tempfile
    import shutil
    from .config import Config, load_named_example

    cfg = load_named_example("software-eng")
    fails = []

    def check(name, cond):
        print(f"  [{'PASS' if cond else 'FAIL'}] {name}")
        if not cond:
            fails.append(name)

    tmp = Path(tempfile.mkdtemp(prefix="mnemosyne-selftest-"))
    tmp2 = Path(tempfile.mkdtemp(prefix="mnemosyne-selftest-store-"))
    try:
        (tmp / "memory").mkdir()
        seed = {"id": "L-0001", "title": "Pin idempotency for new POST", "category": "mistake",
                "memory_type": "episodic", "lesson": "Decide the idempotency contract for new POSTs.",
                "trigger": {"work_types": ["migration"], "endpoint_patterns": ["POST *"],
                            "tags": ["idempotency", "transaction"]},
                "confidence": "high", "status": "active", "review": {"state": "approved"},
                "created": core.today(), "uses": 0}
        core.write_jsonl(core.shared_path(tmp), [seed])

        ranked, _ = core.recall(cfg, tmp, core.build_recall_context(cfg, axes={"work_types": "migration", "tags": "idempotency"}))
        check("recall finds the seeded lesson by tag", [l["id"] for l, _, _ in ranked] == ["L-0001"])
        check("recall reports a source banner", "reflexion memory" in core.banner(tmp))

        res = core.capture(cfg, tmp, {"title": "Always confirm soft-delete semantics",
                                      "lesson": "deleteX usually UPDATEs STATUS; confirm before specifying.",
                                      "category": "convention", "confidence": "medium", "rationale": "names lie",
                                      "trigger": {"tags": "soft-delete"}, "spec": "TCK-9001"})
        check("capture assigns L-0002 to the local tier", res["action"] == "saved" and res["id"] == "L-0002" and res["tier"] == "local")
        local = core.read_jsonl(core.local_path(tmp))
        check("local tier now has 1 lesson", len(local) == 1 and local[0]["review"]["state"] == "local")

        v = core.validate(cfg, tmp)
        check("validate passes (no problems, not stale)", v["ok"])
        check("validate counts 1 shared + 1 local", v["counts"]["shared"] == 1 and v["counts"]["local"] == 1)

        md = (tmp / "memory" / "LESSONS.md")
        check("LESSONS.md generated", md.exists() and "L-0002" in md.read_text(encoding="utf-8"))

        core.promote(cfg, tmp, "L-0002")
        shared = core.read_jsonl(core.shared_path(tmp))
        local = core.read_jsonl(core.local_path(tmp))
        promoted = [l for l in shared if l["id"] == "L-0002"]
        check("promote moves the lesson to shared as proposed", len(promoted) == 1 and promoted[0]["review"]["state"] == "proposed")
        check("promote empties the local tier", len(local) == 0)

        d = core.capture(cfg, tmp, {"title": "Idempotency must be pinned on POST",
                                    "lesson": "Pin idempotency contract.", "category": "mistake",
                                    "confidence": "high", "trigger": {"tags": "idempotency,transaction"}})
        check("near-duplicate reinforces L-0001 instead of adding", d["action"] == "reinforced" and d["dup_id"] == "L-0001")
        allids = [l["id"] for l in core.read_jsonl(core.shared_path(tmp)) + core.read_jsonl(core.local_path(tmp))]
        check("no duplicate record (L-0003) created by the near-dupe", "L-0003" not in allids)
        check("the reinforced lesson's count incremented",
              [l for l in core.read_jsonl(core.shared_path(tmp)) if l["id"] == "L-0001"][0].get("reinforced", 0) >= 1)

        ranked2, _ = core.recall(cfg, tmp, core.build_recall_context(cfg, axes={"components": "NONEXISTENT", "tags": "zzz-nope"}), min_score=0.1)
        check("recall reports no match cleanly", len(ranked2) == 0)

        core.capture(cfg, tmp, {"title": "Sequence cross-service dependencies last",
                                "lesson": "Order phases so cross-service deps land in the final phase.",
                                "category": "process", "confidence": "high",
                                "trigger": {"tags": "sequencing,cross-service"}, "spec": "TCK-9100", "stage": "plan"})
        plan_lesson = [l for l in core.read_jsonl(core.local_path(tmp)) if l["title"].startswith("Sequence cross-service")][0]
        check("capture --stage plan records provenance + applicability",
              plan_lesson["source"]["stage"] == "plan" and "plan" in plan_lesson["trigger"]["stages"])
        rankedp, _ = core.recall(cfg, tmp, core.build_recall_context(cfg, axes={"tags": "sequencing"}, stage="plan"))
        check("recall --stage plan surfaces the planning lesson", plan_lesson["id"] in [l["id"] for l, _, _ in rankedp])
        check("planning lesson's matched reasons include the stage",
              any("stage:plan" in " ".join(why) for l, _, why in rankedp if l["id"] == plan_lesson["id"]))

        gfields = {"title": "Build produced no artifact",
                   "lesson": "The build stage left no build output behind.", "confidence": "medium",
                   "trigger": {"tags": "build"},
                   "reflection_of": "the build artifact was never created by the build stage"}
        guarded = False
        try:
            core.reflect(cfg, tmp, gfields)
        except core.LowValueError:
            guarded = True
        check("reflect refuses a missing-deliverable failure (LowValueError)", guarded)
        rf = core.reflect(cfg, tmp, gfields, force=True)
        check("reflect force overrides the failure guard", rf["action"] == "saved")
        bad, _m = core.is_low_value_failure("the AUDIT row was lost because the AFTER INSERT trigger did not fire")
        check("guard keeps a durable domain failure", not bad)

        core.recall(cfg, tmp, core.build_recall_context(cfg, axes={"tags": "idempotency"}))
        usage = core.read_usage(tmp)
        check("recall records usage in the sidecar", usage.get("L-0001", {}).get("uses", 0) >= 1)
        check("usage lives in a separate sidecar file", (tmp / "memory" / core.USAGE_SIDECAR).exists())

        old_iso = (_dt.date.today() - _dt.timedelta(days=400)).isoformat()
        aged = {"id": "L-0090", "title": "Old noisy lesson nobody recalls", "category": "process",
                "memory_type": "semantic", "lesson": "This one never gets recalled and should age out.",
                "trigger": {"tags": ["obscure-unused-xyz"]}, "confidence": "low", "status": "active",
                "review": {"state": "approved"}, "created": old_iso, "uses": 0, "reinforced": 0}
        sh = core.read_jsonl(core.shared_path(tmp))
        sh.append(aged)
        core.write_jsonl(core.shared_path(tmp), sh)
        dry = core.prune(cfg, tmp, apply=False, cap=999, max_age_days=180)
        check("prune dry-run flags the aged lesson", "L-0090" in dry["candidates"] and not dry["applied"])
        check("prune dry-run does not change status",
              [l for l in core.read_jsonl(core.shared_path(tmp)) if l["id"] == "L-0090"][0]["status"] == "active")
        core.prune(cfg, tmp, apply=True, cap=999, max_age_days=180)
        retired = [l for l in core.read_jsonl(core.shared_path(tmp)) if l["id"] == "L-0090"][0]
        check("prune --apply retires (status=retired, record kept with reason)",
              retired["status"] == "retired" and "retired_reason" in retired)

        capc = core.prune_candidates(core.read_jsonl(core.shared_path(tmp)), core.read_usage(tmp),
                                     cap=1, max_age_days=99999, today_d=_dt.date.today())
        check("cap sweep protects the high-confidence seed L-0001", "L-0001" not in capc)

        h = core.hygiene(cfg, tmp, cap=200, max_age_days=180)
        check("hygiene report returns a summary", "active" in h and h["active"] >= 1)

        # --- federation: additional git repos as broader shared tiers (hermetic, path-based) ---
        (tmp2 / "memory").mkdir(parents=True)
        team_seed = {"id": "T-0001", "title": "Enterprise structured logging standard",
                     "category": "convention", "memory_type": "semantic",
                     "lesson": "All services emit structured JSON logs.",
                     "trigger": {"tags": ["logging", "observability"]}, "confidence": "high",
                     "status": "active", "review": {"state": "approved"}, "created": core.today(), "uses": 0}
        core.write_jsonl(core.shared_path(tmp2), [team_seed])
        cfgf = Config({**cfg.as_dict(), "stores": [{"tier": "team", "prefix": "T", "path": str(tmp2)}]})

        rankedf, tierf = core.recall(cfgf, tmp, core.build_recall_context(cfgf, axes={"tags": "logging"}))
        check("recall federates a team-store lesson with tier=team",
              any(l["id"] == "T-0001" and tierf.get("T-0001") == "team" for l, _, _ in rankedf))

        capf = core.capture(cfgf, tmp, {"title": "Prefer composed helpers over deep class trees",
                                        "lesson": "Compose small helpers instead of deep inheritance.",
                                        "category": "decision", "confidence": "medium",
                                        "trigger": {"tags": "composition,design"}})
        local_id = capf["id"]
        check("capture into a federated repo still lands local", capf["tier"] == "local")

        dupf = core.capture(cfgf, tmp, {"title": "Enterprise structured logging standard",
                                        "lesson": "All services emit structured JSON logs.",
                                        "category": "convention", "confidence": "medium",
                                        "trigger": {"tags": "logging,observability"}})
        check("cross-store dedup warns instead of banking a team-store near-dup",
              dupf["action"] == "cross_store_duplicate" and dupf["dup_id"] == "T-0001" and dupf["tier"] == "team")

        exp = core.export(cfgf, tmp, [local_id], "team")
        remote_id = exp["exported"][0]["remote_id"]
        team_by_id = {l["id"]: l for l in core.read_jsonl(core.shared_path(tmp2))}
        check("export re-ids under the store prefix + marks proposed + back-refs the origin",
              remote_id.startswith("T-") and remote_id != "T-0001"
              and team_by_id[remote_id]["review"]["state"] == "proposed"
              and team_by_id[remote_id]["source"]["exported_from"] == local_id)
        orig = {l["id"]: l for l in core.read_jsonl(core.local_path(tmp))}[local_id]
        check("export keeps the local original + records exported_to",
              orig["review"]["state"] == "proposed"
              and orig["source"]["exported_to"] == {"tier": "team", "remote_id": remote_id})

        rankedc, _tc = core.recall(cfgf, tmp, core.build_recall_context(cfgf, axes={"tags": "composition"}))
        shownc = [l["id"] for l, _, _ in rankedc]
        check("recall collapses the exported original against its upstream twin",
              not (local_id in shownc and remote_id in shownc))

        # tmp2 is a plain directory, not a git repo, so there is no review PR whose merge approves
        # the export; stand in for the reviewer here. Git stores need no such step.
        team_by_id[remote_id]["review"]["state"] = "approved"
        core.write_jsonl(core.shared_path(tmp2), list(team_by_id.values()))
        syncres = core.sync(cfgf, tmp)
        check("sync retires the local original once its export is approved upstream",
              local_id in syncres.get("retired", []))
        retired = {l["id"]: l for l in core.read_jsonl(core.local_path(tmp))}[local_id]
        check("retired original is superseded_by the remote id (kept for audit)",
              retired["status"] == "retired" and retired["superseded_by"] == remote_id)

        vf = core.validate(cfgf, tmp)
        check("validate accepts cross-prefix ids + refs across stores", vf["ok"])

        notes = []
        cfgm = Config({**cfg.as_dict(), "stores": [{"tier": "team", "prefix": "T", "path": str(tmp / "no-such-store")}]})
        rankedm, _tm = core.recall(cfgm, tmp, core.build_recall_context(cfgm, axes={"tags": "idempotency"}), notes=notes)
        check("an unreachable store never fails recall — it is skipped with a note",
              len(notes) >= 1 and any(l["id"] == "L-0001" for l, _, _ in rankedm))

        # --- configuration wizard (hermetic: scripted input, no TTY, no file I/O) ---
        from . import wizard as _wz
        _answers = {"preset": "minimal", "config name": "wizard-selftest", "lesson id prefix": "WIZ"}

        def _respond(prompt):
            low = prompt.lower()
            for k, v in _answers.items():
                if k in low:
                    return v
            return ""  # accept every other default; decline all add-loops

        wdoc = _wz.run_wizard(input_fn=_respond, output_fn=lambda *a, **k: None)
        wiz_ok = True
        try:
            Config(wdoc)
        except Exception:
            wiz_ok = False
        check("wizard builds a valid config with overrides applied",
              wiz_ok and wdoc["id_prefix"] == "WIZ" and wdoc["name"] == "wizard-selftest")
        documented = _wz.documented_doc(wdoc)
        check("wizard output is self-documenting (an _about block per field)",
              "_about" in documented and "axes" in documented["_about"] and "id_prefix" in documented["_about"])
        check("the engine ignores the _about block (documented config still loads)",
              Config(documented).id_prefix == "WIZ")
        wpath = _wz.write_config(wdoc, tmp / "wizard.config.json")
        check("wizard writes a loadable config file", (tmp / "wizard.config.json").exists()
              and load_config(str(wpath)).id_prefix == "WIZ")

    finally:
        shutil.rmtree(tmp, ignore_errors=True)
        shutil.rmtree(tmp2, ignore_errors=True)

    print(f"\nSELFTEST: {'ALL PASS' if not fails else str(len(fails)) + ' FAILURE(S): ' + ', '.join(fails)}")
    return 1 if fails else 0


# ----------------------------------------------------------------------------- entrypoint


NO_REPO_CMDS = {"init", "config", "selftest", "stores", "wizard"}


def main(argv=None):
    argv = list(sys.argv[1:] if argv is None else argv)
    pre = argparse.ArgumentParser(add_help=False)
    pre.add_argument("--repo")
    pre.add_argument("--config")
    known, _ = pre.parse_known_args(argv)
    repo_hint = known.repo or os.environ.get("MNEMOSYNE_REPO") or os.getcwd()

    try:
        cfg = load_config(known.config, Path(repo_hint))
    except ConfigError as e:
        print(f"error: {e}", file=sys.stderr)
        return 2

    parser = build_parser(cfg)
    args = parser.parse_args(argv)

    try:
        if args.cmd in NO_REPO_CMDS:
            return args.func(cfg, known.repo, args)
        repo = core.resolve_repo(known.repo)
        return args.func(cfg, repo, args)
    except core.EngineError as e:
        print(f"error: {e}", file=sys.stderr)
        return getattr(e, "code", 2)
    except BrokenPipeError:
        return 0
    except FileNotFoundError as e:
        print(f"error: {e}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
