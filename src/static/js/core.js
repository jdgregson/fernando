// --- Utilities ---
function escapeHtml(s) { const d = document.createElement('div'); d.textContent = s; return d.innerHTML; }

// --- Mutate Helix Animation ---
let _helixAnimationId = null;
let _helixStrands = null;

function initMutateHelix() {
    const canvas = document.getElementById('mutateHelix');
    if (!canvas || _helixStrands) return;
    
    const chars = 'X5O!P%@AP[4\\PZX54(P^)7CC)7}$EICAR-STANDARD-ANTIVIRUS-TEST-FILE!$H+H*'.split('');
    const baseRadius = 60;
    const twists = 2.5;
    
    const strandConfigs = [
        { color: '#4da6ff', angleOffset: 0, radiusOffset: 0, size: 16, points: 70 },
        { color: '#4da6ff', angleOffset: 0.15, radiusOffset: -12, size: 13, points: 55 },
        { color: '#4da6ff', angleOffset: -0.1, radiusOffset: 8, size: 14, points: 60 },
        { color: '#4da6ff', angleOffset: 0.25, radiusOffset: -6, size: 12, points: 50 },
        { color: '#4da6ff', angleOffset: -0.2, radiusOffset: 15, size: 11, points: 45 },
        { color: '#4da6ff', angleOffset: 0.08, radiusOffset: -18, size: 15, points: 65 },
        { color: '#4da6ff', angleOffset: 0.3, radiusOffset: 5, size: 12, points: 48 },
        { color: '#4da6ff', angleOffset: -0.15, radiusOffset: -10, size: 13, points: 52 },
        { color: '#b388ff', angleOffset: Math.PI, radiusOffset: 0, size: 16, points: 70 },
        { color: '#b388ff', angleOffset: Math.PI + 0.15, radiusOffset: -12, size: 13, points: 55 },
        { color: '#b388ff', angleOffset: Math.PI - 0.1, radiusOffset: 8, size: 14, points: 60 },
        { color: '#b388ff', angleOffset: Math.PI + 0.25, radiusOffset: -6, size: 12, points: 50 },
        { color: '#b388ff', angleOffset: Math.PI - 0.2, radiusOffset: 15, size: 11, points: 45 },
        { color: '#b388ff', angleOffset: Math.PI + 0.08, radiusOffset: -18, size: 15, points: 65 },
        { color: '#b388ff', angleOffset: Math.PI + 0.3, radiusOffset: 5, size: 12, points: 48 },
        { color: '#b388ff', angleOffset: Math.PI - 0.15, radiusOffset: -10, size: 13, points: 52 },
    ];
    
    _helixStrands = [];
    strandConfigs.forEach(cfg => {
        for (let i = 0; i < cfg.points; i++) {
            const t = i / (cfg.points - 1);
            const baseAngle = t * twists * Math.PI * 2 + cfg.angleOffset;
            const r = baseRadius + cfg.radiusOffset;
            _helixStrands.push({
                char: chars[Math.floor(Math.random() * chars.length)],
                t: t,
                baseAngle: baseAngle,
                r: r,
                color: cfg.color,
                size: cfg.size,
                bounceAmp: 3 + Math.random() * 6,
                bounceSpeed: 0.3 + Math.random() * 0.7,
                bouncePhase: Math.random() * Math.PI * 2
            });
        }
    });
}

function startMutateHelix() {
    const canvas = document.getElementById('mutateHelix');
    if (!canvas) return;
    
    initMutateHelix();
    
    const ctx = canvas.getContext('2d');
    const dpr = window.devicePixelRatio || 1;
    
    function resize() {
        canvas.width = window.innerWidth * dpr;
        canvas.height = window.innerHeight * dpr;
        canvas.style.width = window.innerWidth + 'px';
        canvas.style.height = window.innerHeight + 'px';
        ctx.scale(dpr, dpr);
    }
    resize();
    window._helixResize = resize;
    window.addEventListener('resize', resize);
    
    const baseRadius = 60;
    let rotation = 0;
    let time = 0;
    
    function draw() {
        const width = window.innerWidth;
        const height = window.innerHeight;
        const centerX = width / 2;
        const centerY = height / 2;
        const helixHeight = height * 0.75;
        
        ctx.clearRect(0, 0, width, height);
        
        const sorted = _helixStrands.map(s => {
            const angle = s.baseAngle + rotation;
            const x = Math.sin(angle) * s.r;
            const z = Math.cos(angle) * s.r;
            const bounce = Math.sin(time * s.bounceSpeed + s.bouncePhase) * s.bounceAmp;
            const y = (s.t - 0.5) * helixHeight + bounce;
            return { ...s, x, z, y, angle };
        }).sort((a, b) => a.z - b.z);
        
        ctx.textAlign = 'center';
        ctx.textBaseline = 'middle';
        
        sorted.forEach(s => {
            const depthFade = 0.4 + 0.6 * ((s.z + baseRadius) / (baseRadius * 2));
            ctx.globalAlpha = depthFade;
            ctx.fillStyle = s.color;
            ctx.font = `bold ${s.size}px -apple-system, BlinkMacSystemFont, sans-serif`;
            ctx.fillText(s.char, centerX + s.x, centerY + s.y);
        });
        
        ctx.globalAlpha = 1;
        rotation += 0.015;
        time += 0.03;
        _helixAnimationId = requestAnimationFrame(draw);
    }
    
    draw();
}

function stopMutateHelix() {
    if (_helixAnimationId) {
        cancelAnimationFrame(_helixAnimationId);
        _helixAnimationId = null;
    }
    if (window._helixResize) {
        window.removeEventListener('resize', window._helixResize);
        window._helixResize = null;
    }
    // Clear the canvas to free memory
    const canvas = document.getElementById('mutateHelix');
    if (canvas) {
        const ctx = canvas.getContext('2d');
        ctx.clearRect(0, 0, canvas.width, canvas.height);
    }
}

function showAlert(message) {
    return new Promise(resolve => {
        document.getElementById('alertMessage').textContent = message;
        document.getElementById('alertButtons').innerHTML = '<button onclick="closeAlert()">OK</button>';
        document.getElementById('alertModal').classList.add('open');
        window.alertResolve = resolve;
    });
}

function showConfirm(message) {
    return new Promise(resolve => {
        document.getElementById('alertMessage').textContent = message;
        document.getElementById('alertButtons').innerHTML =
            '<button class="cancel" onclick="closeAlert(false)">Cancel</button><button onclick="closeAlert(true)">OK</button>';
        document.getElementById('alertModal').classList.add('open');
        window.alertResolve = resolve;
    });
}

function closeAlert(result) {
    document.getElementById('alertModal').classList.remove('open');
    if (window.alertResolve) {
        window.alertResolve(result);
        window.alertResolve = null;
    }
}

function showToast(message) {
    const toast = document.createElement('div');
    toast.className = 'toast';
    toast.textContent = message;
    document.body.appendChild(toast);
    setTimeout(() => toast.remove(), 2000);
}

// --- Socket ---
const socket = io({
    autoConnect: false,
    path: window.location.pathname.replace(/\/$/, '') + '/socket.io',
    query: { api_key: window.FERNANDO_API_KEY },
    transports: ['websocket'],
    reconnection: true,
    reconnectionDelay: 1000,
    reconnectionAttempts: 60
});

