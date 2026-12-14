function createOpenAIUsage(container, apiKey, {inline = false, onData, onError} = {}) {
    container.classList.add('openai-usage');
    const usage = {
    container,
    apiKey,
    enabled: false,
    pending: false,
    fetchedAt: 0,
    data: null,
    revision: 0,
    profileId: null,

    configure({backend, model, profileId}) {
        const enabled = backend === 'opencode' && model?.startsWith('openai/') && Boolean(profileId);
        if (enabled !== this.enabled || profileId !== this.profileId) {
            this.enabled = enabled;
            this.profileId = profileId;
            this.revision++;
            this.pending = false;
            this.fetchedAt = 0;
            this.data = null;
            this.container.replaceChildren();
            this.overlay?.remove();
        }
        this.container.hidden = !enabled;
        if (enabled) this.refresh();
    },

    refresh() {
        if (!this.enabled || this.pending || Date.now() - this.fetchedAt < 60000) return;
        this.pending = true;
        const revision = this.revision;
        const container = this.container;
        if (!this.data) container.textContent = 'OpenAI usage…';
        fetch('/api/openai_quota?profile_id=' + encodeURIComponent(this.profileId), {headers: {'X-API-Key': this.apiKey}})
            .then(async response => {
                const data = await response.json();
                if (!response.ok) {
                    const error = new Error(data.error || 'OpenAI usage request failed: ' + response.status);
                    error.status = response.status;
                    throw error;
                }
                return data;
            })
            .then(data => {
                if (data.error) throw new Error(data.error);
                if (revision !== this.revision || !this.enabled) return;
                this.data = data;
                onData?.(data);
                this.render();
            })
            .catch(error => {
                if (revision !== this.revision || !this.enabled) return;
                container.textContent = 'OpenAI usage unavailable';
                container.title = error.message;
                onError?.(error);
            })
            .finally(() => {
                if (revision !== this.revision) return;
                this.pending = false;
                this.fetchedAt = Date.now();
            });
    },

    color(remaining) {
        return remaining >= 50 ? 'green' : remaining >= 20 ? 'yellow' : 'red';
    },

    render() {
        const container = this.container;
        container.replaceChildren();
        container.removeAttribute('title');
        if (inline) {
            this.renderWindows(container);
            if (!this.data.windows?.length) container.append(document.createTextNode('Quota unavailable'));
            return;
        }
        const pill = document.createElement('button');
        pill.type = 'button';
        pill.className = 'quota-pill';
        pill.setAttribute('aria-label', 'OpenAI usage details');
        const windows = this.data.windows || [];
        for (const window of windows) {
            const segment = document.createElement('span');
            segment.className = 'qp-seg qp-' + this.color(window.remaining_percent);
            const label = document.createElement('span');
            label.className = 'qp-label';
            label.textContent = inline ? ({'7d': 'Weekly', '5h': '5-hour'}[window.label] || window.label) : window.label;
            const value = document.createElement('span');
            value.className = 'qp-val';
            value.textContent = Math.round(window.remaining_percent) + '%';
            segment.append(label, value);
            pill.appendChild(segment);
        }
        if (!windows.length) pill.textContent = 'OpenAI usage';
        pill.addEventListener('click', () => this.showDetails());
        container.appendChild(pill);
    },

    showDetails() {
        document.getElementById('quotaModalOverlay')?.remove();
        const overlay = document.createElement('div');
        this.overlay = overlay;
            overlay.id = 'quotaModalOverlay';
            overlay.className = 'quota-modal-overlay';
            overlay.setAttribute('role', 'dialog');
            overlay.setAttribute('aria-modal', 'true');
            overlay.setAttribute('aria-label', 'OpenAI usage');
            bindModalBackdrop(overlay, () => this.hideDetails());
            document.body.appendChild(overlay);
            overlay.addEventListener('keydown', event => {
                if (event.key === 'Escape') this.hideDetails();
                if (event.key === 'Tab') { event.preventDefault(); overlay.querySelector('button').focus(); }
            });
        overlay.replaceChildren();
        const modal = document.createElement('div');
        modal.className = 'quota-modal';
        const header = document.createElement('div');
        header.className = 'quota-modal-header';
        const title = document.createElement('span');
        title.className = 'quota-modal-title';
        title.textContent = 'OpenAI Usage';
        const close = document.createElement('button');
        close.type = 'button';
        close.className = 'quota-modal-close';
        close.setAttribute('aria-label', 'Close OpenAI usage');
        close.innerHTML = '<svg width="14" height="14" viewBox="0 0 10 10" fill="none" stroke="currentColor" stroke-width="1.5"><path d="m1 1 8 8M9 1l-8 8"/></svg>';
        close.addEventListener('click', () => this.hideDetails());
        header.append(title, close);
        const plan = document.createElement('div');
        plan.className = 'quota-modal-plan';
        plan.textContent = 'Plan: ' + (this.data.plan_type || 'Unknown') + (this.data.email ? ' · ' + this.data.email : '');
        modal.append(header, plan);
        this.renderWindows(modal);
        overlay.appendChild(modal);
        overlay.classList.add('open');
        close.focus();
    },

    renderWindows(target) {
        for (const window of this.data.windows || []) {
            const section = document.createElement('div');
            section.className = 'quota-window';
            const heading = document.createElement('div');
            heading.className = 'quota-window-header';
            const label = document.createElement('span');
            label.className = 'quota-window-label';
            label.textContent = window.label;
            const percent = document.createElement('span');
            percent.className = 'quota-window-percent qw-' + this.color(window.remaining_percent);
            percent.textContent = Math.round(window.remaining_percent) + (inline ? '% remaining' : '% left');
            heading.append(label, percent);
            const bar = document.createElement('div');
            bar.className = 'quota-progress-bar';
            bar.setAttribute('role', 'progressbar');
            bar.setAttribute('aria-label', window.label + ' quota remaining');
            bar.setAttribute('aria-valuemin', '0');
            bar.setAttribute('aria-valuemax', '100');
            bar.setAttribute('aria-valuenow', Math.max(0, Math.min(100, window.remaining_percent)));
            const fill = document.createElement('div');
            fill.className = 'quota-progress-fill qw-' + this.color(window.remaining_percent);
            fill.style.width = Math.max(0, Math.min(100, window.remaining_percent)) + '%';
            bar.appendChild(fill);
            section.append(heading, bar);
            const reset = document.createElement('div');
            reset.className = 'quota-window-reset';
            const seconds = window.reset_at ? window.reset_at - Date.now() / 1000 : window.reset_after_seconds;
            if (seconds > 0) {
                reset.textContent = inline && seconds >= 86400
                    ? `Resets in ${Math.floor(seconds / 86400)}d ${Math.floor(seconds % 86400 / 3600)}h`
                    : `Resets in ${Math.floor(seconds / 3600)}h ${Math.floor(seconds % 3600 / 60)}m`;
                if (window.reset_at && !inline) reset.textContent += ' (' + new Date(window.reset_at * 1000).toLocaleString([], {hourCycle: 'h23'}) + ')';
                section.appendChild(reset);
            }
            target.appendChild(section);
        }
    },

    hideDetails() {
        this.overlay?.remove();
        this.container.querySelector('button')?.focus();
    },
    destroy() {
        clearInterval(this.timer);
        this.enabled = false;
        this.revision++;
        this.overlay?.remove();
    },
};

    usage.timer = setInterval(() => usage.refresh(), 60000);
    return usage;
}
