#!/usr/bin/env python3
"""Cross-document consistency checker for the JARVIS docs. Usage: check_docs.py <docs_root>"""
import re
import sys
from pathlib import Path

root = Path(sys.argv[1])
docs = root / "docs"
T = {p.stem: p.read_text(encoding="utf-8") for p in docs.glob("*.md")}
T["README"] = (root / "README.md").read_text(encoding="utf-8")
fails = []


def fail(msg):
    fails.append(msg)


def ticks(text):
    return re.findall(r"`([^`\n]+)`", text)


# 1. Tool registry vs agent allowlists
reg = {}
for line in T["TOOL_REGISTRY"].splitlines():
    m = re.match(r"\|\s*`([a-z_]+\.[a-z_]+)`\s*\|.*\|\s*(Cloud|Desktop)\s*\|\s*(L[0-3])\s*\|\s*(yes|no)\s*\|", line)
    if m:
        reg[m.group(1)] = (m.group(2), m.group(3), m.group(4))
if len(reg) < 30:
    fail(f"registry parse found only {len(reg)} tools")
agent_tools = {}
for line in T["AGENT_DESIGN"].splitlines():
    m = re.match(r"\|\s*(personal|research|coding|browser|desktop|memory|productivity|communication|vision|system)\s*\|(.+?)\|\s*\d+\s*\|\s*\d+\s*\|", line)
    if m:
        agent_tools[m.group(1)] = re.findall(r"`([a-z_]+\.[a-z_]+)`", m.group(2))
if len(agent_tools) != 10:
    fail(f"expected 10 agents in allowlist table, found {len(agent_tools)}")
for a, ts in agent_tools.items():
    for t in ts:
        if t not in reg:
            fail(f"agent {a} allows unknown tool {t}")
used = {t for ts in agent_tools.values() for t in ts}
for t in reg:
    if t not in used:
        fail(f"registry tool {t} is not on any agent allowlist")
# every tool-id-looking token in any doc must be in the registry (except known non-tools)
non_tools = {"file.txt", "app.user_id", "tool.dispatch", "tool.result", "approval.decided", "policy.denied",
             "device.paired", "emergency_stop.set", "message.create", "task.cancel", "voice.activity", "session.ping",
             "message.delta", "task.updated", "approval.required", "tool.progress", "voice.transcript",
             "device.status.", "emergency_stop.changed", "memory.proposal", "bridge.estop", "approval.decided",
             "schemas/research.request.json", "app.launch."}
event_names = {"device.status"}  # both a tool and a WS event; fine
for name, text in T.items():
    for tok in ticks(text):
        if re.fullmatch(r"[a-z_]+\.[a-z_]+", tok) and tok not in reg and tok not in non_tools and tok not in event_names:
            if tok.split(".")[0] in {"app", "file", "browser", "terminal", "repo", "git", "screen", "system", "calendar",
                                      "email", "reminder", "device", "memory", "knowledge", "document", "vision"}:
                fail(f"{name}: unknown tool-like token `{tok}`")
# risk constraints
for t, (loc, risk, egress) in reg.items():
    if t == "file.delete" and risk != "L3":
        fail("file.delete must be L3")
    if egress == "yes" and risk == "L0":
        fail(f"egress tool {t} cannot be L0")

# 2. Error codes: API/other docs only use codes defined in LLD
lld_codes = set(re.findall(r"\|\s*`([A-Z][A-Z_]+)`\s*\|\s*\d{3}\s*\|", T["LLD"]))
if len(lld_codes) < 20:
    fail(f"LLD error table parse found {len(lld_codes)} codes")
status_tokens = set()
for line in T["LLD"].splitlines():
    if "Terminal states" in line or line.startswith("`PENDING`") or "Step states" in line:
        status_tokens |= set(re.findall(r"`([A-Z_]+)`", line))
task_states = {"CREATED", "PLANNING", "CLARIFICATION_NEEDED", "POLICY_CHECK", "WAITING_APPROVAL", "QUEUED", "RUNNING",
               "SUCCEEDED", "FAILED", "CANCELLED", "TIMED_OUT", "REJECTED", "EXPIRED", "DENIED"}
approval_states = {"PENDING", "APPROVED", "REJECTED", "EXPIRED", "INVALIDATED", "CONSUMED"}
step_states = {"PENDING", "WAITING_APPROVAL", "QUEUED", "RUNNING", "SUCCEEDED", "FAILED", "SKIPPED", "CANCELLED", "TIMED_OUT"}
perm_levels = {"DISABLED", "AUTO", "PRE_APPROVED", "ASK_EACH_TIME"}
known = (lld_codes | task_states | approval_states | step_states | perm_levels |
         {"STARTED", "READY", "PROCESSING", "QUARANTINED", "ACTIVE", "NEEDS_REAUTH", "REVOKED", "SCHEDULED", "FIRED", "MISSED",
          "CONNECTING", "LISTENING", "THINKING", "SPEAKING", "ENDED", "ERROR", "LOW", "NORMAL", "HIGH", "L1", "L2", "L3",
          "L0", "DENIED"})