let csrfToken = null;
let isMutating = false;

document.addEventListener('visibilitychange', () => {
    if (!document.hidden && !socket.connected && !isMutating) {
        fetch('/api/auth_check', { headers: { 'X-API-Key': window.FERNANDO_API_KEY } })
            .then(r => { if (r.status === 401 && !isMutating) window.location.reload(); })
            .catch(() => {});
    }
});

function emitWithCsrf(event, data = {}, ...callbacks) {
    socket.emit(event, { ...data, csrf_token: csrfToken }, ...callbacks);
}

async function refreshWorkingAgentCount() {
    const counter = document.getElementById('workingAgentCount');
    counter.textContent = '?';
    counter.title = 'Number of agents running: unavailable';
    counter.setAttribute('aria-label', counter.title);
    const response = await fetch('/api/agents/working', {
        headers: {'X-API-Key': window.FERNANDO_API_KEY},
        cache: 'no-store',
        signal: AbortSignal.timeout(9000)
    });
    if (!response.ok) throw new Error(`Working agent count: HTTP ${response.status}`);
    const data = await response.json();
    if (!Number.isInteger(data.working_count) || data.working_count < 0) throw new Error('Invalid working agent count');
    counter.textContent = String(data.working_count);
    counter.title = `Number of agents running: ${data.working_count}`;
    counter.setAttribute('aria-label', counter.title);
}

refreshWorkingAgentCount();
setInterval(refreshWorkingAgentCount, 10000);

socket.on('mutating', () => {
    isMutating = true;
    // Clear notes iframe to prevent stale auth alerts during restart
    [...paneController.panes.keys()].forEach(n => {
        const b = document.getElementById('browser' + n);
        if (b) {
            const iframe = b.querySelector('iframe');
            if (iframe && iframe.src && iframe.src.includes('/notes/')) {
                iframe.removeAttribute('src');
                iframe.srcdoc = '<html style="background:#0d2848"></html>';
            }
        }
    });
});

socket.on('web_mutating', data => {
    if (data.phase === 'ready') {
        window.location.reload();
        return;
    }
    const overlay = document.getElementById('mutateOverlay');
    if (data.phase === 'starting') {
        isMutating = true;
        document.getElementById('overlaySpinner').style.display = 'none';
        document.getElementById('mutateHelix').style.display = '';
        document.getElementById('overlayLabel').textContent = 'mutating...';
        startMutateHelix();
        overlay.classList.add('open');
    } else if (data.phase === 'failed') {
        isMutating = false;
        stopMutateHelix();
        document.getElementById('mutateHelix').style.display = 'none';
        document.getElementById('overlayLabel').textContent = 'Web restart failed';
    }
});

socket.on('connected', (data) => {
    csrfToken = data.csrf_token;
    console.log('Connected with CSRF token');
    socket.emit('request_git_status');
    setTimeout(() => onSocketConnected(), 0);
});

socket.on('git_dirty', (data) => {
    const dot = document.getElementById('gitDirtyDot');
    if (dot) dot.style.display = data.dirty ? 'inline' : 'none';
});

socket.on('disconnect', () => {
    console.log('Socket disconnected');
    clearTimeout(window._mutateTimer);
    window._mutateTimer = setTimeout(() => {
        if (socket.connected) return;
        const overlay = document.getElementById('mutateOverlay');
        const spinner = document.getElementById('overlaySpinner');
        const helix = document.getElementById('mutateHelix');
        const label = document.getElementById('overlayLabel');
        if (isMutating) {
            spinner.style.display = 'none';
            helix.style.display = '';
            startMutateHelix();
            label.textContent = 'mutating...';
            window._mutatePoll = setInterval(() => {
                fetch('/', { method: 'HEAD' }).then(r => {
                    if (r.ok) {
                        clearInterval(window._mutatePoll);
                        stopMutateHelix();
                        window.location.reload();
                    }
                }).catch(() => {});
            }, 1500);
        } else {
            spinner.style.display = '';
            helix.style.display = 'none';
            label.textContent = 'connecting...';
        }
        overlay.classList.add('open');
    }, 5000);
});

socket.io.on('reconnect', () => {
    console.log('Socket reconnected');
    clearTimeout(window._mutateTimer);
    clearInterval(window._mutatePoll);
    stopMutateHelix();
    if (isMutating) {
        window.location.reload();
        return;
    }
    document.getElementById('mutateOverlay').classList.remove('open');
});

function openSettings() {
    document.getElementById('settingsModal').classList.add('open');
    loadSettings();
    loadContextSettings();
    loadAuthConfig();
    setTimeout(initSettingsTabsOverflow, 0);
}
function closeSettings() { document.getElementById('settingsModal').classList.remove('open'); }

function updateTabsOverflow(tabsEl) {
    const wrapper = tabsEl.parentElement;
    const hasOverflow = tabsEl.scrollWidth > tabsEl.clientWidth;
    const scrolledStart = tabsEl.scrollLeft <= 5;
    const scrolledEnd = tabsEl.scrollLeft + tabsEl.clientWidth >= tabsEl.scrollWidth - 5;
    wrapper.classList.toggle('has-overflow', hasOverflow);
    wrapper.classList.toggle('scrolled-start', scrolledStart);
    wrapper.classList.toggle('scrolled-end', scrolledEnd);
}

function initSettingsTabsOverflow() {
    const tabs = document.querySelector('#settingsModal .sa-panel-tabs');
    if (tabs) updateTabsOverflow(tabs);
}

// Update tabs overflow on window resize
window.addEventListener('resize', function() {
    const modal = document.getElementById('settingsModal');
    if (modal && modal.classList.contains('open')) {
        initSettingsTabsOverflow();
    }
    if (document.getElementById('healthModal').classList.contains('open')) {
        updateTabsOverflow(document.getElementById('healthLogTabs'));
    }
});

function switchSettingsTab(tab, btn) {
    document.querySelectorAll('#settingsModal .sa-tab').forEach(t => t.classList.remove('active'));
    document.querySelectorAll('.settings-tab-content').forEach(c => c.classList.remove('active'));
    btn.classList.add('active');
    document.getElementById('settingsTab' + tab.charAt(0).toUpperCase() + tab.slice(1)).classList.add('active');
    if (tab === 'repositories') loadRepositories().catch(error => {
        document.getElementById('repositoryMessage').textContent = error.message;
    });
}


function loadProviderModels(data) {
    document.querySelectorAll('[data-provider-model]').forEach(select => {
        const toggle = document.querySelector('[data-provider-enabled="' + CSS.escape(select.dataset.providerModel) + '"]');
        const enabled = !toggle.dataset.setting || data[toggle.dataset.setting] === true;
        select.disabled = !enabled;
        if (!enabled) {
            select.replaceChildren(new Option('Disabled', ''));
            return;
        }
        fetch('/api/providers/' + encodeURIComponent(select.dataset.providerModel) + '/models',
            {headers: {'X-API-Key': window.FERNANDO_API_KEY}})
            .then(response => {
                if (!response.ok) throw new Error('Model discovery failed');
                return response.json();
            })
            .then(result => {
                if (select.disabled) return;
                select.replaceChildren(...result.models.map(model => new Option(model.name, model.id)));
                if (data[select.dataset.setting]) select.value = data[select.dataset.setting];
            })
            .catch(() => {
                if (!select.disabled) select.replaceChildren(new Option('Not available', ''));
            });
    });
}

