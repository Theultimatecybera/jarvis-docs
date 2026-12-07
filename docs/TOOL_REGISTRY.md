# Tool Registry and Permission Catalogue

## 1. Registry contract
Each tool must declare:
- Stable tool ID and version.
- Description and JSON input/output schema.
- Execution location: cloud or desktop (exactly one per tool ID).
- Risk level: L0–L3.
- Required permission scopes.
- Allowed resource constraints.
- Timeout and rate limit.
- Idempotency and retry characteristics.
- Egress flag: yes if data can leave the user's control (email, form submit, push, URL with parameters).
- Default permission: AUTO (L0 only), PRE_APPROVED-capable (L1), or ASK_EACH_TIME.
- Audit event requirements.

The registry is defined in code and snapshotted to `tool_definitions`. Agents may only use tools on their allowlist (Agent Design), and every allowlist must be a subset of this table.

## 2. Risk levels
- L0 Read-only: normally automatic within granted scopes.
- L1 Reversible: automatic only if user has explicitly pre-approved the narrow operation (and the task is not tainted); otherwise approval is required.
- L2 External side effect: approval required per action or bounded batch.
- L3 Destructive/high impact: explicit confirmation each time with step-up; disabled by default in V1.

Permission levels (stored in `tool_permissions`): `DISABLED`, `AUTO`, `PRE_APPROVED`, `ASK_EACH_TIME`. `AUTO` is only valid for L0, `PRE_APPROVED` only for L1, and users can only make a tool stricter than its risk floor.

## 3. Tools
| Tool ID | Function | Location | Default risk | Egress |
|---|---|---|---|---|
| `app.launch` | Launch allowlisted app | Desktop | L1 | no |
| `app.list` | List installed/allowed apps | Desktop | L0 | no |
| `file.list` | List permitted folder | Desktop | L0 | no |
| `file.search` | Search names within permitted folders | Desktop | L0 | no |
| `file.read` | Read permitted file | Desktop | L0 | no |
| `file.create` | Create a new file (fails if it exists; no overwrite in V1) | Desktop | L1 | no |
| `file.move` | Move files in allowlisted paths (undo journal) | Desktop | L1 | no |
| `file.copy` | Copy files in allowlisted paths (undo journal) | Desktop | L1 | no |
| `file.delete` | Move file to Recycle Bin (no permanent delete in V1) | Desktop | L3 | no |
| `browser.search` | Search web | Cloud | L0 | no |
| `browser.fetch` | Fetch and extract an allowlisted page (SSRF-protected) | Cloud | L0 | no |
| `browser.navigate` | Navigate allowlisted site in isolated cloud profile (read-only interaction) | Cloud | L0 | no |
| `browser.fill_form` | Fill a form in the dedicated automation profile without submitting; returns preview | Desktop | L1 | no |
| `browser.submit` | Submit external form | Desktop | L2 | yes |
| `terminal.run_profile` | Run predefined command profile | Desktop | L2 | no |
| `repo.status` | Git status of an isolated worktree | Desktop | L0 | no |
| `repo.diff` | Show diff of an isolated worktree | Desktop | L0 | no |
| `repo.apply_patch` | Apply a unified diff to an isolated worktree | Desktop | L1 | no |
| `git.commit` | Commit in the worktree | Desktop | L2 | no |
| `git.push` | Push a non-protected branch | Desktop | L2 | yes |
| `screen.capture` | Capture a screenshot (default ASK_EACH_TIME) | Desktop | L1 | no |
| `system.lock_screen` | Lock the workstation | Desktop | L1 | no |
| `system.set_volume` | Set system volume | Desktop | L1 | no |
| `calendar.read` | Read calendar | Cloud | L0 | no |
| `calendar.create` | Create event | Cloud | L2 | yes |
| `calendar.update` | Update event | Cloud | L2 | yes |
| `email.read` | Read authorized mail | Cloud | L0 | no |
| `email.search` | Search authorized mail | Cloud | L0 | no |
| `email.draft` | Create draft | Cloud | L1 | no |
| `email.send` | Send email | Cloud | L2 | yes |
| `reminder.create` | Create reminder | Cloud | L1 | no |
| `reminder.list` | List reminders | Cloud | L0 | no |
| `reminder.cancel` | Cancel reminder | Cloud | L1 | no |
| `device.status` | Read paired device status | Cloud | L0 | no |
| `memory.search` | Retrieve memories | Cloud | L0 | no |
| `memory.propose` | Create a pending memory proposal for user confirmation | Cloud | L1 | no |
| `knowledge.search` | Search uploaded documents | Cloud | L0 | no |
| `document.read` | Read an uploaded document | Cloud | L0 | no |
| `vision.analyze` | Interpret an image or screenshot already supplied | Cloud | L0 | no |

Notes on corrections to the earlier catalogue:
- `browser.navigate` was listed as "Desktop/Cloud". A tool has exactly one location, and desktop browsing would use the user's signed-in sessions, so navigation is cloud-sandboxed and form work on the desktop uses a separate automation profile.
- Tools needed by the agents but missing before (memory, knowledge, repo/git, file creation/search, screen capture, system, vision, email search, reminder list/cancel, calendar update) were added.

## 4. Prohibited tool patterns
- Arbitrary shell command execution from model-generated strings.
- Unrestricted filesystem access.
- Credential extraction.
- Disabling antivirus, firewall or OS security.
- Silent external message sending.
- Unattended purchases or financial transfers.
- Destructive bulk operations without explicit review.
- Pushing to protected branches, deployments and releases by agents.
- Permanent file deletion and file overwrite in V1.
- Clipboard or keystroke capture.
- Elevation (UAC) requests from the bridge.

## 5. Desktop path policy
Use canonicalized paths and reject traversal, symlinks and junctions escaping allowed roots, network shares (UNC) unless explicitly enabled, device paths (`\\?\`, `\\.\`), NTFS alternate data streams (`file.txt:stream`), reserved names (CON, NUL, COM1…), 8.3 short names that resolve outside the root, and protected system directories. Compare paths case-insensitively after canonicalization. Enforce file-size and file-type limits. Re-check the path at execution time, not only at planning time.

## 6. Command profiles (`terminal.run_profile`)
A profile is defined by the user in a local, user-owned file that the model cannot write. It fixes: profile id, executable (absolute path), argument template with typed parameters, working directory root, environment allowlist (no secrets), timeout, output size cap and whether network is allowed (default off). Examples: `git_status`, `run_tests`, `lint`, `typecheck`. The model supplies only the profile id and typed parameters.

## 7. Approval object
Approval must bind to:
- exact task and step;
- exact tool, tool version and normalized arguments (`args_hash`);
- target resource;
- risk level;
- expiration;
- one-time nonce;
- user and device identity.

Any material change to arguments invalidates approval. An approval is consumed on dispatch and cannot be reused. The approval screen is rendered from the normalized arguments, never from model prose, and for egress tools it displays the exact data that will leave.

## 8. Versioning
Tools are versioned; a breaking schema change is a new version. Old versions are disabled, not mutated, so audit records stay interpretable.