for name, text in T.items():
    for tok in ticks(text):
        if re.fullmatch(r"[A-Z][A-Z_]{3,}", tok) and tok not in known:
            fail(f"{name}: unknown CAPS token `{tok}`")
for code in re.findall(r"`([A-Z][A-Z_]+)`", T["API_SPECIFICATION"]):
    if "_" in code and code not in known:
        fail(f"API uses undefined code {code}")

# 3. State sets consistent across LLD, DB, API
llD = T["LLD"]
for s in task_states:
    if f"`{s}`" not in T["DATABASE_DESIGN"]:
        fail(f"task status {s} missing from DATABASE_DESIGN")
    if s not in llD:
        fail(f"task status {s} missing from LLD")
for s in approval_states:
    if f"`{s}`" not in T["DATABASE_DESIGN"]:
        fail(f"approval status {s} missing from DATABASE_DESIGN")
for s in step_states:
    if f"`{s}`" not in T["DATABASE_DESIGN"]:
        fail(f"step status {s} missing from DATABASE_DESIGN")
m = re.search(r"Terminal states: (.+)\.", llD)
terminal = set(re.findall(r"`([A-Z_]+)`", m.group(1))) if m else set()
srs_term = re.search(r"exactly one terminal state: (.+?)\. `WAITING", T["SRS"])
srs_set = set(re.findall(r"`([A-Z_]+)`", srs_term.group(1))) if srs_term else set()
if terminal != srs_set or not terminal:
    fail(f"terminal states differ LLD={terminal} SRS={srs_set}")
for lvl in perm_levels:
    for doc in ("DATABASE_DESIGN", "TOOL_REGISTRY"):
        if lvl not in T[doc]:
            fail(f"permission level {lvl} missing from {doc}")

# 4. Memory categories consistent
for doc in ("DATABASE_DESIGN", "MEMORY_SYSTEM"):
    for c in ("episodic", "semantic", "project"):
        if c not in T[doc]:
            fail(f"memory category {c} missing in {doc}")
if "memory_type" in "".join(T.values()):
    fail("stale column name memory_type still present")

# 5. Traceability FR/NFR -> S, threats -> S
scen = set(re.findall(r"\|\s*(S-\d{2})\s*\|", T["TESTING_STRATEGY"]))
if len(scen) < 40:
    fail(f"only {len(scen)} scenarios parsed")
referenced = set()
for line in T["SRS"].splitlines():
    m = re.match(r"- ((?:FR|NFR)-\d{3})[: ]", line)
    if m:
        ss = re.findall(r"S-\d{2}", line)
        if not ss:
            fail(f"{m.group(1)} has no test scenario")
        referenced |= set(ss)
for line in T["SECURITY_DESIGN"].splitlines():
    m = re.match(r"\|\s*(T-\d{2})\s*\|", line)
    if m:
        ss = re.findall(r"S-\d{2}", line)
        if not ss:
            fail(f"{m.group(1)} has no test scenario")
        referenced |= set(ss)
for s in sorted(referenced - scen):
    fail(f"referenced scenario {s} not defined")
for s in sorted(scen - referenced):
    fail(f"scenario {s} is not referenced by any FR/NFR/threat")
fr_ids = re.findall(r"- (FR-\d{3}):", T["SRS"])
if fr_ids != sorted(fr_ids) or len(set(fr_ids)) != len(fr_ids):
    fail("FR ids not unique/sorted")
for tid in re.findall(r"\|\s*(T-\d{2})\s*\|", T["SECURITY_DESIGN"]):
    pass
# every SRS scenario cited in testing CI list exists
for s in re.findall(r"S-\d{2}", T["TESTING_STRATEGY"]):
    if s not in scen:
        fail(f"testing doc cites undefined {s}")
for s in re.findall(r"S-\d{2}", T["DEVELOPMENT_ROADMAP"]):
    if s not in scen:
        fail(f"roadmap cites undefined {s}")

# 6. README links and file coverage
links = re.findall(r"\]\((docs/[A-Z_]+\.md)\)", T["README"])
for l in links:
    if not (root / l).exists():
        fail(f"README link broken {l}")
if len(set(links)) != 15:
    fail(f"README lists {len(set(links))} docs, expected 15")
