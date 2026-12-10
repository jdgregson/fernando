(() => {
    const container = document.getElementById('chatLayoutActions');
    const paths = {
        'split-rows': 'M3 10h14',
        'split-columns': 'M10 3v14',
        'unsplit': 'M6 8l4-4 4 4M6 12l4 4 4-4',
        'close': 'M6 6l8 8M14 6l-8 8',
    };
    let signature = '';
    FernandoPane.on('state', state => {
        const controls = state.layoutControls || [];
        const next = JSON.stringify(controls);
        if (next === signature) return;
        signature = next;
        const focused = container.contains(document.activeElement) ? document.activeElement.dataset.action : null;
        container.replaceChildren();
        for (const control of controls) {
            if (!Object.hasOwn(paths, control.action)) continue;
            const button = document.createElement('button');
            button.type = 'button';
            button.dataset.action = control.action;
            button.title = control.label;
            button.setAttribute('aria-label', control.label);
            button.disabled = control.disabled === true;
            button.innerHTML = `<svg width="18" height="18" viewBox="0 0 20 20" fill="none" stroke="currentColor" stroke-width="1.5" aria-hidden="true"><rect x="2" y="2" width="16" height="16" rx="1"/><path d="${paths[control.action]}"/></svg>`;
            button.addEventListener('click', () => FernandoPane.layoutAction(control.action));
            container.appendChild(button);
        }
        container.hidden = container.childElementCount === 0;
        if (focused) (Array.from(container.children).find(button => button.dataset.action === focused) || container.firstElementChild)?.focus({preventScroll: true});
    });
    FernandoPane.requestContext();
})();
