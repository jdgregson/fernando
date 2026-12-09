# Repository verification

## Consistent settings tables

MCP, Steering, Templates and Repositories use the shared context-table classes, column alignment, edit/remove controls and bottom-left Add actions. Steering now has a pencil editor with Save/Cancel. Repository name/remote editing is supported, with Clone and deploy-key actions inside that editor. Original edit/remove styling was restored after the initial preview; Lock/Unlock is inline with those controls, with no redundant Locked/Unlocked label or time beneath it.

Ten Python tests and six UI tests passed, including repository edit/key preservation and remote-change locking, Steering save/cancel/global preservation, clone access through the editor and pending unlock prompts. Actual Chrome fixture layouts were inspected across the four tabs, plus repository editing and a 390px viewport. The corrected Lock and Edit buttons measured 46x33 CSS pixels at the same vertical position; the original remove button remained 44x33. The mobile document width remained 390px with no horizontal overflow. The fixture uses production UI sources and mock data, not production registrations.

Evidence is under `/home/fernando/projects/fernando-repositories-verification/tables/` and `table-native.log`. Activation completed after the full application restart: all four live table containers and served JS/CSS match source. The existing unlocked cockpit-machines agent retained the exact PID, process creation time and expiration recorded in `table-live-agent.json`; native `ssh-add -l` still returned its registered fingerprint. No production keys, repository metadata or checkouts were changed by the tests.

## Agent restart continuity

Linux agents now run as ordinary `ssh-agent -D` processes in transient systemd user units, outside Fernando's web/runtime service groups. The owner enabled lingering for the Fernando account; `setup.sh` enables it for new Linux installations. macOS retains its existing native daemonized-agent path.

An isolated encrypted test key was loaded with a ten-minute lifetime and used to sign and verify a message. After an actual full Fernando mutation and then an actual web-only mutation, the same agent process retained the original expiration timestamp and successfully signed and verified again. Application Lock then removed the identity, confirmed by native `ssh-add`; deleting the fixture stopped its agent and removed its temporary key files. No production keys were used or unlocked for these tests.

Native regression tests also passed with explicit user-slice ownership checks, OpenSSH-enforced expiry, agent reuse and deletion. Durable proof: `/home/fernando/projects/fernando-repositories-verification/agent-restart-proof.json`, `verify-agent-restart.py`, and `agent-user-units.log`. The runtime change is active. No commit or push was performed for this follow-up.

## Release checks

Repositories is placed immediately after Templates in Settings. Final security review used Semgrep's `p/python`, `p/javascript` and `p/security-audit` rules against the repository backend, routes, tools, UI and shared system MCP module. No findings occurred in the new repository files. Four existing `urllib` audit findings in the system MCP module were reviewed: each request uses a fixed localhost HTTP endpoint, with encoded query parameters where applicable; caller input does not control the scheme or host. No rules were suppressed. Reports are in `/home/fernando/projects/fernando-repositories-verification/security-final.json` and `security-final.log`.

Final functional checks passed nine Python tests and five frontend tests. Shared-file staging includes only this feature's changes and preserves concurrent MCP/profile and lifecycle work.

## Checkout directory and Delete

New clones use Fernando's `data/repositories`; the directory was created and is covered by the existing `data/` Git ignore rule. Existing production checkouts were not moved.

Delete removes the local registration and key directory, unloads the agent and terminates the matching recorded agent process, clears pending requests/clone records, and retains checkout files and audit history. The confirmation explicitly identifies GitHub's separate public-key cleanup. Deletion is blocked while cloning.

The native regression verified that an actual cloned working tree, uncommitted file and exact `.git/config` bytes survive deletion while key files, agent socket, registry entry and requests disappear. It also verified deletion of an entry before key setup and rejection during an active clone. Five UI tests passed including deletion confirmation. Evidence: `/home/fernando/projects/fernando-repositories-verification/repository-delete-native.log`. Production registrations and checkouts were not deleted as tests. Activation completed after the application/MCP restart: the live authenticated API reports `/home/fernando/fernando/data/repositories`, both cockpit-machines and SlopNews registrations remain present, and the served Delete UI exactly matches source.

