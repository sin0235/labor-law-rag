import shutil
import subprocess
from html.parser import HTMLParser
from pathlib import Path

import pytest

ROOT = Path(__file__).parents[2]
HTML = ROOT / "frontend" / "document.html"
SCRIPT = ROOT / "frontend" / "static" / "js" / "document.js"

NODE_DOCUMENT_CHECK = r"""
const assert = require('node:assert/strict');
const fs = require('node:fs');
const vm = require('node:vm');

class Element {
  constructor(tag = 'div') { Object.assign(this, { tagName: tag, children: [], attributes: {}, listeners: {}, dataset: {}, value: '', hidden: false, disabled: false, className: '' }); }
  set textContent(value) { this._text = String(value); this.children = []; }
  get textContent() { return `${this._text || ''}${this.children.map((child) => child.textContent || '').join('')}`; }
  append(...nodes) { for (const node of nodes) { node.parent = this; this.children.push(node); } }
  replaceChildren(...nodes) { this.children = []; this._text = ''; this.append(...nodes); }
  addEventListener(name, handler) { (this.listeners[name] ||= []).push(handler); }
  emit(name, event = {}) { for (const handler of this.listeners[name] || []) handler({ preventDefault() {}, ...event }); }
  click() { this.emit('click'); }
  setAttribute(name, value) { this.attributes[name] = String(value); this[name] = String(value); }
  getAttribute(name) { return this.attributes[name] || null; }
  insertBefore(node, before) { const index = this.children.indexOf(before); this.children.splice(index < 0 ? this.children.length : index, 0, node); }
  querySelectorAll(selector) {
    const matches = selector === '[role="tab"]' ? (this.getAttribute('role') === 'tab' ? [this] : []) : [];
    return [...matches, ...this.children.flatMap((child) => child.querySelectorAll(selector))];
  }
}
const ids = ['documentPage', 'documentMeta', 'documentNumber', 'documentTitle', 'crumbTitle', 'coverageNote',
  'provisionToc', 'readingContent', 'comparePanel', 'graphPanel', 'tabContent', 'tabCompare', 'tabGraph',
  'panelContent', 'panelCompare', 'panelGraph'];
const elements = Object.fromEntries(ids.map((id) => { const element = new Element(id.startsWith('tab') ? 'button' : 'div'); element.id = id; return [`#${id}`, element]; }));
for (const id of ['#tabContent', '#tabCompare', '#tabGraph']) elements[id].setAttribute('role', 'tab');
for (const [tab, panel] of [['#tabContent', '#panelContent'], ['#tabCompare', '#panelCompare'], ['#tabGraph', '#panelGraph']])
  elements[tab].setAttribute('aria-controls', panel.slice(1));
const document = {
  title: '', querySelector: (selector) => elements[selector] || null,
  querySelectorAll: (selector) => selector === '[role="tab"]' ? ['#tabContent', '#tabCompare', '#tabGraph'].map((id) => elements[id]) : [],
  createElement: (tag) => new Element(tag), createElementNS: (_ns, tag) => new Element(tag),
  createTextNode: (text) => ({ textContent: String(text), tagName: '#text', children: [] }),
};
const location = { pathname: '/documents/doc-a', search: '?provision=p1', origin: 'http://localhost', href: 'http://localhost/documents/doc-a?provision=p1', assigned: '' , assign(url) { this.assigned = url; } };
const history = { replaceState(_state, _title, url) { location.href = String(url); location.search = new URL(location.href).search; } };
const provision = (id, label) => ({ provision_id: id, node_type: 'ARTICLE', heading_text: label, display_order: 1, parent_id: null });
const version = (id, body, source_url) => ({ version_id: id, text: body, source_url, source_locator: 'Điều 1', verification_status: 'UNKNOWN', content_verification_status: 'SOURCE_CONTENT_VERIFIED', domain_verification_status: 'CONFLICT', intervals: [{ valid_from: '2021-01-01', valid_to: null, start_bound_state: 'UNKNOWN', end_bound_state: 'UNKNOWN', verification_status: 'UNKNOWN' }] });
const requests = [];
const fetch = async (url) => {
  requests.push(url);
  if (url === '/api/documents/doc-a') return { ok: true, json: async () => ({
    document: { document_id: 'doc-a', document_number: '12/2024/QH15', title: 'Văn bản kiểm thử', kind: 'Luật', issuer: 'Quốc hội', source_urls: ['javascript:alert(1)'] },
    provisions: [provision('p1', 'Điều 1. Quy định chung'), provision('p2', 'Điều 2. Nội dung khác')], coverage_note: 'Phạm vi dữ liệu',
  }) };
  if (url.startsWith('/api/provisions/p1?')) return { ok: true, json: async () => ({ document: { document_id: 'doc-a' }, provision: provision('p1', 'Điều 1. Quy định chung'), total: 2, page: 1, page_size: 100, versions: [version('vA', 'Người lao động được nghỉ.', 'https://user:pass@invalid.example/a'), version('vB', 'Người lao động được nghỉ hằng năm.', 'https://vbpl.example/b')] }) };
  if (url.startsWith('/api/provisions/p2?')) return { ok: true, json: async () => ({ document: { document_id: 'doc-a' }, provision: provision('p2', 'Điều 2. Nội dung khác'), total: 1, page: 1, page_size: 100, versions: [version('vC', '<img src=x onerror=bad()>', 'https://vbpl.example/c')] }) };
  if (url.startsWith('/api/provisions/p1/compare?')) return { ok: true, json: async () => ({
    provision_id: 'p1', scope: 'TEXTUAL_COMPARISON', legal_change_verification: 'NOT_EVALUATED',
    left_version: { ...version('vA', '', 'https://vbpl.example/a'), intervals: [] },
    right_version: { ...version('vB', '', 'https://vbpl.example/b'), intervals: [] }, changed: true,
    notice: 'So sánh câu chữ; không xác nhận lịch sử sửa đổi hoặc hiệu lực áp dụng.',
    segments: [{ kind: 'equal', left_text: 'Người lao động được nghỉ', right_text: 'Người lao động được nghỉ' }, { kind: 'delete', left_text: '.', right_text: '' }, { kind: 'insert', left_text: '', right_text: ' hằng năm.' }],
  }) };
  if (url.startsWith('/api/documents/doc-a/graph?')) return { ok: true, json: async () => ({
    snapshot_cutoff: '2026-10-14', focus_id: 'p1', total_relations: 1, page: 1, page_size: 40, scope: 'SOURCE_CORPUS_EXPLORATION', omitted_structure_children: 7,
    notice: 'Khám phá dữ liệu nguồn.', nodes: [
      { id: 'p1', entity_type: 'PROVISION_IDENTITY', label: 'Điều 1', document_id: 'doc-a', provision_id: 'p1', node_type: 'ARTICLE', verification_status: 'UNKNOWN' },
      { id: 'doc-b', entity_type: 'DOCUMENT', label: '<script>văn bản</script>', document_id: 'doc-b', node_type: 'LAW', verification_status: 'CANDIDATE' },
    ], edges: [{ id: 'r1', source: 'p1', target: 'doc-b', type: 'REFERENCES', kind: 'relation', verification_status: 'CANDIDATE', layer: 'expand', source_span_text: '<script>đoạn nguồn</script>', source_locator: 'Điều 1', valid_from: null, valid_to: null, start_bound_state: 'UNKNOWN', end_bound_state: 'UNKNOWN', legal_basis_provision_id: 'p1' }],
  }) };
  throw new Error(`Unexpected API request ${url}`);
};
const sandbox = { document, location, history, URL, URLSearchParams, Intl, Map, Set, Array, String, Number, Promise, fetch, console };
vm.runInNewContext(fs.readFileSync(process.argv[1], 'utf8'), sandbox);
const wait = () => new Promise((resolve) => setTimeout(resolve, 0));
const flatten = (node) => `${node.textContent || ''}${(node.children || []).map(flatten).join('')}`;
const all = (root, tag) => [ ...(root.tagName === tag ? [root] : []), ...(root.children || []).flatMap((node) => all(node, tag)) ];

(async () => {
  await wait(); await wait();
  assert.equal(elements['#documentTitle'].textContent, 'Văn bản kiểm thử');
  assert.match(flatten(elements['#readingContent']), /Người lao động được nghỉ/);
  assert.match(flatten(elements['#readingContent']), /Có xung đột/);
  assert.equal(all(elements['#documentMeta'], 'a').length, 0, 'unsafe source URLs are rejected');
  elements['#tabCompare'].click(); await wait(); await wait();
  const comparison = flatten(elements['#comparePanel']);
  assert.match(comparison, /Bản A/); assert.match(comparison, /Bản B/);
  assert.match(comparison, /So sánh câu chữ; không xác nhận lịch sử sửa đổi/);
  assert.match(comparison, /hằng năm/);
  assert.match(comparison, /mốc nguồn 2021-01-01/);
  assert.match(comparison, /biên đầu chưa xác định/);
  assert.equal(all(elements['#comparePanel'], 'a').length, 2);
  elements['#tabGraph'].click(); await wait();
  const graph = flatten(elements['#graphPanel']);
  assert.match(graph, /Đang chờ xác minh/); assert.match(graph, /Dẫn chiếu/);
  assert.match(graph, /7 đơn vị cấu trúc/);
  assert.match(graph, /Đến ngàyChưa xác định/);
  assert.doesNotMatch(graph, /Biên cuốiUNKNOWN|Artifact nguồn|Lớp dữ liệu/);
  assert.match(graph, /<script>văn bản<\/script>/, 'node labels remain literal text');
  assert.match(graph, /<script>đoạn nguồn<\/script>/, 'source excerpts remain literal text');
  assert.ok(all(elements['#graphPanel'], 'svg').length === 1);
  assert.ok(all(elements['#graphPanel'], 'g').some((node) => node.getAttribute('role') === 'button'), 'graph nodes must be directly usable');
  const linkedNode = all(elements['#graphPanel'], 'button').find((button) => button.textContent.includes('<script>văn bản'));
  linkedNode.click();
  assert.match(location.assigned, /\/documents\/doc-b/);
  const toc = all(elements['#provisionToc'], 'button').find((button) => button.textContent.includes('Điều 2'));
  toc.click(); await wait(); await wait();
  elements['#tabCompare'].click();
  assert.match(flatten(elements['#comparePanel']), /hiện có một phiên bản/);
  assert.ok(requests.some((url) => url.includes('/compare?left_version=vA&right_version=vB')));
  assert.ok(requests.some((url) => url.includes('/graph?')));
})().catch((error) => { console.error(error); process.exitCode = 1; });
"""


