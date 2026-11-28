import shutil
import subprocess
from html.parser import HTMLParser
from pathlib import Path

import pytest

ROOT = Path(__file__).parents[2]
HTML = ROOT / "frontend" / "index.html"
CATALOG = ROOT / "frontend" / "static" / "js" / "catalog.js"
NODE_CATALOG_RACE_CHECK = r"""
const assert = require('node:assert/strict');
const fs = require('node:fs');
const vm = require('node:vm');

class Element {
  constructor(tag = 'div') {
    Object.assign(this, { tagName: tag, children: [], listeners: {}, dataset: {}, style: {}, value: '', hidden: false, disabled: false, open: false });
  }
  set textContent(value) { this._text = String(value); this.children = []; }
  get textContent() { return `${this._text || ''}${this.children.map((child) => child.textContent || '').join('')}`; }
  append(...nodes) { for (const node of nodes) { node.parent = this; this.children.push(node); } }
  replaceChildren(...nodes) { this.children = []; this._text = ''; this.append(...nodes); }
  add(node) { this.append(node); }
  addEventListener(name, handler) { (this.listeners[name] ||= []).push(handler); }
  emit(name, event = {}) { for (const handler of this.listeners[name] || []) handler({ preventDefault() {}, ...event }); }
  click() { this.emit('click'); }
  setAttribute(name, value) { this[name] = value; }
  removeAttribute(name) { delete this[name]; }
  querySelectorAll(selector) {
    const className = selector.startsWith('.') ? selector.slice(1) : '';
    return this.children.flatMap((child) => [
      ...(className && (child.className || '').split(/\s+/).includes(className) ? [child] : []),
      ...child.querySelectorAll(selector),
    ]);
  }
  showModal() { this.open = true; }
  close() { this.open = false; this.emit('close'); }
}
class Option extends Element { constructor(label, value) { super('option'); this.textContent = label; this.value = value; } }
const ids = [
  '#catalogSearch', '#catalogQuery', '#catalogFilters', '#catalogList', '#catalogStatus', '#catalogFallback',
  '#legacyCatalog', '#pagination', '#readerDialog', '#corpusStats', '#snapshotLabel', '#resultCount', '#pageLabel',
  '#previousPage', '#nextPage', '#filterKind', '#filterIssuer', '#filterYear', '#readerNumber', '#readerTitle',
  '#readerMeta', '#readerCoverage', '#readerToc', '#provisionReader', '#retryCatalog', '#closeReader', '#qaStatus', '#chatInput',
];
const elements = Object.fromEntries(ids.map((id) => [id, new Element(id.slice(1))]));
elements['#catalogFilters'].elements = { namedItem: (name) => elements[`#filter${name[0].toUpperCase()}${name.slice(1)}`] };
elements['#catalogFilters'].reset = () => {};
const document = {
  querySelector: (selector) => elements[selector] || null,
  createElement: (tag) => new Element(tag),
  addEventListener() {},
  dispatchEvent() {},
};
const location = { hash: '', pathname: '/', search: '' };
const history = { replaceState(_state, _title, value) { location.hash = value.startsWith('#') ? value : ''; } };
const windowListeners = {};
const pending = [];
const summary = { documents: 2, provisions: 3, versions: 4, relations: 5, snapshot_cutoff: 'snapshot-x', qa_available: false, version_statuses: { VERIFIED: 3, UNKNOWN: 1 } };
const catalogResult = (documents) => ({ documents, total: documents.length, page: 1, page_size: 20, facets: { kinds: [], issuers: [], years: [] } });
const docItem = (id) => ({ document_id: id, document_number: id, title: `Văn bản ${id}`, source_urls: [], provision_count: 2 });
const fetch = (url) => {
  if (url === '/api/corpus-summary') return Promise.resolve({ ok: true, json: async () => summary });
  return new Promise((resolve) => pending.push({ url, resolve: (body) => resolve({ ok: true, json: async () => body }) }));
};
const respond = (part, body) => {
  const index = pending.findIndex((item) => item.url.includes(part));
  assert.notEqual(index, -1, `missing request: ${part}; pending: ${pending.map((item) => item.url).join(", ")}`);
  pending.splice(index, 1)[0].resolve(body);
};
const wait = () => new Promise((resolve) => setTimeout(resolve, 0));
const find = (root, className) => root.querySelectorAll(`.${className}`);
const provision = (id, number) => ({ provision_id: id, node_type: 'CLAUSE', label_raw: number, heading_text: `Khoản ${number}. Nội dung ${id}`, display_order: number, parent_id: null });
const docDetail = (id) => ({ document: { ...docItem(id), aliases: [{ artifact_id: 'artifact-1', title: 'Biến thể nguồn', document_number: 'Số hiệu cũ', identity_status: 'CONFLICT', content_identity_status: 'UNKNOWN' }] }, provisions: [provision('p-old', '1'), provision('p-new', '2')] });
const provisionResult = (id, page, label) => ({
  provision: provision(id, id === 'p-new' ? '2' : '1'), document: docItem('B'),
  total: 1, page, page_size: 20, relations_total: 21,
  versions: page === 1 ? [{ version_id: 'v1', artifact_id: 'artifact-version-1', source_content_sha256: 'sha256:source-content', text: label, verification_status: 'CONFLICT', content_verification_status: 'VERIFIED', domain_verification_status: 'UNKNOWN', layer: 'SOURCE', content_hash: 'sha256:abc', intervals: [{ layer: 'temporal', valid_from: '2020-01-01', valid_to: null, end_bound_state: 'UNKNOWN', start_bound_state: 'KNOWN', verification_status: 'UNKNOWN' }] }] : [],
  relations: page === 2 ? [{ relation_id: 'r1', relation_type: 'REFERENCES', direction: 'incoming', source_label: 'Nguồn B', source_document_id: 'A', source_entity_id: 'a', target_label: 'Đích B', target_document_id: 'B', target_provision_id: 'p-new', target_entity_id: id, verification_status: 'CANDIDATE' }] : [],
});
vm.runInNewContext(fs.readFileSync(process.argv[1], 'utf8'), {
  document, window: { location: { origin: 'http://localhost' }, addEventListener(name, handler) { windowListeners[name] = handler; } }, location, history,
  URL, URLSearchParams, Intl, Map, Set, Array, String, Number, Promise, Option, fetch, setTimeout,
});

(async () => {
  await wait();
  respond('/api/catalog?', catalogResult([docItem('A'), docItem('B')]));
  await wait();
  elements['#catalogQuery'].value = 'exact-old';
  elements['#catalogSearch'].emit('submit');
  elements['#catalogQuery'].value = 'exact-new';
  elements['#catalogSearch'].emit('submit');
  await wait();
  respond('q=exact-new', catalogResult([docItem('A'), docItem('B')]));
  await wait();
  respond('q=exact-old', catalogResult([docItem('A')]));
  await wait();
  assert.equal(find(elements['#catalogList'], 'catalog-title').length, 2, 'late catalog response must be ignored');
  assert.equal(elements['#qaStatus'].hidden, false);

  const documentLink = find(elements['#catalogList'], 'catalog-title').find((link) => link.textContent === 'Văn bản A');
  assert.equal(documentLink.href, '/documents/A', 'catalog entries open the dedicated document route');
  location.hash = '#document=A';
  windowListeners.hashchange();
  location.hash = '#document=B';
  windowListeners.hashchange();
  await wait();
  respond('/api/documents/B', docDetail('B'));
  await wait();
  respond('/api/documents/A', docDetail('A'));
  await wait();
  assert.equal(elements['#readerTitle'].textContent, 'Văn bản B', 'late document response must not replace the newer selection');
  assert.equal(find(elements['#readerMeta'], 'document-aliases')[0].open, false, 'source variants are collapsed by default');
  assert.equal(elements['#corpusStats'].children.length, 0, 'no technical corpus statistics are rendered');

  const toc = find(elements['#readerToc'], 'toc-item');
  const compactClause = toc.find((button) => button.dataset.provisionId === 'p-old');
  assert.match(compactClause.textContent, /^Khoản 1 · Nội dung p-old$/);
  assert.equal(compactClause['aria-label'], 'Khoản 1. Nội dung p-old');
  toc.find((button) => button.dataset.provisionId === 'p-old').click();
  toc.find((button) => button.dataset.provisionId === 'p-new').click();
  await wait();
  const latest = provisionResult('p-new', 1, 'Nội dung mới');
  latest.versions[0].content_verification_status = 'SOURCE_CONTENT_VERIFIED';
  latest.versions[0].source_url = 'https://vbpl.example/version';
  latest.versions[0].intervals.push({valid_from: '2020-01-01', valid_to: null,
    end_bound_state: 'OPEN_ENDED_VERIFIED', verification_status: 'OPEN_ENDED_VERIFIED'});
  respond('/api/provisions/p-new?page=1', latest);
  await wait();
  let body = elements['#provisionReader'].textContent;
  assert.match(body, /Trang dữ liệu 1 \/ 2/);
  assert.match(body, /Có xung đột/);
  assert.match(body, /Nội dung khớp nguồn/);
  assert.match(body, /Biên mở đã xác minh/);
  assert.equal(find(elements['#provisionReader'], 'version-source')[0].href, 'https://vbpl.example/version');
  assert.doesNotMatch(body, /CONFLICT|UNKNOWN|artifact-version-1|sha256:source-content/);
  assert.equal(find(elements['#provisionReader'], 'technical-details').length, 0);
  const next = find(elements['#provisionReader'], 'provision-tools')[0].children.find((node) => node.textContent === 'Trang sau');
  assert.equal(next.disabled, false, 'relations pagination remains available when there is one version');
  next.click();
  await wait();
  respond('/api/provisions/p-new?page=2', provisionResult('p-new', 2, ''));
  await wait();
  body = elements['#provisionReader'].textContent;
  assert.match(body, /Nguồn B → Đích B/);
  assert.match(body, /Chưa xác định/);
  assert.ok(find(elements['#provisionReader'], 'relation-open').length >= 2);
  assert.equal(find(elements['#provisionReader'], 'technical-details').length, 0);
  respond('/api/provisions/p-old?page=1', provisionResult('p-old', 1, 'Nội dung cũ'));
  await wait();
  assert.doesNotMatch(elements['#provisionReader'].textContent, /Nội dung cũ/);

  toc.find((button) => button.dataset.provisionId === 'p-old').click();
  await wait();
  elements['#readerDialog'].close();
  respond('/api/provisions/p-old?page=1', provisionResult('p-old', 1, 'Sau khi đóng'));
  await wait();
  assert.equal(elements['#readerDialog'].open, false);
  assert.doesNotMatch(elements['#provisionReader'].textContent, /Sau khi đóng/);

  location.hash = '#document=B&provision=p_other';
  windowListeners.hashchange();
  await wait();
  respond('/api/documents/B', docDetail('B'));
  await wait();
  respond('/api/provisions/p_other?page=1', {
    ...provisionResult('p_other', 1, 'Nội dung không thuộc văn bản B'),
    document: docItem('A'), provision: provision('p_other', '7'),
  });
  await wait();
  assert.match(elements['#provisionReader'].textContent, /không thuộc văn bản đang mở/);
  assert.doesNotMatch(elements['#provisionReader'].textContent, /Nội dung không thuộc văn bản B/);

  location.hash = '#document=B&provision=p_wrong';
  windowListeners.hashchange();
  await wait();
  respond('/api/documents/B', docDetail('B'));
  await wait();
  respond('/api/provisions/p_wrong?page=1', {
    ...provisionResult('p_wrong', 1, 'Nội dung không khớp định danh'),
    document: docItem('B'), provision: provision('p_other', '7'),
  });
  await wait();
  assert.match(elements['#provisionReader'].textContent, /không thuộc văn bản đang mở/);
  assert.doesNotMatch(elements['#provisionReader'].textContent, /Nội dung không khớp định danh/);
})().catch((error) => { console.error(error); process.exitCode = 1; });
"""


