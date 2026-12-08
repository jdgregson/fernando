(() => {
    let state = null;
    let signature = '';
    let polling = false;
    let active = null;
    const offered = new Set();
    const area = () => document.getElementById('repositoryList');
    const node = (tag, text, className) => {
        const element = document.createElement(tag);
        if (text !== undefined) element.textContent = text;
        if (className) element.className = className;
        return element;
    };
    const overlay = node('div', undefined, 'modal repository-dialog');
    overlay.id = 'repositoryDialog';
    const panel = node('div', undefined, 'modal-content');
    panel.setAttribute('role', 'dialog');
    panel.setAttribute('aria-modal', 'true');
    panel.setAttribute('aria-labelledby', 'repositoryDialogTitle');
    overlay.append(panel);
    document.body.append(overlay);
    bindModalBackdrop(overlay, () => cancelDialog());
    document.addEventListener('keydown', event => {
        if (active && event.key === 'Escape') {
            event.preventDefault();
            event.stopImmediatePropagation();
            cancelDialog();
        }
    }, true);

    function message(text, owner = active) {
        const target = owner?.error || document.getElementById('repositoryMessage');
        target.textContent = text;
        target.hidden = !text;
    }
    async function api(action, data) {
        const response = await fetch('/api/repositories' + (action ? '/' + action : ''), {
            method: action ? 'POST' : 'GET',
            headers: {'X-API-Key': window.FERNANDO_API_KEY, 'Content-Type': 'application/json'},
            ...(action ? {body: JSON.stringify(data)} : {})
        });
        const result = await response.json();
        if (!response.ok) throw new Error(result.error || 'Repository request failed');
        return result;
    }
    function button(text, handler, className = '') {
        const element = node('button', text, 'modal-close ' + className);
        element.type = 'button';
        element.addEventListener('click', async () => {
            const owner = active;
            try {
                await handler();
            } catch (error) {
                message(error.message, owner);
            }
        });
        return element;
    }
    function closeDialog() {
        panel.querySelectorAll('input[type=password]').forEach(input => { input.value = ''; });
        const focus = active?.focus;
        active = null;
        overlay.classList.remove('open');
        panel.replaceChildren();
        if (focus?.isConnected) focus.focus({preventScroll: true});
    }
    async function cancelDialog() {
        if (!active || active.busy) return;
        const owner = active;
        try {
            if (owner.request) await api('dismiss', {request_id: owner.request.id});
            closeDialog();
            await refresh();
            offerRequest();
        } catch (error) {
            message(error.message, owner);
        }
    }
    function editor(title, options = {}) {
        const focus = active?.focus || document.activeElement;
        panel.replaceChildren();
        const heading = node('div', title, 'modal-header');
        heading.id = 'repositoryDialogTitle';
        const body = node('div', undefined, 'modal-body');
        const error = node('p', undefined, 'repository-error');
        error.setAttribute('role', 'alert');
        error.hidden = true;
        const fields = node('form', undefined, 'repository-form');
        body.append(error, fields);
        panel.append(heading, body);
        active = {heading, fields, error, focus, busy: false, ...options};
        overlay.classList.add('open');
        requestAnimationFrame(() => fields.querySelector('input:not([type=hidden]):not([readonly]):not([disabled]), button')?.focus({preventScroll: true}));
        return fields;
    }
    function field(container, title, type = 'text', autocomplete) {
        const label = node('label', undefined, 'settings-row repository-field');
        label.append(node('span', title, 'settings-label'));
        const input = node('input', undefined, 'settings-input');
        input.type = type;
        input.name = title.toLowerCase().replace(/[^a-z0-9]+/g, '-');
        if (autocomplete) input.autocomplete = autocomplete;
        label.append(input);
        container.append(label);
        return input;
    }
    function repositoryField(fields, repository) {
        const identity = node('div', undefined, 'settings-row repository-field');
        identity.append(node('span', 'Repository', 'settings-label'), node('span', repository.name, 'repository-name'));
        const input = node('input');
        input.type = 'hidden';
        input.name = 'username';
        input.autocomplete = 'username';
        input.value = repository.remote;
        fields.append(identity, input);
    }
    function durationField(fields, seconds = 3600) {
        const input = field(fields, 'Unlock for (minutes)', 'number');
        input.min = '1';
        input.max = '1440';
        input.step = '1';
        input.required = true;
        input.value = String(Math.max(1, Math.ceil(seconds / 60)));
        return input;
    }
    function submit(fields, title, handler, className = '') {
        const owner = active;
        const controls = node('div', undefined, 'repository-actions template-form-actions');
        const save = node('button', title, 'modal-close repository-primary ' + className);
        save.type = 'submit';
        controls.append(button(owner.request ? 'Dismiss' : 'Cancel', cancelDialog), save);
        fields.append(controls);
        fields.addEventListener('submit', async event => {
            event.preventDefault();
            if (owner.busy) return;
            owner.busy = true;
            fields.querySelectorAll('button').forEach(item => { item.disabled = true; });
            message('', owner);
            let next;
            let success = false;
            try {
                next = await handler();
                success = true;
            } catch (error) {
                message(error.message, owner);
            } finally {
                fields.querySelectorAll('input[type=password]').forEach(input => {
                    input.value = '';
                    input.dispatchEvent(new Event('input'));
                });
                owner.busy = false;
                fields.querySelectorAll('button').forEach(item => { item.disabled = false; });
            }
            if (!success) return;
            if (active === owner) closeDialog();
            await refresh().catch(error => message(error.message, null));
            if (next) next();
            else offerRequest();
        });
    }
    function keyForm(repository, request) {
        const generating = !repository.public_key;
        const fields = editor((generating ? 'Create key: ' : 'Unlock: ') + repository.name, {request});
        repositoryField(fields, repository);
        if (request?.reason) fields.append(node('p', request.reason, 'repository-description'));
        let passphrase;
        let confirmation;
        if (generating || repository.encrypted) {
            passphrase = field(fields, generating ? 'Key passphrase (optional)' : 'Key passphrase', 'password', generating ? 'new-password' : 'current-password');
            passphrase.required = !generating;
        }
        if (generating) {
            confirmation = field(fields, 'Confirm passphrase', 'password', 'new-password');
            const sync = () => {
                const visible = !!passphrase.value;
                confirmation.parentElement.hidden = !visible;
                confirmation.disabled = !visible;
                confirmation.required = visible;
                if (!visible) confirmation.value = '';
                confirmation.setCustomValidity(visible && confirmation.value && confirmation.value !== passphrase.value ? 'Passphrases do not match' : '');
            };
            passphrase.addEventListener('input', sync);
            passphrase.addEventListener('change', sync);
            confirmation.addEventListener('input', sync);
            sync();
        }
        const duration = generating ? null : durationField(fields, request?.duration);
        submit(fields, generating ? 'Create key' : 'Unlock', async () => {
            if (generating && passphrase.value !== confirmation.value) throw new Error('Passphrases do not match');
            const result = await api(generating ? 'generate' : 'unlock', {
                repository_id: repository.id,
                passphrase: passphrase?.value || '',
                no_passphrase: generating && !passphrase.value,
                ...(!generating ? {duration_seconds: Number(duration.value) * 60, request_id: request?.id} : {})
            });
            if (generating) return () => exchangeForm(result);
        });
    }
    function addForm() {
        const fields = editor('Add repository');
        const remote = field(fields, 'SSH remote URL');
        remote.placeholder = 'git@github.com:owner/repository.git';
        remote.required = true;
        const name = field(fields, 'Name');
        submit(fields, 'Continue', async () => {
            const repository = await api('create', {remote: remote.value, name: name.value});
            offered.add('setup:' + repository.id);
            return () => keyForm(repository);
        });
    }
    function keyControls(repository) {
        const controls = node('div', undefined, 'repository-actions');
        const copyRow = node('div', undefined, 'repository-copy-row');
        const copied = node('span', '', 'repository-copy-status');
        copied.setAttribute('role', 'status');
        copyRow.append(button('Copy public key', async () => {
            copied.textContent = '';
            await navigator.clipboard.writeText(repository.public_key);
            copied.textContent = 'Public key copied.';
        }), copied);
        controls.append(copyRow);
        const link = node('a', 'GitHub deploy keys', 'repository-link');
        link.href = repository.deploy_keys_url;
        link.target = '_blank';
        link.rel = 'noopener noreferrer';
        copyRow.append(link);
        return controls;
    }
    function exchangeForm(repository) {
        const fields = editor('Add the key to GitHub');
        fields.append(node('p', repository.name, 'repository-description'));
        fields.append(node('p', 'Add this public key in the repository’s deploy key settings. Enable Allow write access if you want to push changes.', 'repository-description'));
        fields.append(node('pre', repository.public_key, 'repository-key'));
        fields.append(keyControls(repository));
        const actions = node('div', undefined, 'repository-actions template-form-actions');
        actions.append(button('Done', cancelDialog), button('Clone repository', () => cloneForm(repository), 'repository-primary'));
        fields.append(actions);
    }
    function cloneForm(repository) {
        const fields = editor('Clone: ' + repository.name);
        repositoryField(fields, repository);
        fields.append(node('p', 'Add the deploy key in GitHub before continuing.', 'repository-description'));
        const folder = field(fields, 'Folder name');
        folder.value = repository.remote.split('/').pop().replace(/\.git$/, '');
        folder.required = true;
        const destination = node('p', undefined, 'repository-destination');
        const update = () => { destination.textContent = state.clone_root + '/' + folder.value; };
        folder.addEventListener('input', update);
        update();
        fields.append(destination);
        let passphrase;
        let duration;
        if (!repository.unlocked) {
            if (repository.encrypted) {
                passphrase = field(fields, 'Key passphrase', 'password', 'current-password');
                passphrase.required = true;
            }
            duration = durationField(fields);
        }
        submit(fields, repository.unlocked ? 'Clone repository' : 'Unlock and clone', async () => {
            if (duration) await api('unlock', {repository_id: repository.id, passphrase: passphrase?.value || '', duration_seconds: Number(duration.value) * 60});
            const job = await api('clone', {repository_id: repository.id, folder: folder.value});
            return () => cloneProgress(repository, job);
        });
    }
    function deleteForm(repository) {
        const fields = editor('Delete: ' + repository.name);
        fields.append(node('p', 'Delete this registration and its local SSH key? The code checkout will be kept.', 'repository-description'));
        if (repository.public_key) {
            fields.append(node('p', 'Remove the public deploy-key entry in GitHub separately.', 'repository-description'));
            const link = node('a', 'GitHub deploy keys', 'repository-link');
            link.href = repository.deploy_keys_url;
            link.target = '_blank';
            link.rel = 'noopener noreferrer';
            fields.append(link);
        }
        submit(fields, 'Delete repository', async () => {
            await api('delete', {repository_id: repository.id});
        }, 'sa-btn-danger');
    }
    function cloneProgress(repository, job) {
        const fields = editor('Cloning: ' + repository.name, {cloneId: job.id, repository});
        fields.append(node('p', job.destination, 'repository-destination'));
        const status = node('p', 'Cloning…', 'repository-description');
        status.setAttribute('role', 'status');
        active.cloneStatus = status;
        fields.append(status);
        const controls = node('div', undefined, 'repository-actions template-form-actions');
        const close = button('Run in background', cancelDialog);
        active.cloneClose = close;
        controls.append(close);
        fields.append(controls);
        updateProgress();
    }
    function updateProgress() {
        if (!active?.cloneId) return;
        const job = state.clones.find(item => item.id === active.cloneId);
        if (!job) return;
        active.cloneStatus.textContent = job.status === 'completed' ? 'Repository cloned.' : job.status === 'running' ? 'Cloning…' : job.error || 'Cloning failed.';
        if (job.status !== 'running') {
            active.heading.textContent = (job.status === 'completed' ? 'Cloned: ' : 'Clone failed: ') + active.repository.name;
            active.cloneClose.textContent = 'Close';
        }
    }
    function detail(card, label, text, className = '') {
        const row = node('div', undefined, 'auth-card-row');
        row.append(node('span', label, 'auth-card-label'), node('span', text, 'repository-value ' + className));
        card.append(row);
    }
    function statusText(repository) {
        if (!repository.public_key) return 'Key setup required';
        if (!repository.unlocked) return 'Locked';
        return 'Unlocked · ' + Math.max(0, Math.ceil((repository.expires_at * 1000 - Date.now()) / 60000)) + ' min';
    }
    function render() {
        const expanded = new Set([...area().querySelectorAll('details[open]')].map(item => item.dataset.repository));
        area().replaceChildren();
        for (const repository of state.repositories) {
            const card = node('section', undefined, 'auth-card repository-card');
            const header = node('div', undefined, 'auth-card-header');
            const badge = node('span', statusText(repository), 'sa-badge' + (repository.unlocked ? ' running' : ''));
            badge.dataset.repositoryStatus = repository.id;
            header.append(node('h3', repository.name, 'auth-card-name'), badge);
            card.append(header);
            detail(card, 'Remote', repository.remote, 'repository-remote');
            const clone = state.clones.find(item => item.repository_id === repository.id);
            if (clone) {
                detail(card, 'Local folder', clone.destination);
                detail(card, 'Clone status', clone.status === 'running' ? 'Cloning…' : clone.status === 'completed' ? 'Cloned' : clone.status === 'interrupted' ? 'Interrupted' : 'Failed');
                if (clone.error) card.append(node('p', clone.error, 'repository-error'));
            }
            const controls = node('div', undefined, 'repository-actions');
            if (!repository.public_key) controls.append(button('Create key', () => keyForm(repository)));
            else {
                controls.append(button(repository.unlocked ? 'Lock' : 'Unlock', async () => {
                    if (!repository.unlocked) return keyForm(repository);
                    await api('lock', {repository_id: repository.id});
                    await refresh();
                }));
                const cloneButton = button(clone?.status === 'running' ? 'Cloning…' : 'Clone', () => cloneForm(repository));
                cloneButton.disabled = clone?.status === 'running';
                controls.append(cloneButton);
            }
            const remove = button('Delete', () => deleteForm(repository), 'sa-btn-danger');
            remove.disabled = clone?.status === 'running';
            if (remove.disabled) remove.title = 'Wait for cloning to finish';
            controls.append(remove);
            card.append(controls);
            if (repository.public_key) {
                const key = node('details', undefined, 'repository-key-details');
                key.dataset.repository = repository.id;
                key.open = expanded.has(repository.id);
                key.append(node('summary', 'Deploy key'));
                detail(key, 'Fingerprint', repository.fingerprint, 'repository-fingerprint');
                key.append(node('pre', repository.public_key, 'repository-key'));
                const actions = keyControls(repository);
                if (repository.unlocked) actions.append(button('Verify access', async () => {
                    await api('verify', {repository_id: repository.id});
                    message('Repository read access verified.', null);
                }));
                key.append(actions);
                card.append(key);
            }
            for (const request of state.requests.filter(item => item.repository_id === repository.id)) {
                const row = node('div', undefined, 'repository-request');
                row.append(node('span', 'Unlock requested'), button('Review', () => keyForm(repository, request)));
                card.append(row);
            }
            area().append(card);
        }
        if (!state.repositories.length) area().append(node('p', 'No repositories added.', 'repository-description'));
        const addRow = node('div', undefined, 'settings-add-row');
        const add = button('+ Add Repository', addForm);
        add.className = 'auth-add-btn';
        addRow.append(add);
        area().append(addRow);
    }
    async function refresh() {
        const next = await api();
        state = next;
        const nextSignature = JSON.stringify(next);
        if (signature !== nextSignature) {
            render();
            signature = nextSignature;
        } else {
            for (const repository of state.repositories) {
                const badge = area().querySelector('[data-repository-status="' + repository.id + '"]');
                if (badge) badge.textContent = statusText(repository);
            }
        }
        if (active?.request && !active.busy && !state.requests.some(item => item.id === active.request.id)) closeDialog();
        updateProgress();
        return state;
    }
    function offerRequest() {
        if (!state || active || document.hidden) return;
        const request = state.requests.find(item => !offered.has(item.id));
        if (request) {
            const repository = state.repositories.find(item => item.id === request.repository_id);
            if (repository) {
                offered.add(request.id);
                keyForm(repository, request);
                return;
            }
        }
        const setup = state.repositories.find(item => !item.public_key && !offered.has('setup:' + item.id));
        if (setup) {
            offered.add('setup:' + setup.id);
            keyForm(setup);
        }
    }
    window.loadRepositories = refresh;
    window.openRepositories = () => {
        openSettings();
        switchSettingsTab('repositories', document.getElementById('repositoriesTabButton'));
        document.getElementById('repositoriesTabButton').scrollIntoView({block: 'nearest', inline: 'nearest'});
    };
    async function poll() {
        if (polling || document.hidden) return;
        polling = true;
        try {
            await refresh();
            offerRequest();
        } catch (error) {
            if (document.getElementById('settingsModal').classList.contains('open')) message(error.message, null);
        } finally {
            polling = false;
        }
    }
    if (new URL(location.href).searchParams.get('settings') === 'repositories') setTimeout(window.openRepositories, 0);
    document.addEventListener('visibilitychange', () => { if (!document.hidden) poll(); });
    setInterval(poll, 2000);
    poll();
})();