class Markup(HTMLParser):
    def __init__(self) -> None:
        super().__init__()
        self.ids: list[str] = []
        self.tabs: list[str] = []
        self.scripts: list[str] = []

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        values = dict(attrs)
        if values.get("id"):
            self.ids.append(values["id"] or "")
        if values.get("role") == "tab":
            self.tabs.append(values["aria-controls"] or "")
        if tag == "script" and values.get("src"):
            self.scripts.append(values["src"] or "")


def test_document_page_has_linked_keyboard_tabs_and_local_assets() -> None:
    markup = Markup()
    markup.feed(HTML.read_text(encoding="utf-8"))
    assert len(markup.ids) == len(set(markup.ids))
    assert markup.tabs == ["panelContent", "panelCompare", "panelGraph"]
    assert markup.scripts == [
        "/static/js/theme.js",
        "/static/vendor/motion/motion-11.11.13.js",
        "/static/js/effects.js",
        "/static/js/document.js",
    ]
    assert 'href="/static/css/fonts.css"' in HTML.read_text(encoding="utf-8")
    assert "window.innerHTML" not in SCRIPT.read_text(encoding="utf-8")


def test_document_page_renders_compare_single_version_and_graph_safely() -> None:
    node = shutil.which("node")
    if node is None:
        pytest.skip("Node.js không có sẵn để chạy kiểm tra hành vi trang văn bản")
    result = subprocess.run(
        [node, "-e", NODE_DOCUMENT_CHECK, str(SCRIPT)], capture_output=True, text=True, check=False
    )
    assert result.returncode == 0, result.stderr