function loadSettings() {
    fetch('/api/settings', {headers: {'X-API-Key': window.FERNANDO_API_KEY}})
        .then(r => r.json())
        .then(data => {
            applyProviderSettings(data);
            loadProviderModels(data);
            document.querySelectorAll('[data-provider-enabled]').forEach(input => {
                input.checked = !input.dataset.setting || data[input.dataset.setting] === true;
            });
            const effortSel = document.getElementById('settingsEffort');
            document.getElementById('settingsFileView').value = data.file_browser_view;
            document.getElementById('settingsFileHidden').checked = data.file_browser_hidden === true;
            if (effortSel) effortSel.value = data.default_effort || 'max';
            const idleTimeoutSel = document.getElementById('settingsIdleTimeout');
            if (idleTimeoutSel) idleTimeoutSel.value = String(data.idle_session_timeout ?? 300);
            // Load subagent settings
            const subagentsCanSpawn = document.getElementById('settingsSubagentsCanSpawn');
            if (subagentsCanSpawn) subagentsCanSpawn.checked = data.subagents_can_spawn === true;
            const autoArchiveChats = document.getElementById('settingsAutoArchiveChats');
            if (autoArchiveChats) autoArchiveChats.checked = data.auto_archive_sleeping_chats === true;
            document.querySelectorAll('[data-cleanup-setting]').forEach(input => {
                input.checked = data[input.dataset.cleanupSetting] === true;
            });
            // Load health thresholds
            document.getElementById('healthMemWarning').value = data.health_memory_warning ?? 65;
            document.getElementById('healthMemCritical').value = data.health_memory_critical ?? 80;
            document.getElementById('healthDiskWarning').value = data.health_disk_warning ?? 65;
            document.getElementById('healthDiskCritical').value = data.health_disk_critical ?? 80;
            document.getElementById('healthCpuWarning').value = data.health_cpu_warning ?? 65;
            document.getElementById('healthCpuCritical').value = data.health_cpu_critical ?? 80;
            document.getElementById('healthLoadWarning').value = data.health_load_warning ?? 1.5;
            document.getElementById('healthLoadCritical').value = data.health_load_critical ?? 2.0;
            document.getElementById('healthDefenderEnabled').checked = data.health_defender_enabled === true;
            renderDefenderTargets(data);
            // Store thresholds globally for getHealthClass
            window.healthThresholds = {
                memory: { warning: data.health_memory_warning ?? 65, critical: data.health_memory_critical ?? 80 },
                disk: { warning: data.health_disk_warning ?? 65, critical: data.health_disk_critical ?? 80 },
                cpu: { warning: data.health_cpu_warning ?? 65, critical: data.health_cpu_critical ?? 80 },
                load: { warning: data.health_load_warning ?? 1.5, critical: data.health_load_critical ?? 2.0 }
            };
        }).catch(() => {});
}

function renderDefenderTargets(data) {
    const container = document.getElementById('healthDefenderTargets');
    container.hidden = data.health_defender_enabled !== true;
    container.replaceChildren();
    const fields = [
        ['Real-time protection', 'realTimeProtectionEnabled', [[true, 'Enabled'], [false, 'Disabled']]],
        ['Behavior monitoring', 'behaviorMonitoring', [['enabled', 'Enabled'], ['disabled', 'Disabled'], ['default', 'Default']]],
        ['Network protection', 'networkProtectionStatus', [['started', 'Enabled'], ['stopped', 'Disabled']]],
        ['Network enforcement', 'networkProtectionEnforcementLevel', [['block', 'Block'], ['audit', 'Audit'], ['disabled', 'Disabled']]],
        ['Cloud protection', 'cloudEnabled', [[true, 'Enabled'], [false, 'Disabled']]],
        ['Tamper protection', 'tamperProtectionEnforcementLevel', [['disabled', 'Disabled'], ['audit', 'Audit'], ['block', 'Block']]]
    ];
    for (const [label, field, options] of fields) {
        const key = 'health_defender_target_' + field;
        const row = document.createElement('div');
        row.className = 'settings-row';
        const title = document.createElement('label');
        title.className = 'settings-label';
        title.htmlFor = key;
        title.textContent = label + ' target';
        const input = document.createElement('select');
        input.id = key;
        input.className = 'settings-input';
        const saved = data[key] ?? null;
        const matched = options.find(([value, text]) => value === saved || (typeof saved === 'string' && (String(value).toLowerCase() === saved.trim().toLowerCase() || text.toLowerCase() === saved.trim().toLowerCase())));
        if (matched) data[key] = matched[0];
        if (saved !== null && !matched && field !== 'networkProtectionStatus') options.push([saved, String(saved)]);
        if (saved !== null && !matched && field === 'networkProtectionStatus') {
            const option = document.createElement('option');
            option.value = JSON.stringify(saved);
            option.textContent = 'Choose target';
            option.disabled = true;
            input.appendChild(option);
        }
        for (const [value, text] of [[null, 'Don’t check'], ...options]) {
            const option = document.createElement('option');
            option.value = JSON.stringify(value);
            option.textContent = text;
            input.appendChild(option);
        }
        input.value = JSON.stringify(data[key] ?? null);
        input.onchange = () => {
            const previous = data[key] ?? null;
            const value = JSON.parse(input.value);
            input.disabled = true;
            fetch('/api/settings', {
                method: 'POST',
                headers: {'Content-Type': 'application/json', 'X-API-Key': window.FERNANDO_API_KEY},
                body: JSON.stringify({key, value})
            }).then(response => {
                if (!response.ok) throw new Error('Failed to save Defender target');
                data[key] = value;
                fetchHealth();
            }).catch(error => {
                input.value = JSON.stringify(previous);
                showAlert(error.message);
            }).finally(() => { input.disabled = false; });
        };
        row.append(title, input);
        container.appendChild(row);
    }
}

function saveDefenderIntegration(input) {
    input.disabled = true;
    fetch('/api/settings', {
        method: 'POST',
        headers: {'Content-Type': 'application/json', 'X-API-Key': window.FERNANDO_API_KEY},
        body: JSON.stringify({key: 'health_defender_enabled', value: input.checked})
    }).then(response => {
        if (!response.ok) throw new Error('Failed to save Defender integration setting');
        document.getElementById('healthDefenderTargets').hidden = !input.checked;
        fetchHealth();
    }).catch(error => {
        input.checked = !input.checked;
        showAlert(error.message);
    }).finally(() => { input.disabled = false; });
}

function saveProviderValue(key, value) {
    fetch('/api/settings', {
        method: 'POST',
        headers: {'Content-Type': 'application/json', 'X-API-Key': window.FERNANDO_API_KEY},
        body: JSON.stringify({key, value})
    }).then(response => {
        if (!response.ok) return response.json().then(result => { throw new Error(result.error || 'Failed to save provider setting'); });
        emitWithCsrf('get_sessions');
        loadSettings();
    }).catch(error => { showAlert(error.message); loadSettings(); });
}

