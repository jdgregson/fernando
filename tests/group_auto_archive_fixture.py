from pathlib import Path
import sys

root = Path(__file__).resolve().parents[1]
source = (root / "src/static/js/sessions.js").read_text()
menu = source[
    source.index("function showGroupContextMenu(") : source.index(
        "\nfunction setupDropZone("
    )
]
tracking = source[
    source.index("let contextMenuCleanup = null;") : source.index(
        "\nfunction appendPageTitleAction("
    )
]
source = (root / "src/static/js/context.js").read_text()
action = source[
    source.index("function contextAction(") : source.index(
        "\nasync function contextRequest("
    )
]
css = (root / "src/static/css/context-menu.css").read_text()
script = """
const _cachedGroups = [{id: 'fixture', name: 'Fixture'}];
const csrfToken = 'fixture-token';
const calls = [];
const alerts = [];
let fail = false;
const socket = {timeout() { return this; }, emit(event, data, callback) {
    calls.push({event, data});
    setTimeout(() => callback(null, fail ? {error: 'Rejected'} : {group: {id: 'fixture', auto_archive_sleeping_chats: data.enabled}}), 0);
}};
let activeSubmenu = null;
function closeActiveSubmenu() {}
function appendPageTitleAction() {}
function showAlert(message) { alerts.push(message); }
function assert(value, message) { if (!value) throw new Error(message); }
const settle = () => new Promise(resolve => setTimeout(resolve, 20));
async function runTests() {
    showGroupContextMenu('fixture', 15, 15, 0);
    let box = document.querySelector('.auto-archive-option input');
    assert(box && !box.checked, 'default unchecked');
    box.parentElement.click();
    assert(box.isConnected, 'checkbox click retains menu');
    assert(box.disabled, 'pending save disabled');
    await settle();
    assert(box.checked && !box.disabled, 'enable acknowledged');
    assert(calls[0].event === 'group_set_auto_archive' && calls[0].data.csrf_token === csrfToken, 'authenticated event');
    showGroupContextMenu('fixture', 15, 15, 0);
    box = document.querySelector('.auto-archive-option input');
    assert(box.checked, 'reopen retains selection');
    box.click();
    await settle();
    assert(!box.checked && _cachedGroups[0].auto_archive_sleeping_chats === false, 'disable acknowledged');
    fail = true;
    box.click();
    await settle();
    assert(!box.checked && !box.disabled && alerts[0] === 'Rejected', 'failure rolls back and reports');
    showGroupContextMenu('__ungrouped__', 15, 15, 0);
    assert(!document.querySelector('.auto-archive-option'), 'ungrouped has no group toggle');
    showGroupContextMenu('fixture', 15, 15, 0, true);
    assert(!document.querySelector('.auto-archive-option'), 'archived group has no toggle');
    showGroupContextMenu('fixture', 15, 15, 0);
    const rect = document.querySelector('.group-context-menu').getBoundingClientRect();
    assert(rect.left >= 0 && rect.right <= innerWidth, 'menu fits viewport');
    document.body.dataset.result = 'passed';
    return {result: 'passed', checks: 9, width: innerWidth, menuWidth: rect.width};
}
"""
Path(sys.argv[1]).write_text(
    '<!doctype html><meta name="viewport" content="width=device-width,initial-scale=1"><style>body{background:#101820}'
    + css
    + '</style><div class="group-wrapper" data-group-id="fixture"><span class="group-name">Fixture</span></div><div class="group-wrapper" data-group-id="__ungrouped__"><span class="group-name">Ungrouped</span></div><script>'
    + script
    + action
    + tracking
    + menu
    + "</script>"
)