## Repository UI and clone workflow revision

Implemented optional passphrase entry with conditional confirmation, Auth-style repository cards, a standalone live unlock modal and the optional post-key-exchange clone step. Ordinary same-user OpenSSH remains unchanged.

Eight Python tests passed, including the native key tests plus actual Git clone contents, persisted SSH configuration, existing-directory protection, locked-repository rejection, visible failure and interruption states. Clone transport in these isolated tests uses a local Git fixture; no production repository was cloned as a test.

Four frontend tests passed: optional/conditional passphrase fields; pending unlock over the chat on first load without opening Settings; retained expanded card details across polling; explicit unlock-before-clone sequencing and background progress.

Actual Chrome screenshots were inspected at desktop size and a 390px viewport using the production Settings markup, CSS and repository frontend with a mock API. Verified the new card, the prompt above a chat iframe with Settings closed, hidden and visible confirmation fields, and post-exchange clone form. The 390px document had no horizontal overflow. This is rendered component verification, not an owner-device playtest or real private-GitHub clone.

Durable native log: `/home/fernando/projects/fernando-repositories-verification/repository-ui-clone-native.log`. Browser fixture and screenshots: `/home/fernando/projects/fernando-repositories-verification/ui-v2/`. Production keys, grants and checkouts were not modified by the tests.

Activation completed after the full application/MCP restart. The authenticated live API includes `clone_root` and `clones`, preserves the original cockpit-machines registration, and reports zero production clone jobs. Served JavaScript and CSS exactly match source: SHA256 `4d9e297f77abc11e44beabe42501668bb9793a5f27e00d946b5fbfb54c79ff5f` and `43c98ddc41fd2d199df4d40b08faa221a60aa92a2c3e03a9a7f0852fa41c4b08`, respectively.

## Initial OpenSSH activation

Full application/MCP restart completed. The live repository-list tool and authenticated `/api/repositories` both returned an empty production registry with no pairing field. Served Settings markup includes Repositories, and the served frontend contains key creation/unlock controls without browser pairing. No production fixture keys or repositories were created. The feature is active without a root installer.

## Current implementation

The earlier dedicated-account credential service, signing proxy, browser pairing, root installer and custom SSH wrapper were removed at Jonathan's direction. They were never installed on the Fernando host. Their earlier test logs are historical, not evidence for the current architecture.

The current implementation runs standard `ssh-keygen`, `ssh-agent` and `ssh-add` under the same OS user as Fernando. It keeps the requested Settings UI, Session Info link, repository metadata, tools and audit attribution.

## Verification

`venv/bin/python tests/test_repositories.py -v` passed six tests, including real OpenSSH operations:

- Generated a passphrase-encrypted OpenSSH private key; confirmed its cipher is not `none`, mode 0600 and current-user ownership.
- Started an ordinary same-user SSH agent, loaded the key with a two-second lifetime and signed an actual message through the agent using the public identity.
- Made no application expiration calls during the wait. OpenSSH independently removed the identity while the empty agent remained alive.
- Verified manual lock, wrong-passphrase rejection and reuse of the existing ordinary agent on unlock.
- Verified explicitly passwordless key generation and loading.
- Verified repository-specific normal SSH configuration, checkout identification and locked-grant rejection.
- Verified shared requests are satisfied by one unlock and the requesting chat is logged.
- Verified API authentication, configured-Origin checks, removal of pairing endpoints/cookies, tool registration, setup waiting and replacement of legacy approval for registered grants.

Native test agents and generated keys are cleaned up by the tests. Evidence: `/home/fernando/projects/fernando-repositories-verification/openssh-native.log`.

The retained Settings and Session Info UI previously passed isolated browser checks, including the source-validated pane bridge and 390px layout. Pairing controls are now removed. No real GitHub deploy key has been registered by these tests. No broad security scan or project commit/push was performed.