class MarkupInventory(HTMLParser):
    def __init__(self) -> None:
        super().__init__()
        self.ids: list[str] = []
        self.scripts: list[str] = []

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        values = dict(attrs)
        if "id" in values:
            self.ids.append(values["id"] or "")
        if tag == "script" and values.get("src"):
            self.scripts.append(values["src"] or "")


def test_catalog_markup_is_unique_and_loads_after_legacy_chat() -> None:
    inventory = MarkupInventory()
    inventory.feed(HTML.read_text(encoding="utf-8"))

    assert len(inventory.ids) == len(set(inventory.ids))
    assert [src.partition("?")[0] for src in inventory.scripts[-2:]] == [
        "./static/js/home.js",
        "./static/js/catalog.js",
    ]
    assert {
        "catalogSearch",
        "catalogFilters",
        "catalogList",
        "readerDialog",
        "readerToc",
        "qaStatus",
    } <= set(inventory.ids)
    assert "legacyCatalog" in inventory.ids


def test_catalog_uses_read_only_contract_and_renders_untrusted_values_as_text() -> None:
    javascript = CATALOG.read_text(encoding="utf-8")

    for endpoint in ("/api/catalog?", "/api/corpus-summary", "/api/documents/", "/api/provisions/"):
        assert endpoint in javascript
    assert 'fetch("/api/documents")' not in javascript
    assert '"/api/documents"' in (ROOT / "frontend" / "static" / "js" / "home.js").read_text(
        encoding="utf-8"
    )
    assert "textContent = value" in javascript
    assert "createTextNode" not in javascript
    assert '["http:", "https:"]' in javascript
    assert "interval.end_bound_state" in javascript
    assert "relation.relation_type" in javascript
    assert "relation.verification_status" in javascript
    assert 'values.set("q", query.value.trim())' in javascript
    assert "summary.qa_available !== false" in javascript
    assert "relation.source_label" in javascript and "relation.target_label" in javascript
    assert "Thông tin kiểm tra kỹ thuật" not in javascript
    assert (
        "version.domain_verification_status" in javascript
        and "version.source_reader_url" not in javascript
    )
    assert (
        'openLegacyDocument(relation.target_document_id, relation.target_provision_id || "")'
        in javascript
    )
    assert "result.document?.document_id !== activeDocument?.document_id" in javascript
    assert "result.provision?.provision_id !== provisionId" in javascript
    assert "Vị trí này không thuộc văn bản đang mở." in javascript
    css = (ROOT / "frontend" / "static" / "css" / "home.css").read_text(encoding="utf-8")
    assert ".reader-toc .toc-list { list-style: none; margin: 0; padding: 0; }" in css
    assert '.toc-item[data-depth="4"] { padding-left: 48px; }' in css


def test_catalog_ignores_stale_document_and_provision_responses() -> None:
    node = shutil.which("node")
    if node is None:
        pytest.skip("Node.js không có sẵn để kiểm tra race frontend")

    result = subprocess.run(
        [node, "-e", NODE_CATALOG_RACE_CHECK, str(CATALOG)],
        capture_output=True,
        text=True,
        check=False,
    )
    assert result.returncode == 0, result.stderr