function setProviderEnabled(input) {
    document.getElementById('provider-model-' + input.dataset.providerEnabled).disabled = !input.checked;
    saveProviderValue(input.dataset.setting, input.checked);
}

function applyProviderSettings(data) {
    window.agentProviders = data.providers;
    window.defaultAgentProvider = data.default_backend;
    const defaultSelect = document.getElementById('defaultAgentProvider');
    defaultSelect.replaceChildren(...data.providers.filter(provider => provider.enabled).map(provider => new Option(provider.name, provider.id)));
    defaultSelect.value = data.default_backend || '';
    openAIUsage.configure(data.providers);
    for (const provider of data.providers) {
        const status = document.querySelector('[data-provider-status="' + CSS.escape(provider.id) + '"]');
        if (status) status.textContent = provider.installed ? 'Installed' : 'Not installed. Run python3 scripts/configure-providers.py';
        const tile = document.querySelector('[data-provider="' + CSS.escape(provider.id) + '"]');
        if (!tile) continue;
        tile.querySelector('.session-card-desc').textContent = `Graphical chat UI (${provider.model})`;
        tile.style.display = provider.enabled && provider.installed ? '' : 'none';
    }
}

function saveDefaultEffort(value) {
    fetch('/api/settings', {
        method: 'POST',
        headers: {'Content-Type': 'application/json', 'X-API-Key': window.FERNANDO_API_KEY},
        body: JSON.stringify({key: 'default_effort', value})
    }).catch(() => {});
}

function saveIdleTimeout(value) {
    fetch('/api/settings', {
        method: 'POST',
        headers: {'Content-Type': 'application/json', 'X-API-Key': window.FERNANDO_API_KEY},
        body: JSON.stringify({key: 'idle_session_timeout', value: parseInt(value, 10)})
    }).catch(() => {});
}

function saveFileBrowserSetting(key, value) {
    fetch('/api/settings', {
        method: 'POST',
        headers: {'Content-Type': 'application/json', 'X-API-Key': window.FERNANDO_API_KEY},
        body: JSON.stringify({key, value}),
    }).then(response => {
        if (!response.ok) throw new Error('Could not save file browser settings');
    }).catch(error => showAlert(error.message));
}

async function saveCleanupSetting(input) {
    const value = input.checked;
    input.disabled = true;
    try {
        const response = await fetch('/api/settings', {
            method: 'POST',
            headers: {'Content-Type': 'application/json', 'X-API-Key': window.FERNANDO_API_KEY},
            body: JSON.stringify({key: input.dataset.cleanupSetting, value})
        });
        if (!response.ok) throw new Error('Could not save disk cleanup setting');
    } catch (error) {
        input.checked = !value;
        showAlert(error.message);
    } finally {
        input.disabled = false;
    }
}

function saveBoolSetting(key, value) {
    fetch('/api/settings', {
        method: 'POST',
        headers: {'Content-Type': 'application/json', 'X-API-Key': window.FERNANDO_API_KEY},
        body: JSON.stringify({key, value: !!value})
    }).catch(() => {});
}

function saveHealthThreshold(key, value) {
    const numValue = key.includes('load') ? parseFloat(value) : parseInt(value, 10);
    fetch('/api/settings', {
        method: 'POST',
        headers: {'Content-Type': 'application/json', 'X-API-Key': window.FERNANDO_API_KEY},
        body: JSON.stringify({key, value: numValue})
    }).then(() => {
        if (!window.healthThresholds) window.healthThresholds = {};
        const metric = key.replace('health_', '').replace('_warning', '').replace('_critical', '');
        const level = key.includes('warning') ? 'warning' : 'critical';
        if (!window.healthThresholds[metric]) window.healthThresholds[metric] = {};
        window.healthThresholds[metric][level] = numValue;
    }).catch(() => {});
}

