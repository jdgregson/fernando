# Agent providers

Fernando supports Kiro, OpenCode, and Claude Code through independent ACP adapters. Any one provider can be the only installed provider. Kiro is optional.

## Installation and detection

Both `setup.sh` and `setup-mac.sh` run the provider configurator. It lists detected executables, asks which providers to use, and asks for a default when multiple providers are selected.

For unattended setup, set `FERNANDO_PROVIDERS` to comma-separated provider IDs (`kiro`, `opencode`, `claude-code`) or `detect`. Set `FERNANDO_DEFAULT_PROVIDER` when selecting a particular default. Detection runs as the Fernando service account and searches its PATH and standard installation locations.

The configurator can also run independently:

```sh
python3 scripts/configure-providers.py --list
python3 scripts/configure-providers.py --providers detect
python3 scripts/configure-providers.py --providers opencode --default opencode
python3 scripts/configure-providers.py --providers kiro,claude-code --default claude-code
```

Detected executable paths are recorded in `data/settings.json`. Existing installations are externally managed unless already recorded as Fernando-managed. Missing selected providers are installed and managed by Fernando. A configured executable that disappears is reported as missing; another installation is not silently substituted.

Claude Code requires the ACP adapter as well as its CLI. An existing Claude CLI can be used with a Fernando-managed adapter via `CLAUDE_CODE_EXECUTABLE`. The CLI must be version 2.1.328 or newer. When no CLI exists, the adapter distribution supplies it. Authentication remains the provider's own sign-in flow.

## Runtime settings

Settings > Providers controls enablement, the default provider, and each provider's model. Installation status indicates executable availability, not successful authentication. New chats, automation without an explicit backend, and subagents without an explicit backend use the configured default. Scheduled subagent launchers record their selected backend.

Existing chats retain their original provider and native conversation identity. Legacy session records without backend metadata remain identified as Kiro sessions; changing the default does not convert them.

The default provider must be enabled. Select another default before disabling an explicitly configured default. Disabled or missing providers are omitted from new-chat choices. Kiro-specific terminal sessions require an enabled Kiro installation.

## Updates

`scripts/update-backends.sh` updates enabled, Fernando-managed installations only. It does not install Kiro on systems configured for other providers or overwrite externally managed installations. Existing installations predating provider ownership metadata retain update management only for their recognized standard installation paths. Disabled providers are not updated.

Fernando-managed OpenCode installations are pinned to 1.19.3. Existing OpenCode 1.x installations can be detected and used; 2.x is not supported by the current adapter. The updater does not cross that major-version boundary or downgrade a newer installation.

## Steering and memory

Global documents live in `~/.config/fernando/steering/`; repository documents live in `steering/`. Context templates select documents independently of the provider and adapters deliver the selected context to their harnesses.

Existing global steering migrates from `~/.kiro/steering/` without rewriting its contents. The old directory becomes a compatibility symlink for standalone Kiro. Template document IDs and selections remain intact while paths change. Global memory IDs, revisions, provenance, and private recovery history are preserved. Conflicting old and new directories stop migration rather than overwriting either copy.

Fresh installations without Kiro do not need a `.kiro` directory for steering or memory.
