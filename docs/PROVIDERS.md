# Installing and configuring agent providers

Fernando supports Amazon Bedrock, Kiro, OpenCode, and Claude Code through independent ACP adapters. Any one provider can be the only enabled provider.

## Installation and detection

Both `setup.sh` and `setup-mac.sh` run the provider configurator. It lists detected executables, asks which providers to use, and asks for a default when multiple providers are selected.

For unattended setup, set `FERNANDO_PROVIDERS` to comma-separated provider IDs (`bedrock`, `kiro`, `opencode`, `claude-code`) or `detect`. Set `FERNANDO_DEFAULT_PROVIDER` when selecting a particular default. Detection includes the built-in Bedrock runtime and searches the Fernando service account's PATH and standard installation locations.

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

Settings > Providers controls runtime enablement and separate default accounts for ACP chats, Subagents, and Jobs. Each account has an explicit default model in its Details dialog. Installation status indicates executable availability, not successful authentication. Automation without an explicit account uses the Subagents default. Scheduled subagent launchers record their selected account, runtime, and model.

Existing chats retain their original provider and native conversation identity. Legacy session records without backend metadata remain identified as Kiro sessions; changing the default does not convert them.

Select default accounts on another runtime before disabling a runtime used by any launch default. Disabled or missing runtimes are omitted from new-chat choices. Kiro-specific terminal sessions require an enabled Kiro installation.

## Amazon Bedrock

Configure an AWS profile for the Fernando service user. Complete any required IAM Identity Center login on that host. In **Settings > Providers > Add account**, select **AWS · Amazon Bedrock** and enter the profile name. The profile supplies the region unless you override it. Fernando saves the profile reference and model settings. AWS credentials remain under the control of the host's AWS SDK credential providers.

Choose a model supporting ConverseStream, system prompts, and tool use. Discovery requires `bedrock:ListFoundationModels` and `bedrock:ListInferenceProfiles`. To skip discovery, enter comma-separated model or inference profile IDs. Discovery does not establish invocation permission or tool support. Grant `bedrock:InvokeModelWithResponseStream` for chat and `bedrock:InvokeModel` for background indexing, including the destination models for cross-region inference. Select a default model in account details and assign launch defaults as needed.

Bedrock model selectors group models with explicit prompt caching first. Fernando uses [Bedrock's Converse checkpoints](https://docs.aws.amazon.com/bedrock/latest/userguide/prompt-caching.html) for supported models. Claude caches tools, instructions, and conversation prefixes. Nova caches instructions and conversation prefixes up to its 20K-token caching limit. Ergo caches tools and instructions. The default lifetime is five minutes for Claude and Nova, and 30 minutes for Ergo. Hits refresh the lifetime. Cache writes can cost more than regular input.

The second group includes models with only implicit caching and IDs whose support cannot be established. For opaque application inference profile IDs, use discovery to identify the underlying models. Manually supplied IDs skip discovery. Session Info shows the cache usage reported by Bedrock. Cache hits depend on the model's minimum prefix length, unchanged content, routing, and expiration.

## Saved accounts

Settings > Providers lists individual saved accounts for Amazon Bedrock, Kiro, OpenCode, and Claude
Code. Each row represents one account. Multiple logins to the same provider are
separate rows. Add account selects the provider and an optional label, then starts
its supported sign-in flow. An OpenCode account belongs to one upstream provider;
there is no collection of providers inside an account.

Kiro supports Builder ID, IAM Identity Center, Google, and GitHub login. Claude
Code supports Claude subscription and Anthropic Console login. OpenCode exposes
the authentication methods supported by its installed version, including OAuth
and API keys. The native CLI handles authorization and token exchange. API keys
and authorization codes are entered in password fields. Closing the dialog leaves
sign-in pending. Select **Sign-in pending** in Providers to reopen the dialog.
OpenAI device sign-in waits up to ten minutes for approval.

For OpenCode · Custom OpenAI-compatible, enter the HTTPS API base URL
including its version path and the context window in tokens. Add any required
request headers, such as `Authorization` with `Bearer <token>`, or leave the
list empty. Discovery and inference use the same headers. OpenCode reserves
one quarter of the configured context window for output.
Test and save queries `/models` before saving. Choose a default model in the
account editor. Edit endpoint settings to change context or add, replace or remove
headers. Leave a saved value blank to retain it. The URL is fixed per account.
Credentials are plaintext in a private
account file and supplied to OpenCode, readable by same-user processes but
never returned by the account API.

OpenAI device-code login is selected by default. Browser flows can present an
authorization code to paste into the dialog. When a browser redirects to an
unreachable localhost callback, paste the complete callback URL. The relay checks
the original redirect address, OAuth state, and process ownership of the listener.

The Chat launcher shows Account and Model selectors inline, preselected from the
ACP chats default account and its saved model. Choosing another account or model
for one launch does not update those defaults. Jobs select worker and reviewer
accounts independently, initially using the Jobs default. Existing chats retain
their current account when a default changes. Session Info's Current account and Model controls select
another account and model for an idle chat within its runtime, preserving its
native conversation. A model must belong to the selected account's provider.
An account without a saved default model requires an explicit model selection.

Sleeping, archival and restoration preserve the current selection. Legacy chats
without a selection resolve using their runtime's captured migration binding.
Missing accounts produce an error. Existing Jobs and scheduled launches retain
their migration account and model rather than following subsequent default changes.
Account selection does not track conversation ownership.

Existing CLI credentials are adopted in place. Old OpenCode collections are
represented as separate account records per upstream login, with existing chat
selections resolved using their current model. Credentials are not copied during
this migration. Metadata and additional credential stores live outside the
repository under `~/.local/share/fernando/provider-profiles/`.

Kiro accounts select independent `XDG_DATA_HOME` authentication stores while
retaining the shared native session directory. Claude Code accounts use separate
`CLAUDE_CONFIG_DIR` directories with the native projects directory shared for
conversation continuity. OpenCode accounts use independent authentication stores
and a shared conversation database. These settings select credentials, not
execution sandboxes. Credential files are never returned by the account API.

OpenAI account-wide quota bars and reset times appear inline in Settings >
Providers. Its chat status pill displays usage for the chat's current account.
Other quota displays show unavailable until a usage adapter exists.

## Updates

`scripts/update-backends.sh` updates enabled, Fernando-managed installations only. It does not install Kiro on systems configured for other providers or overwrite externally managed installations. Existing installations predating provider ownership metadata retain update management only for their recognized standard installation paths. Disabled providers are not updated.

Fernando-managed OpenCode installations are pinned to 1.19.3. Existing OpenCode 1.x installations can be detected and used; 2.x is not supported by the current adapter. The updater does not cross that major-version boundary or downgrade a newer installation.

## Steering and memory

Global documents live in `~/.config/fernando/steering/`; repository documents live in `steering/`. Context templates select documents independently of the provider and adapters deliver the selected context to their harnesses.

Existing global steering migrates from `~/.kiro/steering/` without rewriting its contents. The old directory becomes a compatibility symlink for standalone Kiro. Template document IDs and selections remain intact while paths change. Global memory IDs, revisions, provenance, and private recovery history are preserved. Conflicting old and new directories stop migration rather than overwriting either copy.

Fresh installations without Kiro do not need a `.kiro` directory for steering or memory.