function loadAuthConfig() {
    fetch('/api/authorization/config', {headers: {'X-API-Key': window.FERNANDO_API_KEY}})
        .then(r => r.json())
        .then(config => {
            const container = document.getElementById('authConfigArea');
            const auths = config.authorizations || {};
            const names = Object.keys(auths);
            let html = '';
            for (const name of names) {
                const a = auths[name];
                const safeName = escapeHtml(name);
                const jsName = name.replace(/\\/g, '\\\\').replace(/'/g, "\\'");
                const safeDesc = escapeHtml(a.description || '');
                const safeMatch = escapeHtml(a.match_command || '');
                html += `<div class="auth-card" data-auth-card="${safeName}">
                    <div class="auth-card-header">
                        <div class="auth-card-name">${safeName}</div>
                        <button class="icon-btn" onclick="removeAuth('${jsName}')" title="Remove"><svg width="10" height="10" viewBox="0 0 10 10" fill="none" stroke="currentColor" stroke-width="1.5" stroke-linecap="round"><line x1="1" y1="1" x2="9" y2="9"/><line x1="9" y1="1" x2="1" y2="9"/></svg></button>
                    </div>
                    <div class="auth-card-row">
                        <label class="auth-card-label">Description</label>
                        <input type="text" class="auth-card-input" data-auth="${safeName}" data-field="description" value="${safeDesc}" onchange="saveAuthConfig()">
                    </div>
                    <div class="auth-card-row">
                        <label class="auth-card-label">Match command</label>
                        <input type="text" class="auth-card-input" data-auth="${safeName}" data-field="match_command" value="${safeMatch}" onchange="saveAuthConfig()">
                    </div>
                    <div class="auth-card-row">
                        <label class="auth-card-label">Timeout (sec)</label>
                        <input type="number" class="auth-card-input" data-auth="${safeName}" data-field="timeout_seconds" value="${a.timeout_seconds || 300}" onchange="saveAuthConfig()">
                    </div>
                    <div class="auth-card-checkbox-row">
                        <input type="checkbox" data-auth="${safeName}" data-field="expire_on_use" ${a.expire_on_use ? 'checked' : ''} onchange="saveAuthConfig()">
                        <label class="auth-card-label" style="min-width:auto;">Single-use (expire after first use)</label>
                    </div>
                </div>`;
            }
            html += `<div class="auth-add-row">
                <input type="text" id="newAuthName" placeholder="New authorization name" class="auth-card-input" style="flex:1;">
                <button class="auth-add-btn" onclick="addAuth()">Add</button>
            </div>`;
            container.innerHTML = html;
        })
        .catch(() => {
            document.getElementById('authConfigArea').textContent = 'Failed to load auth config.';
        });
}

function removeAuth(name) {
    const safeName = CSS.escape(name);
    const el = document.querySelector(`[data-auth-card="${safeName}"]`);
    if (el) el.remove();
    saveAuthConfig();
}

function addAuth() {
    const nameInput = document.getElementById('newAuthName');
    const name = nameInput.value.trim();
    if (!name) return;
    nameInput.value = '';
    const safeName = escapeHtml(name);
    const jsName = name.replace(/\\/g, '\\\\').replace(/'/g, "\\'");
    const container = document.getElementById('authConfigArea');
    const addRow = container.querySelector('.auth-add-row');
    const newItem = document.createElement('div');
    newItem.className = 'auth-card';
    newItem.setAttribute('data-auth-card', name);
    newItem.innerHTML = `
        <div class="auth-card-header">
            <div class="auth-card-name">${safeName}</div>
            <button class="icon-btn" onclick="removeAuth('${jsName}')" title="Remove"><svg width="10" height="10" viewBox="0 0 10 10" fill="none" stroke="currentColor" stroke-width="1.5" stroke-linecap="round"><line x1="1" y1="1" x2="9" y2="9"/><line x1="9" y1="1" x2="1" y2="9"/></svg></button>
        </div>
        <div class="auth-card-row">
            <label class="auth-card-label">Description</label>
            <input type="text" class="auth-card-input" data-auth="${safeName}" data-field="description" value="" onchange="saveAuthConfig()">
        </div>
        <div class="auth-card-row">
            <label class="auth-card-label">Match command</label>
            <input type="text" class="auth-card-input" data-auth="${safeName}" data-field="match_command" value="" onchange="saveAuthConfig()">
        </div>
        <div class="auth-card-row">
            <label class="auth-card-label">Timeout (sec)</label>
            <input type="number" class="auth-card-input" data-auth="${safeName}" data-field="timeout_seconds" value="300" onchange="saveAuthConfig()">
        </div>
        <div class="auth-card-checkbox-row">
            <input type="checkbox" data-auth="${safeName}" data-field="expire_on_use" checked onchange="saveAuthConfig()">
            <label class="auth-card-label" style="min-width:auto;">Single-use (expire after first use)</label>
        </div>
    `;
    container.insertBefore(newItem, addRow);
    saveAuthConfig();
}

function saveAuthConfig() {
    const auths = {};
    const items = document.querySelectorAll('#authConfigArea .auth-card');
    items.forEach(item => {
        const inputs = item.querySelectorAll('[data-auth]');
        if (!inputs.length) return;
        const name = inputs[0].dataset.auth;
        auths[name] = {};
        inputs.forEach(inp => {
            const field = inp.dataset.field;
            if (inp.type === 'checkbox') auths[name][field] = inp.checked;
            else if (inp.type === 'number') auths[name][field] = parseInt(inp.value) || 0;
            else auths[name][field] = inp.value;
        });
    });
    fetch('/api/authorization/config', {
        method: 'POST',
        headers: {'Content-Type': 'application/json', 'X-API-Key': window.FERNANDO_API_KEY},
        body: JSON.stringify({authorizations: auths}),
    }).catch(() => {});
}

// --- Health Monitoring ---
let healthModalOpen = false;
let healthPollInterval = null;
CopyControls.observe(document.getElementById('healthModal'));

function openHealthModal() {
    document.getElementById('healthModal').classList.add('open');
    healthModalOpen = true;
    fetchHealth();
    activateHealthLog();
    if (!healthPollInterval) {
        healthPollInterval = setInterval(fetchHealth, 5000);
    }
}

function closeHealthModal() {
    document.getElementById('healthModal').classList.remove('open');
    healthModalOpen = false;
    stopHealthLog();
}

function fetchHealth() {
    fetch('/api/health', {headers: {'X-API-Key': window.FERNANDO_API_KEY}})
        .then(r => {
            if (r.status === 401) {
                if (!isMutating) window.location.reload();
                return;
            }
            return r.json();
        })
        .then(data => {
            if (!data) return;
            updateHealthIndicator(data);
            if (healthModalOpen) {
                updateHealthModal(data);
            }
        })
        .catch(err => {
            console.error('Health fetch error:', err);
        });
}

function updateHealthIndicator(data) {
    const dot = document.getElementById('healthDot');
    if (!dot) return;
    dot.classList.remove('unhealthy', 'warning');
    if (data.status === 'unhealthy') {
        dot.classList.add('unhealthy');
        dot.title = 'System unhealthy: ' + (data.reasons || []).join(', ');
    } else if (data.status === 'warning') {
        dot.classList.add('warning');
        dot.title = 'System warning';
    } else {
        dot.title = 'System healthy';
    }
}

const healthLogSources = [['flask', 'Flask'], ['errors', 'Errors'], ['nginx-access', 'nginx access'], ['nginx-error', 'nginx errors'], ['restart', 'Restart'], ['jupyter', 'Jupyter'], ['journal', 'Service'], ['docker', 'Docker']];
const healthLogStates = new Map();
const healthLogTargets = new Map();
let healthLogSource = 'flask';
let healthLogTarget = '';
let healthLogController = null;
let healthLogTimer = null;
let healthLogGeneration = 0;

for (const [source, label] of healthLogSources) {
    const button = document.createElement('button');
    button.type = 'button';
    button.role = 'tab';
    button.className = 'sa-tab' + (source === healthLogSource ? ' active' : '');
    button.textContent = label;
    button.dataset.source = source;
    button.setAttribute('aria-selected', String(source === healthLogSource));
    button.onclick = () => {
        saveHealthLogPosition();
        healthLogSource = source;
        healthLogTarget = healthLogTargets.get(source) || '';
        activateHealthLog();
    };
    document.getElementById('healthLogTabs').appendChild(button);
}

function healthLogState() {
    const key = healthLogSource + ':' + healthLogTarget;
    if (!healthLogStates.has(key)) healthLogStates.set(key, {records: null, text: null, top: 0, left: 0, following: true});
    return healthLogStates.get(key);
}

function saveHealthLogPosition() {
    const viewport = document.getElementById('healthLogs').parentElement;
    const state = healthLogState();
    state.top = viewport.scrollTop;
    state.left = viewport.scrollLeft;
    state.following = viewport.scrollHeight - viewport.clientHeight - viewport.scrollTop <= 2;
}

function stopHealthLog() {
    saveHealthLogPosition();
    healthLogGeneration++;
    clearTimeout(healthLogTimer);
    healthLogController?.abort();
}

async function healthLogRequest(params, signal) {
    const response = await fetch('/api/health/logs?' + new URLSearchParams(params), {headers: {'X-API-Key': window.FERNANDO_API_KEY}, signal, cache: 'no-store'});
    const data = await response.json();
    if (!response.ok) throw new Error(data.error || 'Unable to read logs');
    return data;
}

async function activateHealthLog() {
    clearTimeout(healthLogTimer);
    healthLogController?.abort();
    const generation = ++healthLogGeneration;
    healthLogController = new AbortController();
    const signal = healthLogController.signal;
    document.getElementById('healthLogs').parentElement.onscroll = () => {
        saveHealthLogPosition();
        if (healthLogSource === 'flask') loadOlderHealthLogs(generation, signal);
    };
    const status = document.getElementById('healthLogStatus');
    status.textContent = 'Loading…';
    document.getElementById('healthLogs').textContent = '';
    document.querySelectorAll('#healthLogTabs button').forEach(button => {
        const active = button.dataset.source === healthLogSource;
        button.setAttribute('aria-selected', String(active));
        button.classList.toggle('active', active);
    });
    updateTabsOverflow(document.getElementById('healthLogTabs'));
    const multiple = healthLogSource === 'docker';
    document.getElementById('healthLogTargetLabel').hidden = !multiple;
    try {
        if (multiple) {
            const data = await healthLogRequest({source: healthLogSource, list: '1'}, signal);
            if (generation !== healthLogGeneration || !healthModalOpen) return;
            const select = document.getElementById('healthLogTarget');
            select.replaceChildren(...data.sources.map(item => new Option(item.label, item.id)));
            if (!data.sources.some(item => item.id === healthLogTarget)) healthLogTarget = data.sources[0]?.id || '';
            select.value = healthLogTarget;
            healthLogTargets.set(healthLogSource, healthLogTarget);
            if (!healthLogTarget) {
                document.getElementById('healthLogs').textContent = '';
                status.textContent = 'No log sources available';
                return;
            }
        }
        const state = healthLogState();
        const element = document.getElementById('healthLogs');
        if (state.records) renderHealthLogs(element, state.records);
        else element.textContent = '';
        element.parentElement.scrollTop = state.following ? element.parentElement.scrollHeight : state.top;
        element.parentElement.scrollLeft = state.left;
        await pollHealthLog(generation, signal);
    } catch (error) {
        if (error.name !== 'AbortError' && generation === healthLogGeneration) status.textContent = error.message;
    }
}

function selectHealthLogTarget() {
    saveHealthLogPosition();
    healthLogTarget = document.getElementById('healthLogTarget').value;
    healthLogTargets.set(healthLogSource, healthLogTarget);
    activateHealthLog();
}

async function pollHealthLog(generation, signal) {
    if (!healthModalOpen || generation !== healthLogGeneration) return;
    const element = document.getElementById('healthLogs');
    const status = document.getElementById('healthLogStatus');
    const selection = window.getSelection();
    saveHealthLogPosition();
    const state = healthLogState();
    try {
        if (state.records && (!state.following || (selection && !selection.isCollapsed && selection.containsNode(element, true)))) {
            status.textContent = 'Paused while reading. Scroll to the bottom to follow.';
        } else {
            const params = {source: healthLogSource, target: healthLogTarget};
            if (healthLogSource === 'flask' && state.after) params.after = state.after;
            const data = await healthLogRequest(params, signal);
            if (!healthModalOpen || generation !== healthLogGeneration) return;
            saveHealthLogPosition();
            const currentSelection = window.getSelection();
            if (!state.following || (currentSelection && !currentSelection.isCollapsed && currentSelection.containsNode(element, true))) return;
            if (healthLogSource === 'flask') {
                if (state.after && !data.reset) data.records = state.records.concat(data.records);
                else {
                    state.before = data.before;
                    state.hasMore = data.has_more;
                }
                state.after = data.after;
            }
            const text = JSON.stringify(data.records);
            if (state.text !== text) {
                renderHealthLogs(element, data.records);
                state.records = data.records;
                state.text = text;
                element.parentElement.scrollTop = element.parentElement.scrollHeight;
            }
            status.textContent = healthLogSource === 'errors' ? 'Fernando backend errors · Latest 20 errors with preceding context and tracebacks' : data.records.length ? 'Following live logs' : 'No recent logs';
        }
    } catch (error) {
        if (error.name !== 'AbortError' && generation === healthLogGeneration) status.textContent = error.message;
    } finally {
        if (healthModalOpen && generation === healthLogGeneration) healthLogTimer = setTimeout(() => pollHealthLog(generation, signal), 5000);
    }
}

async function loadOlderHealthLogs(generation, signal) {
    const element = document.getElementById('healthLogs');
    const viewport = element.parentElement;
    const state = healthLogState();
    if (!healthModalOpen || generation !== healthLogGeneration || viewport.scrollTop > 80 || !state.hasMore || state.loadingOlder) return;
    state.loadingOlder = true;
    const status = document.getElementById('healthLogStatus');
    status.textContent = 'Loading older logs…';
    try {
        const data = await healthLogRequest({source: 'flask', before: state.before}, signal);
        if (!healthModalOpen || generation !== healthLogGeneration) return;
        if (data.reset) {
            state.hasMore = false;
            state.after = null;
            status.textContent = 'Log was replaced or truncated. Scroll to the bottom to load the current log.';
            return;
        }
        const height = viewport.scrollHeight;
        const top = viewport.scrollTop;
        state.records = data.records.concat(state.records);
        state.text = JSON.stringify(state.records);
        state.before = data.before;
        state.hasMore = data.has_more;
        renderHealthLogs(element, state.records);
        viewport.scrollTop = top + viewport.scrollHeight - height;
        saveHealthLogPosition();
        status.textContent = state.hasMore ? 'Scroll up to load older logs' : 'Beginning of log';
    } catch (error) {
        if (error.name !== 'AbortError' && generation === healthLogGeneration) status.textContent = error.message;
    } finally {
        state.loadingOlder = false;
    }
}

function highlightHealthLogText(element, text) {
    const tokens = /(?<timestamp>\b\d{4}[-/]\d{2}[-/]\d{2}[T ]\d{2}:\d{2}:\d{2}(?:[.,]\d+)?(?:Z|[+-]\d{2}:?\d{2})?|\b\d{2}\/[A-Za-z]{3}\/\d{4}:\d{2}:\d{2}:\d{2} [+-]\d{4})|(?<level>\b(?:DEBUG|TRACE|INFO|NOTICE|WARN(?:ING)?|ERROR|ERR|CRITICAL|FATAL|ALERT|EMERG|FAILED|FAILURE)\b)|(?<status>(?<=\" )[1-5]\d{2}\b)|(?<method>\b(?:GET|POST|PUT|PATCH|DELETE|HEAD|OPTIONS|CONNECT)\b)|(?<url>https?:\/\/[^\s\"<>]+)|(?<address>\b(?:\d{1,3}\.){3}\d{1,3}(?::\d+)?\b)/gi;
    let offset = 0;
    for (const match of text.matchAll(tokens)) {
        element.appendChild(document.createTextNode(text.slice(offset, match.index)));
        const token = document.createElement('span');
        const kind = Object.keys(match.groups).find(key => match.groups[key] !== undefined);
        let style = kind;
        if (kind === 'level') {
            const value = match[0].toUpperCase();
            style = /^(ERROR|ERR|CRITICAL|FATAL|ALERT|EMERG|FAILED|FAILURE)$/.test(value) ? 'error' : /^(WARN|WARNING)$/.test(value) ? 'warning' : /^(DEBUG|TRACE)$/.test(value) ? 'timestamp' : 'success';
        } else if (kind === 'status') {
            style = Number(match[0]) >= 500 ? 'error' : Number(match[0]) >= 400 ? 'warning' : 'success';
        }
        token.className = 'health-token-' + style;
        token.textContent = match[0];
        element.appendChild(token);
        offset = match.index + match[0].length;
    }
    element.appendChild(document.createTextNode(text.slice(offset)));
}

function appendHealthLogText(element, text) {
    const colors = ['#282c34', '#e06c75', '#98c379', '#e5c07b', '#61afef', '#c678dd', '#56b6c2', '#abb2bf', '#5c6370', '#ff6b6b', '#b5e890', '#ffe08a', '#82c7ff', '#e2a0ff', '#7cdae5', '#ffffff'];
    let color = '';
    let background = '';
    let bold = false;
    let underline = false;
    const append = value => {
        if (!value) return;
        const span = document.createElement('span');
        if (color || background || bold || underline) span.textContent = value;
        else highlightHealthLogText(span, value);
        if (color) span.style.color = color;
        if (background) span.style.backgroundColor = background;
        if (bold) span.style.fontWeight = 'bold';
        if (underline) span.style.textDecoration = 'underline';
        element.appendChild(span);
    };
    let offset = 0;
    for (const match of text.matchAll(/\x1b\[([0-9;]*)m/g)) {
        append(text.slice(offset, match.index));
        const codes = match[1].split(';').map(Number);
        for (let index = 0; index < codes.length; index++) {
            const code = codes[index];
            if (code === 0) {
                color = '';
                background = '';
                bold = false;
                underline = false;
            } else if (code === 1) bold = true;
            else if (code === 22) bold = false;
            else if (code === 4) underline = true;
            else if (code === 24) underline = false;
            else if (code === 39) color = '';
            else if (code === 49) background = '';
            else if (code >= 30 && code <= 37) color = colors[code - 30];
            else if (code >= 90 && code <= 97) color = colors[code - 90 + 8];
            else if (code >= 40 && code <= 47) background = colors[code - 40];
            else if (code >= 100 && code <= 107) background = colors[code - 100 + 8];
            else if (code === 38 || code === 48) {
                const mode = codes[++index];
                let extended = '';
                if (mode === 2) {
                    const rgb = codes.slice(index + 1, index + 4);
                    index += 3;
                    if (rgb.length === 3 && rgb.every(value => value >= 0 && value <= 255)) extended = `rgb(${rgb.join(',')})`;
                } else if (mode === 5) {
                    const value = codes[++index];
                    if (value >= 0 && value < 16) extended = colors[value];
                    else if (value >= 16 && value < 232) {
                        const levels = [0, 95, 135, 175, 215, 255];
                        const cube = value - 16;
                        extended = `rgb(${levels[Math.floor(cube / 36)]},${levels[Math.floor(cube / 6) % 6]},${levels[cube % 6]})`;
                    } else if (value >= 232 && value <= 255) {
                        const gray = 8 + (value - 232) * 10;
                        extended = `rgb(${gray},${gray},${gray})`;
                    }
                } else index = codes.length;
                if (extended && code === 38) color = extended;
                if (extended && code === 48) background = extended;
            }
        }
        offset = match.index + match[0].length;
    }
    append(text.slice(offset));
}

function renderHealthLogs(element, records) {
    const fragment = document.createDocumentFragment();
    records.forEach((record, index) => {
        if (index) fragment.appendChild(document.createTextNode('\n'));
        if (!record.level) {
            appendHealthLogText(fragment, record.text);
            return;
        }
        const line = document.createElement('span');
        line.className = 'health-log-' + record.level.toLowerCase();
        for (const field of ['timestamp', 'logger', 'level', 'message']) {
            if (field !== 'timestamp') line.appendChild(document.createTextNode(' '));
            const span = document.createElement('span');
            span.className = 'health-log-' + field;
            appendHealthLogText(span, record[field]);
            line.appendChild(span);
        }
        fragment.appendChild(line);
    });
    element.replaceChildren(fragment);
}

const defenderLayoutObserver = new ResizeObserver(() => {
    const tables = document.getElementById('healthDefenderDetails');
    const stacked = getComputedStyle(tables).getPropertyValue('--defender-tables-stacked').trim() === '1';
    document.getElementById('healthOverview').classList.toggle('defender-stacked', stacked);
});
defenderLayoutObserver.observe(document.getElementById('healthDefender'));

function updateDefenderHealth(defender) {
    document.getElementById('healthOverview').classList.toggle('with-defender', Boolean(defender));
    document.getElementById('healthDefender').hidden = !defender;
    if (!defender) return;
    const report = defender.report;
    const status = document.getElementById('healthDefenderStatus');
    const mismatches = defender.mismatches || [];
    const healthy = report?.healthy && mismatches.length === 0;
    status.textContent = defender.error ? 'Unavailable' : healthy ? 'Healthy' : 'Unhealthy';
    status.className = defender.error ? 'warning' : healthy ? 'healthy' : 'critical';
    const issues = document.getElementById('healthDefenderIssues');
    const targetText = value => value === null ? 'Unavailable' : typeof value === 'boolean' ? (value ? 'Enabled' : 'Disabled') : String(value);
    const issueTexts = [
        ...(defender.error ? [defender.error] : report?.healthIssues || []),
        ...mismatches.map(mismatch => `${mismatch.label}: expected ${targetText(mismatch.expected)}, got ${targetText(mismatch.actual)}`)
    ];
    issueTexts.forEach((value, index) => {
        const item = issues.children[index] || issues.appendChild(document.createElement('li'));
        if (item.textContent !== value) item.textContent = value;
    });
    while (issues.children.length > issueTexts.length) {
        issues.lastElementChild.remove();
    }
    const details = document.getElementById('healthDefenderDetails');
    details.hidden = !report;
    const groups = [
        ['Protection', [
        ['Real-time protection', 'realTimeProtectionEnabled'],
        ['Behavior monitoring', 'behaviorMonitoring'],
        ['Network protection', 'networkProtectionStatus'],
        ['Network enforcement', 'networkProtectionEnforcementLevel'],
        ['Cloud protection', 'cloudEnabled'],
        ['Tamper protection', 'tamperProtectionEnforcementLevel'],
        ]],
        ['Definitions', [
        ['Status', 'definitionsStatus'],
        ['Version', 'definitionsVersion'],
        ['Age', 'definitionsUpdatedMinutesAgo'],
        ]],
        ['Product', [
        ['Licensed', 'licensed'],
        ['App version', 'appVersion'],
        ['Release ring', 'releaseRing']
        ]]
    ];
    const labels = {
        upToDate: 'Up to date', enabled: 'Enabled', disabled: 'Disabled',
        block: 'Block', audit: 'Audit',
        enablement_failed_due_to_edr_capabilities: 'Enablement failed: EDR capabilities'
    };
    if (report) for (const [heading, fields] of groups) {
        let table = details.querySelector(`[aria-label="${heading}"]`);
        if (!table) {
            table = document.createElement('table');
            table.className = 'health-defender-details';
            table.setAttribute('aria-label', heading);
            const group = document.createElement('tbody');
            const headingRow = document.createElement('tr');
            const headingCell = document.createElement('th');
            headingCell.colSpan = 2;
            headingCell.scope = 'rowgroup';
            headingCell.className = 'health-defender-group';
            headingCell.textContent = heading;
            headingRow.appendChild(headingCell);
            group.appendChild(headingRow);
            for (const [label, key] of fields) {
                const row = document.createElement('tr');
                const term = document.createElement('th');
                term.scope = 'row';
                term.textContent = label;
                const description = document.createElement('td');
                description.dataset.field = key;
                row.append(term, description);
                group.appendChild(row);
            }
            table.appendChild(group);
            details.appendChild(table);
        }
        for (const [, key] of fields) {
            let value = report[key];
            if (value && typeof value === 'object') value = value.value ?? value.$type;
            const description = table.querySelector(`[data-field="${key}"]`);
            description.className = mismatches.some(mismatch => mismatch.field === key) ? 'health-defender-mismatch' : (defender.matches || []).includes(key) ? 'health-defender-match' : '';
            const text = key === 'definitionsUpdatedMinutesAgo' && typeof value === 'number' ? value + ' min' : value === undefined ? 'Unknown' : typeof value === 'boolean' ? (key === 'licensed' ? (value ? 'Yes' : 'No') : (value ? 'Enabled' : 'Disabled')) : labels[value] || String(value);
            if (description.textContent !== text) description.textContent = text;
        }
    }
}

function updateHealthModal(data) {
    const errorTab = document.querySelector('#healthLogTabs [data-source="errors"]');
    const recentErrors = data.backend_errors?.recent_count;
    if (errorTab) {
        const label = recentErrors > 0 ? `Errors (${recentErrors})` : 'Errors';
        if (errorTab.textContent !== label) errorTab.textContent = label;
        errorTab.classList.toggle('has-recent-errors', recentErrors > 0);
        errorTab.title = recentErrors == null ? 'Backend error count unavailable' : `${recentErrors} backend errors in the past hour`;
    }
    updateDefenderHealth(data.defender);
    const banner = document.getElementById('healthStatusBanner');
    const icon = document.getElementById('healthStatusIcon');
    const text = document.getElementById('healthStatusText');
    const reasons = document.getElementById('healthReasons');

    if (data.status === 'unhealthy' || data.status === 'warning') {
        banner.className = 'health-status-banner ' + data.status;
        icon.textContent = data.status === 'warning' ? '!' : '\u2717';
        text.textContent = data.status === 'warning' ? 'System warning' : 'System unhealthy';
        if (data.reasons && data.reasons.length) {
            reasons.textContent = data.reasons.join(' • ');
            reasons.style.display = 'block';
        } else {
            reasons.style.display = 'none';
        }
    } else {
        banner.className = 'health-status-banner healthy';
        icon.innerHTML = '&#10003;';
        text.textContent = 'System healthy';
        reasons.style.display = 'none';
    }

    // Memory
    const mem = data.memory || {};
    const memPct = mem.percent || 0;
    document.getElementById('healthMemValue').textContent = memPct + '%';
    document.getElementById('healthMemValue').className = 'health-card-value' + getHealthClass(memPct, 'memory');
    document.getElementById('healthMemDetail').textContent = (mem.used_mb ? Math.round(mem.used_mb / 1024 * 10) / 10 : '--') + ' / ' + (mem.total_mb ? Math.round(mem.total_mb / 1024 * 10) / 10 : '--') + ' GB';
    const memBar = document.getElementById('healthMemBar');
    memBar.style.width = memPct + '%';
    memBar.className = 'health-bar' + getHealthClass(memPct, 'memory');

    // CPU
    const cpu = data.cpu || {};
    const cpuPct = cpu.percent || 0;
    document.getElementById('healthCpuValue').textContent = cpuPct + '%';
    document.getElementById('healthCpuValue').className = 'health-card-value' + getHealthClass(cpuPct, 'cpu');
    document.getElementById('healthCpuDetail').textContent = (data.load ? data.load.cpu_count : '--') + ' cores';
    const cpuBar = document.getElementById('healthCpuBar');
    cpuBar.style.width = cpuPct + '%';
    cpuBar.className = 'health-bar' + getHealthClass(cpuPct, 'cpu');

    // Disk
    const disk = data.disk || {};
    const diskPct = disk.percent || 0;
    document.getElementById('healthDiskValue').textContent = diskPct + '%';
    document.getElementById('healthDiskValue').className = 'health-card-value' + getHealthClass(diskPct, 'disk');
    let diskDetail = (disk.used_gb || '--') + ' / ' + (disk.total_gb || '--') + ' GB';
    if (disk.free_gb !== undefined) {
        diskDetail += ' (' + disk.free_gb + ' GB available)';
    }
    document.getElementById('healthDiskDetail').textContent = diskDetail;
    const diskBar = document.getElementById('healthDiskBar');
    diskBar.style.width = diskPct + '%';
    diskBar.className = 'health-bar' + getHealthClass(diskPct, 'disk');

    // Load
    const load = data.load || {};
    const loadPct = Math.min(100, (load.per_core_1min || 0) * 50);
    const loadVal = load['1min'] !== undefined ? load['1min'] : '--';
    document.getElementById('healthLoadValue').textContent = loadVal;
    document.getElementById('healthLoadValue').className = 'health-card-value' + getHealthClass(load.per_core_1min || 0, 'load');
    document.getElementById('healthLoadDetail').textContent = (load['1min'] || '--') + ' / ' + (load['5min'] || '--') + ' / ' + (load['15min'] || '--') + ' (1/5/15 min)';
    const loadBar = document.getElementById('healthLoadBar');
    loadBar.style.width = loadPct + '%';
    loadBar.className = 'health-bar' + getHealthClass(load.per_core_1min || 0, 'load');

    // Processes
    const procs = data.processes || {};
    const procsEl = document.getElementById('healthProcesses');
    if (procs.error) {
        const message = 'Error: ' + procs.error;
        if (procsEl.textContent !== message) procsEl.textContent = message;
    } else {
        if (!procsEl.querySelector('strong')) {
            procsEl.innerHTML = 'Kiro CLI sessions: <strong></strong> &nbsp;|&nbsp; MCP servers: <strong></strong> &nbsp;|&nbsp; Python total: <strong></strong>';
        }
        const values = [procs.kiro_cli_sessions || 0, procs.mcp_servers || 0, procs.python_total || 0];
        procsEl.querySelectorAll('strong').forEach((element, index) => {
            const value = String(values[index]);
            if (element.textContent !== value) element.textContent = value;
        });
    }

    // Timestamp
    document.getElementById('healthTimestamp').textContent = 'Last updated: ' + new Date().toLocaleTimeString();
}

function getHealthClass(pct, metric) {
    const defaults = {
        memory: { warning: 65, critical: 80 },
        disk: { warning: 65, critical: 80 },
        cpu: { warning: 65, critical: 80 },
        load: { warning: 1.5, critical: 2.0 }
    };
    const thresholds = window.healthThresholds && window.healthThresholds[metric] ? window.healthThresholds[metric] : defaults[metric] || defaults.memory;
    if (pct >= thresholds.critical) return ' critical';
    if (pct >= thresholds.warning) return ' warning';
    return '';
}

// Load health thresholds on page load so getHealthClass works immediately
fetch('/api/settings', {headers: {'X-API-Key': window.FERNANDO_API_KEY}})
    .then(r => r.json())
    .then(data => {
        window.healthThresholds = {
            memory: { warning: data.health_memory_warning ?? 65, critical: data.health_memory_critical ?? 80 },
            disk: { warning: data.health_disk_warning ?? 65, critical: data.health_disk_critical ?? 80 },
            cpu: { warning: data.health_cpu_warning ?? 65, critical: data.health_cpu_critical ?? 80 },
            load: { warning: data.health_load_warning ?? 1.5, critical: data.health_load_critical ?? 2.0 }
        };
    }).catch(() => {});

// Start health polling on page load (every 30 seconds for indicator, faster when modal open)
setTimeout(() => {
    fetchHealth();
    setInterval(() => {
        if (!healthModalOpen) fetchHealth();
    }, 30000);
}, 1000);
