class ChatReferences {
    constructor(bridge) {
        this.bridge = bridge;
        this.names = new Map();
        this.pending = new Set();
        this.scheduled = false;
        bridge.on('chat-references', entries => {
            for (const entry of entries) this.names.set(entry.id, entry.name);
            document.querySelectorAll('.chat-reference').forEach(link => this.label(link));
        });
        document.addEventListener('click', event => {
            const link = event.target.closest('.chat-reference');
            if (!link) return;
            event.preventDefault();
            bridge.revealChat(link.dataset.chatId);
        });
        document.addEventListener('dragstart', event => {
            const link = event.target.closest('.chat-reference');
            if (!link) return;
            event.dataTransfer.setData('application/x-session-key', 'chat:' + link.dataset.chatId);
            event.dataTransfer.effectAllowed = 'move';
            bridge.dragChat(link.dataset.chatId);
        });
        document.addEventListener('dragend', event => {
            if (event.target.closest('.chat-reference')) bridge.endChatDrag();
        });
    }

    label(link) {
        const id = link.dataset.chatId;
        const name = this.names.get(id);
        link.textContent = 'chat:' + id + (name ? ' · ' + name : '');
        link.title = 'Reveal ' + (name || 'chat:' + id) + ' in the sidebar';
    }

    enhance(root) {
        const walker = document.createTreeWalker(root, NodeFilter.SHOW_TEXT);
        const nodes = [];
        while (walker.nextNode()) {
            const node = walker.currentNode;
            if (!node.parentElement?.closest('a, pre, script, style, textarea') && /\bchat:[a-f0-9]{8}\b/.test(node.data)) nodes.push(node);
        }
        for (const node of nodes) {
            const fragment = document.createDocumentFragment();
            let offset = 0;
            for (const match of node.data.matchAll(/\bchat:([a-f0-9]{8})\b/g)) {
                fragment.append(node.data.slice(offset, match.index));
                const link = document.createElement('a');
                link.className = 'chat-reference';
                link.draggable = true;
                link.dataset.chatId = match[1];
                link.href = '#chat:' + match[1];
                this.label(link);
                fragment.append(link);
                if (!this.names.has(match[1])) this.pending.add(match[1]);
                offset = match.index + match[0].length;
            }
            fragment.append(node.data.slice(offset));
            node.replaceWith(fragment);
        }
        if (this.pending.size && !this.scheduled) {
            this.scheduled = true;
            queueMicrotask(() => {
                this.scheduled = false;
                const ids = [...this.pending];
                this.pending.clear();
                for (let offset = 0; offset < ids.length; offset += 256) this.bridge.resolveChats(ids.slice(offset, offset + 256));
            });
        }
    }
}
