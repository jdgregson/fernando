const openAIUsage = {
    enabled: false,
    pending: false,
    fetchedAt: 0,
    data: null,
    revision: 0,

    configure(providers) {
        const enabled = providers.some(provider => provider.enabled && provider.capabilities?.quota);
        if (enabled !== this.enabled) {
            this.enabled = enabled;
            this.revision++;
            this.fetchedAt = 0;
            this.data = null;
            document.getElementById('workspaceOpenAIUsage').replaceChildren();
            document.getElementById('quotaModalOverlay')?.classList.remove('open');
        }
        document.getElementById('workspaceOpenAIUsage').hidden = !enabled;
        if (enabled) this.refresh();
    },

    refresh() {
        if (!this.enabled || this.pending || Date.now() - this.fetchedAt < 60000) return;
        this.pending = true;
        const revision = this.revision;
        const container = document.getElementById('workspaceOpenAIUsage');
        if (!this.data) container.textContent = 'OpenAI usage…';
        fetch('/api/openai_quota', {headers: {'X-API-Key': window.FERNANDO_API_KEY}})
            .then(response => {
                if (!response.ok) throw new Error('OpenAI usage request failed: ' + response.status);
                return response.json();
            })
            .then(data => {
                if (data.error) throw new Error(data.error);
                if (revision !== this.revision || !this.enabled) return;
                this.data = data;
                this.render();
            })
            .catch(error => {
                if (revision !== this.revision || !this.enabled) return;
                container.textContent = 'OpenAI usage unavailable';
                container.title = error.message;
            })
            .finally(() => {
                this.pending = false;
                if (revision === this.revision) this.fetchedAt = Date.now();
            });
    },

    color(remaining) {
        return remaining >= 50 ? 'green' : remaining >= 20 ? 'yellow' : 'red';
    },

    render() {
        const container = document.getElementById('workspaceOpenAIUsage');
        container.replaceChildren();
        container.removeAttribute('title');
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
            label.textContent = window.label;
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
        let overlay = document.getElementById('quotaModalOverlay');
        if (!overlay) {
            overlay = document.createElement('div');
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
        }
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
            percent.textContent = Math.round(window.remaining_percent) + '% left';
            heading.append(label, percent);
            const bar = document.createElement('div');
            bar.className = 'quota-progress-bar';
            const fill = document.createElement('div');
            fill.className = 'quota-progress-fill qw-' + this.color(window.remaining_percent);
            fill.style.width = Math.max(0, Math.min(100, window.remaining_percent)) + '%';
            bar.appendChild(fill);
            section.append(heading, bar);
            const reset = document.createElement('div');
            reset.className = 'quota-window-reset';
            const seconds = window.reset_at ? window.reset_at - Date.now() / 1000 : window.reset_after_seconds;
            if (seconds > 0) {
                reset.textContent = `Resets in ${Math.floor(seconds / 3600)}h ${Math.floor(seconds % 3600 / 60)}m`;
                if (window.reset_at) reset.textContent += ' (' + new Date(window.reset_at * 1000).toLocaleString([], {hourCycle: 'h23'}) + ')';
                section.appendChild(reset);
            }
            modal.appendChild(section);
        }
        overlay.appendChild(modal);
        overlay.classList.add('open');
        close.focus();
    },

    hideDetails() {
        document.getElementById('quotaModalOverlay').classList.remove('open');
        document.querySelector('#workspaceOpenAIUsage button')?.focus();
    },
};

openAIUsage.configure(window.agentProviders);
setInterval(() => openAIUsage.refresh(), 60000);
