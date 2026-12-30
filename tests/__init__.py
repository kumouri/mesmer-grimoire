"""The test package. Importing it points every Zethus run log at one throwaway folder.

The suite runs Zethus scripts and hooks, in-process and as subprocesses, and each of them appends to
a run log under ``~/.copilot/zethus/logs/`` by default. Left alone, one suite run wrote 81 ``new-adr``
runs into the real ``identity.log`` (``zethus/docs/check-cost.md``, F12 and F13), which is the very
log a cost measurement reads. So before any test module loads, each ``ZETHUS_*_LOG`` variable below
names a file in a temporary folder; subprocesses inherit it. A test that reads a log still sets its
own path, as it always did. ``LOG_VARS`` must name every such variable in the kit:
``tests/test_zethus_check_cost.py`` checks it against the source.
"""
import atexit
import os
import shutil
import tempfile

LOG_VARS = {
    "ZETHUS_APPROVAL_GUARD_LOG": "approval-guard.log",
    "ZETHUS_BASELINE_LOG": "baseline-gates.log",
    "ZETHUS_BASE_LOG": "base-freshness.log",
    "ZETHUS_CHECK_COST_LOG": "check-cost.log",
    "ZETHUS_DOCS_LOCATION_LOG": "docs-location.log",
    "ZETHUS_DOCS_POINTER_LOG": "docs-pointer-check.log",
    "ZETHUS_GATE_REMEDIATION_LOG": "gate-remediation-check.log",
    "ZETHUS_IDENTITY_LOG": "identity.log",
    "ZETHUS_NEW_ADR_LOG": "new-adr.log",
    "ZETHUS_NEW_SPEC_LOG": "new-spec.log",
    "ZETHUS_OVERSEER_LOG": "overseer-gate.log",
    "ZETHUS_RUN_LOCAL_GATES_LOG": "run-local-gates.log",
    "ZETHUS_SESSION_REVIEW_LOG": "session-review.log",
    "ZETHUS_SET_BRANCH_BASE_LOG": "set-branch-base.log",
    "ZETHUS_STOP_GUARD_LOG": "stop-guard.log",
}

LOG_DIR = tempfile.mkdtemp(prefix="zethus-test-logs-")
atexit.register(shutil.rmtree, LOG_DIR, True)
for _var, _name in LOG_VARS.items():
    os.environ[_var] = os.path.join(LOG_DIR, _name)
