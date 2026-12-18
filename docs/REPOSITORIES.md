# Repository entitlements

## Verification

Run `venv/bin/python -m pytest -q tests/test_repositories.py` and `node --test tests/test_repositories_ui.js` from the repository root. Use an isolated Linux account with OpenSSH, a systemd user manager and disposable repositories for lifecycle checks.

1. Register two repositories. Check that each has its own key and agent. Exercise locked access, a pending request, invalid passphrase, approval, expiry and explicit locking.
2. Check agent reuse and expiry across Fernando restarts. Confirm that changing the remote clears access and pending requests. Verify access to the second repository is unaffected.
3. Clone explicitly. Exercise destination conflicts and attempts to change or delete the repository mid-clone. Add an uncommitted file, delete the registration and confirm the checkout survives while its key and agent are removed.
4. Clean up the disposable agents, credentials and checkouts.

Settings > Repositories manages GitHub deploy keys using ordinary OpenSSH programs running as the Fernando OS user. No separate service account, credential daemon, signing proxy, browser pairing or root installation is involved.

## Setup and use

1. Add a GitHub SSH remote URL and an optional display name.
2. Enter an optional key passphrase. Confirmation appears only when a passphrase is entered; leaving it empty creates a passwordless key.
3. Copy the public key into GitHub's repository Settings > Deploy keys. Enable Allow write access if pushes are intended.
4. Unlock the repository for the desired duration.

The key-exchange step offers an optional **Clone repository** action after adding the public key in GitHub. Choose a folder name under Fernando's `data/repositories` directory; unlock first if necessary. Cloning runs in the background, uses the repository's SSH agent, and persists its `core.sshCommand` in the checkout. Existing folders are never overwritten. The repository card shows the destination and clone status. Failed or interrupted clone files are retained for inspection; choose another folder or remove the failed checkout before retrying. Clone processes have a ten-minute limit. Previously created checkouts remain at their existing locations.

## Delete a registration

Choose **Delete** on the repository card and confirm. Fernando unloads the key, stops its matching ordinary SSH agent when still present, removes the local key directory and repository registration, and removes its pending requests and clone-status records. Audit history is retained. The checkout, uncommitted files and Git configuration remain untouched. Delete is unavailable while a clone is running.

Remove the public deploy-key entry from GitHub separately using the link in the confirmation dialog. SSH deploy keys cannot manage GitHub repository settings. To use a retained checkout with a newly registered key, apply that registration's checkout configuration command.

`ssh-keygen` creates the key pair. `ssh-agent` provides a dedicated agent for that repository. `ssh-add -t <seconds>` loads the key and makes OpenSSH remove it at expiration. Lock uses `ssh-add -D`. Empty agents are reused when unlocking again; expiration removes the key, not necessarily the agent process.

On Linux, each ordinary SSH agent runs in a transient systemd user unit named `fernando-repository-<id>.service`, outside Fernando's web and runtime service groups. Web and full Fernando restarts retain the same agent socket, loaded key and original expiry. Enable the user manager once with `sudo loginctl enable-linger fernando`; the Linux installer does this for new installations. These units do not autostart unlocked keys after a host reboot; keys previously killed by mutation require one new user unlock. macOS continues using its ordinary daemonized SSH agents.

The passphrase goes from the UI to the OpenSSH prompt through a non-echoing pseudo-terminal using Pexpect. It is not placed in process arguments, environment variables, metadata, logs or a temporary passphrase file. The private key file uses OpenSSH's passphrase encryption when a passphrase is selected.

## Shared access

Unlocks are repository-wide across Fernando chats. Settings displays Locked or the remaining unlock time and provides Lock/Unlock controls. The requesting chat is recorded in the audit history rather than displayed on the repository card.

Repositories shares the compact table layout used by MCP servers, Steering and Templates. The original pencil/remove controls are retained. Lock/Unlock sits in the same action row, with remaining time beside the actions on wide screens rather than underneath the button. Clone and deploy-key controls are inside the pencil editor, not on the table row. Editing a display name preserves the grant; changing the remote locks the key and requires registering its public key with the destination repository. Existing checkout remotes and key files are not rewritten.

Pending unlock requests open a separate modal over the live chat without opening Settings, including requests already pending when the page loads. The form is not replaced during status polling. Dismiss resolves the request without unlocking; requests approved in another view close automatically.

The chat header's Session Info modal links to Repositories through the existing source-validated pane bridge. A standalone chat links to the main page's Settings tab.

## Tools and Git

- `repositories_create(remote, name)` registers a repository and waits up to five minutes for UI key setup, returning the public deploy key when ready.
- `system.list_access()` returns providers and repositories with their kind, ID and lock status, plus repository public metadata, active grants and pending requests.
- `system.request_unlock(kind, id, reason)` waits up to five minutes for UI approval. An existing shared unlock is immediately usable. Only `repository` accepts `duration_seconds`. Microsoft 365 (`microsoft365`) and API key (`apiKey`) connectors unlock for one hour.
- `repositories_access(repository_id)` returns clone and checkout-configuration commands.

After a tool's waiting period ends, its request remains pending in Settings. One shared unlock satisfies all pending requests for that repository.

Git uses a normal `core.sshCommand` selecting the repository's `IdentityAgent` socket and public `IdentityFile`, with `IdentitiesOnly=yes` and `BatchMode=yes`. There is no custom SSH executable or protocol wrapper. Clone commands persist this configuration in the new checkout. Existing checkouts receive an explicit local configuration command. GitHub enforces the deploy key's repository scope, and normal OpenSSH known-hosts verification applies.

For configured checkouts, an active grant replaces the command tools' one-use commit/push authorization. Unregistered checkouts retain their existing policy. Other credentials and remotes are not automatically changed. Already authenticated SSH connections may finish after key expiration.

## Files

All state belongs to the Fernando OS user under `~/.ssh/fernando-repositories/`:

- `<repository-id>/id_ed25519`: private key, mode 0600.
- `<repository-id>/id_ed25519.pub`: public deploy key.
- `<repository-id>/agent.sock`: ordinary OpenSSH agent socket.
- `metadata.sqlite3`: repository names, public keys, request status, unlock timestamps and audit history.

The enclosing directory is mode 0700. Passphrases are not stored in the metadata database. The UI checks the actual agent identity before reporting an active grant. If an agent exits, the repository becomes locked and the next approved unlock starts a new ordinary agent.

The feature uses Fernando's existing API-key authentication and configured-Origin checks. It is not a sandbox around the Fernando OS user. No root installation step is required; OpenSSH and the Python dependency `pexpect==4.9.0` are required.
