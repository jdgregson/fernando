const SessionReferenceTarget = Object.freeze({
    decode(value) {
        return new URLSearchParams('value=' + value.replace(/\+/g, '%2B')).get('value');
    },
    parse(reference) {
        if (typeof reference !== 'string' || reference.length > 8192 || /[\s\x00-\x1f\x7f]/.test(reference)) return null;
        const match = reference.match(/^([a-z][a-z0-9-]*):(.+)$/);
        if (!match) return null;
        const value = this.decode(match[2]);
        if (/[\x00-\x1f\x7f\ufffd]/.test(value)) return null;
        if (match[1] === 'chat' && !/^[a-f0-9]{8}$/.test(value)) return null;
        return {reference, type: match[1], value};
    },
    session(key) {
        return 'session:' + encodeURIComponent(key);
    },
});