for p in docs.glob("*.md"):
    if f"docs/{p.name}" not in links:
        fail(f"{p.name} not in README")

# 7. Agents vs roadmap and PRD tiers
core = ["Personal", "Research", "Coding", "Browser", "Desktop"]
rm = T["DEVELOPMENT_ROADMAP"]
phase6 = rm.split("## Phase 6")[1].split("## Phase 7")[0]
phase7 = rm.split("## Phase 7")[1].split("## Phase 8")[0]
for a in core:
    if a not in phase6:
        fail(f"core agent {a} not in roadmap Phase 6")
for a in ("Productivity", "Communication", "Memory"):
    if a not in phase7:
        fail(f"agent {a} not in roadmap Phase 7")
ad = T["AGENT_DESIGN"]
if "Core (V1 must, Roadmap Phase 6)" not in ad or "Phase 7" not in ad:
    fail("agent tiers missing")
for a in ("Vision", "System"):
    if a not in ad.split("Post-V1")[1][:300]:
        fail(f"{a} should be post-V1 in Agent Design")
if "five core agents" not in T["PRD"]:
    fail("PRD missing five core agents")

# 8. Key design elements present
need = {
    "LLD": ["Emergency stop", "args_hash", "Ed25519", "RUNNING → POLICY_CHECK", "egress"],
    "SECURITY_DESIGN": ["Taint", "Emergency stop", "step-up", "Step-up"],
    "API_SPECIFICATION": ["/emergency-stop", "/approvals", "/settings", "/usage", "/activity", "Idempotency-Key", "/ws/v1/bridge"],
    "HLD": ["Session 0", "user session", "TB6", "TB7"],
    "DATABASE_DESIGN": ["user_settings", "sessions", "device_pairings", "user_budgets", "deletion_jobs", "hash"],
    "VOICE_SYSTEM": ["never approve"],
    "DEPLOYMENT": [".env.example", "/readyz", "RPO"],
}
for d, words in need.items():
    for w in words:
        if w not in T[d]:
            fail(f"{d} missing '{w}'")

# 9. API paths used by UI/other docs exist; endpoints for each FR area
api = T["API_SPECIFICATION"]
for p in ("/approvals", "/emergency-stop", "/tool-permissions", "/memory/export", "/account/export", "/voice/sessions"):
    if p not in api:
        fail(f"API missing {p}")

# 10. Contrast
def lum(h):
    h = h.lstrip("#")
    c = [int(h[i:i + 2], 16) / 255 for i in (0, 2, 4)]
    c = [x / 12.92 if x <= 0.03928 else ((x + 0.055) / 1.055) ** 2.4 for x in c]
    return 0.2126 * c[0] + 0.7152 * c[1] + 0.0722 * c[2]


def ratio(a, b):
    la, lb = lum(a), lum(b)
    hi, lo = max(la, lb), min(la, lb)
    return (hi + 0.05) / (lo + 0.05)


tok = dict((k.strip(), v) for k, v in re.findall(r"- ([A-Za-z ]+): (#[0-9A-Fa-f]{6})", T["UI_UX_DESIGN"]))
need_tokens = ["Background", "Surface", "Elevated surface", "Text primary", "Text secondary", "Text muted",
               "Primary accent", "Secondary accent", "Success", "Warning", "Danger", "Border"]
for k in need_tokens:
    if k not in tok:
        fail(f"UI token missing {k}")
if not [f for f in fails if f.startswith("UI token missing")]:
    surfaces = [tok["Background"], tok["Surface"], tok["Elevated surface"]]
    for k in ["Text primary", "Text secondary", "Text muted", "Primary accent", "Secondary accent", "Success",
              "Warning", "Danger"]:
        for s in surfaces:
            r = ratio(tok[k], s)
            if r < 4.5:
                fail(f"contrast {k} on {s} = {r:.2f} < 4.5")
    for s in surfaces:
        if ratio(tok["Border"], s) < 1.3:
            fail("border nearly invisible")
    if ratio(tok["Primary accent"], tok["Background"]) < 3:
        fail("focus ring contrast too low")

# 11. Hygiene
for name, text in T.items():
    if text.count("```") % 2:
        fail(f"{name}: unbalanced code fences")
    for bad in ("TODO", "TBD", "FIXME", "lorem"):
        if bad in text:
            fail(f"{name}: contains {bad}")
    if text.rstrip() != text.rstrip("\n") + "" and False:
        pass

print(f"checked {len(T)} documents, {len(reg)} tools, {len(scen)} scenarios, {len(lld_codes)} error codes")
if fails:
    print(f"FAILED ({len(fails)}):")
    for f in fails:
        print(" -", f)
    sys.exit(1)
print("ALL CHECKS PASSED")