NODE_HIGHLIGHT_CHECK = r"""
const assert = require('node:assert/strict');
const fs = require('node:fs');
const vm = require('node:vm');

class Element {
  constructor(tag = 'div') { Object.assign(this, { tagName: tag, children: [], attributes: {}, listeners: {}, dataset: {}, value: '', hidden: false, disabled: false, className: '', scrolled: false }); }
  set textContent(value) { this._text = String(value); this.children = []; }
  get textContent() { return `${this._text || ''}${this.children.map((child) => child.textContent || '').join('')}`; }
  append(...nodes) { for (const node of nodes) { node.parent = this; this.children.push(node); } }
  replaceChildren(...nodes) { this.children = []; this._text = ''; this.append(...nodes); }
  addEventListener(name, handler) { (this.listeners[name] ||= []).push(handler); }
  emit(name, event = {}) { for (const handler of this.listeners[name] || []) handler({ preventDefault() {}, ...event }); }
  click() { this.emit('click'); }
  setAttribute(name, value) { this.attributes[name] = String(value); this[name] = String(value); }
  getAttribute(name) { return this.attributes[name] || null; }
  scrollIntoView() { this.scrolled = true; }
  getBoundingClientRect() { return { top: 640, height: 28 }; }
  querySelectorAll() { return []; }
}
const ids = ['documentPage', 'documentMeta', 'documentNumber', 'documentTitle', 'crumbTitle', 'coverageNote',
  'provisionToc', 'readingContent', 'comparePanel', 'graphPanel', 'tabContent', 'tabCompare', 'tabGraph',
  'panelContent', 'panelCompare', 'panelGraph'];
const elements = Object.fromEntries(ids.map((id) => { const el = new Element(id.startsWith('tab') ? 'button' : 'div'); el.id = id; return [`#${id}`, el]; }));
for (const [tab, panel] of [['#tabContent', '#panelContent'], ['#tabCompare', '#panelCompare'], ['#tabGraph', '#panelGraph']]) {
  elements[tab].setAttribute('role', 'tab');
  elements[tab].setAttribute('aria-controls', panel.slice(1));
}
const document = {
  title: '', querySelector: (selector) => elements[selector] || null,
  querySelectorAll: (selector) => selector === '[role="tab"]' ? ['#tabContent', '#tabCompare', '#tabGraph'].map((id) => elements[id]) : [],
  createElement: (tag) => new Element(tag), createElementNS: (_ns, tag) => new Element(tag),
  createTextNode: (text) => ({ textContent: String(text), tagName: '#text', children: [] }),
};
const query = '?provision=p1&version=vB&quote=' + encodeURIComponent('người lao động được nghỉ hằng năm hưởng nguyên lương') + '&cite=' + encodeURIComponent('Căn cứ 1 · Điều 113');
const location = { pathname: '/documents/doc-a', search: query, origin: 'http://localhost', href: 'http://localhost/documents/doc-a' + query, assign() {} };
const history = { replaceState(_s, _t, url) { location.href = String(url); location.search = new URL(location.href).search; } };
const fetch = async (url) => {
  if (url === '/api/documents/doc-a') return { ok: true, json: async () => ({
    document: { document_id: 'doc-a', document_number: '45/2019/QH14', title: 'Bộ luật Lao động' },
    provisions: [{ provision_id: 'p1', node_type: 'ARTICLE', heading_text: 'Điều 113. Nghỉ hằng năm', display_order: 1, parent_id: null, version_count: 2 }],
  }) };
  if (url.startsWith('/api/provisions/p1?')) return { ok: true, json: async () => ({
    document: { document_id: 'doc-a' },
    provision: { provision_id: 'p1', heading_text: 'Điều 113. Nghỉ hằng năm' },
    total: 2, page: 1, page_size: 100,
    versions: [
      { version_id: 'vA', text: 'Bản cũ không khớp.', verification_status: 'VERIFIED', intervals: [] },
      { version_id: 'vB', text: '1. Người lao động làm việc đủ 12 tháng thì người lao động được nghỉ hằng năm hưởng nguyên lương theo hợp đồng.', verification_status: 'VERIFIED', intervals: [] },
    ],
  }) };
  throw new Error('Unexpected ' + url);
};
const scrolledWindow = [];
const window = { innerHeight: 800, scrollY: 0, addEventListener() {}, scrollTo(opts) { scrolledWindow.push(opts); } };
vm.runInNewContext(fs.readFileSync(process.argv[1], 'utf8'), { window, document, location, history, URL, URLSearchParams, Intl, Map, Set, Array, String, Number, Promise, fetch, console });
const wait = () => new Promise((r) => setTimeout(r, 0));
const all = (root, pred) => [ ...(pred(root) ? [root] : []), ...(root.children || []).flatMap((c) => all(c, pred)) ];
const flatten = (node) => `${node.textContent || ''}${(node.children || []).map(flatten).join('')}`;

(async () => {
  await wait(); await wait();
  const marks = all(elements['#readingContent'], (n) => n.tagName === 'mark');
  assert.equal(marks.length, 1);
  assert.equal(marks[0].textContent, 'người lao động được nghỉ hằng năm hưởng nguyên lương');
  assert.equal(marks[0].scrolled, true);
  assert.ok(scrolledWindow.length >= 1 && scrolledWindow[0].top > 0);
  assert.match(flatten(elements['#readingContent']), /Đang tô sáng phần căn cứ được trích dẫn/);
  assert.match(flatten(elements['#readingContent']), /Căn cứ 1 · Điều 113/);
  const dismissBtn = all(elements['#readingContent'], (n) => n.className === 'citation-focus-dismiss')[0];
  assert.ok(dismissBtn);
  dismissBtn.click();
  assert.equal(all(elements['#readingContent'], (n) => n.tagName === 'mark').length, 0);
  assert.doesNotMatch(location.search, /quote=/);
})().catch((error) => { console.error(error); process.exitCode = 1; });
"""


def test_document_page_highlights_and_scrolls_to_cited_evidence() -> None:
    node = shutil.which("node")
    if node is None:
        pytest.skip("Node.js không có sẵn để chạy kiểm tra highlight trang văn bản")
    result = subprocess.run(
        [node, "-e", NODE_HIGHLIGHT_CHECK, str(SCRIPT)], capture_output=True, text=True, check=False
    )
    assert result.returncode == 0, result.stderr
