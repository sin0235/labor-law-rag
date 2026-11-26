import shutil
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).parents[2]
HOME = ROOT / "frontend" / "index.html"
HOME_JS = ROOT / "frontend" / "static" / "js" / "home.js"
NODE_CONTRACT_CHECK = r"""
const assert = require('node:assert/strict');
const fs = require('node:fs');
const vm = require('node:vm');

class Element {
  constructor(tagName = 'div') {
    Object.assign(this, { tagName, children: [], attributes: {}, listeners: {}, style: {}, dataset: {}, value: '', disabled: false });
  }
  append(...nodes) { for (const node of nodes) { node.parent = this; this.children.push(node); } }
  replaceChildren(...nodes) { this.children = []; this.append(...nodes); }
  addEventListener(name, handler) { this.listeners[name] = handler; }
  setAttribute(name, value) { this.attributes[name] = value; }
  insertBefore(node, before) {
    node.parent = this;
    const index = this.children.indexOf(before);
    this.children.splice(index < 0 ? this.children.length : index, 0, node);
  }
  remove() {
    if (!this.parent) return;
    const index = this.parent.children.indexOf(this);
    if (index >= 0) this.parent.children.splice(index, 1);
    this.parent = null;
  }
  querySelector(selector) {
    const tag = selector.toLowerCase();
    for (const child of this.children) {
      if (child.tagName === tag) return child;
      const match = child.querySelector(selector);
      if (match) return match;
    }
    return null;
  }
  querySelectorAll() { return []; }
  focus() { this.focused = true; }
  dispatchEvent(event) { this.listeners[event.type]?.(event); }
  removeAttribute(name) { delete this.attributes[name]; }
  classList = { toggle() {}, add() {}, remove() {} };
}

const ids = ['#documentSearch', '#searchInput', '#emptyState', '#chatPanel', '#chatBody',
  '#chatInput', '#chatForm', '#chatSettings', '#systemSelect', '#legalAsOf',
  '#legalTimeMode', '#legalIntervalStart', '#legalIntervalEnd',
  '#closeChat', '#suggestions', '#documents', '#documentList', '#caseFactType',
  '#caseFactDate', '#caseFactList', '#addCaseFact', '#chatHistory', '#chatSearch',
  '#historyStatus', '#newChat', '#chatTitle', '#toggleChatSettings', '#top', '#about', '#aboutTitle',
  '#chatWelcome', '#toggleHistory', '#hideHistory', '#historyBackdrop', '#expandChat'];
const elements = Object.fromEntries(ids.map((id) => [id, new Element()]));
for (const id of ['#legalAsOf', '#legalIntervalStart', '#legalIntervalEnd']) elements[id].parentElement = new Element('label');
const sendButton = new Element('button');
elements['#chatForm'].querySelector = () => sendButton;
elements['#chatSettings'].querySelectorAll = () => ['#systemSelect', '#legalAsOf', '#legalTimeMode', '#legalIntervalStart', '#legalIntervalEnd', '#caseFactType', '#caseFactDate', '#addCaseFact'].map((id) => elements[id]);
const bubble = new Element('button');
bubble.dataset.quickChat = '';
const chatNavigation = new Element('button');
const documentListeners = {};
const document = {
  body: new Element(),
  querySelector: (selector) => selector === '.portal-hero' ? null : selector === '.chat-fab' ? bubble : elements[selector] || new Element(),
  querySelectorAll: (selector) => selector === '[data-open-chat]' ? [bubble, chatNavigation] : [],
  createElement: (tag) => new Element(tag),
  addEventListener(name, handler) { documentListeners[name] = handler; },
};
let response = {
  answer: '<img src=x onerror=alert(1)>', status: 'PARTIAL',
  reason_code: 'PARTIAL_EVIDENCE', coverage: 'PARTIAL', answer_kind: 'SOURCE_EXCERPTS', system: 'B0',
  legal_as_of: [{ issue_id: 'issue-1', legal_as_of: '2024-01-01', legal_interval: null },
    { issue_id: 'issue-2', legal_as_of: null, legal_interval: { start: '2024-02-01', end: '2024-03-01' } }],
  evidence: [{ evidence_id: 'e-1', text: '<script>alert(1)</script>', source_window: { word_start: 12, word_end: 13, total_words: 28 } }],
  citations: [{ evidence_id: 'e-1', label: 'Nguồn', source_url: 'https://vbpl.example/doc' },
    { evidence_id: 'e-1', label: 'Không an toàn', source_url: 'javascript:alert(1)' }],
  evidence_path: [{ path_id: 'path-1', issue_ids: ['issue-1'], evidence_ids: ['e-1', 'e-2'], edge_ids: ['edge-1'], relation_types: ['REFERENCES'] }],
};
const requests = [];
let terminalMode = 'result';
const storage = new Map();
const window = { addEventListener() {}, prompt: () => "Tên mới", confirm: () => true, setInterval, clearInterval };
const sandbox = {
  window, Event, crypto: require("node:crypto").webcrypto,
  localStorage: { getItem: (key) => storage.get(key) ?? null, setItem: (key, value) => storage.set(key, value) },
  document, URL, URLSearchParams, JSON, Array, String, TextDecoder,
  location: { search: '?ask=' + encodeURIComponent('Giải thích Điều 1'), pathname: '/', _hash: '#chat', get hash() { return this._hash; }, set hash(value) { this._hash = value.startsWith('#') ? value : '#' + value; } },
  history: { replaceState(_state, _title, path) { assert.equal(path, '/#chat'); } },
  fetch: async (url, init) => {
    if (url === '/api/documents') return { ok: true, json: async () => ({ documents: [
      { document_number: '45/2019/QH14', title: 'Bộ luật Lao động', source_url: 'https://vbpl.example/source' },
    ] }) };
    assert.equal(elements['#systemSelect'].disabled, true);
    requests.push({ url, init });
    const encode = (event) => new TextEncoder().encode(JSON.stringify(event) + '\n');
    const draft = encode({ draft: 'Bản nháp <script>Tiếng Việt</script>' });
    const chunks = [encode({ status: 'PROCESSING' }), encode({ stage: 'RETRIEVAL' }),
      draft.slice(0, 25), draft.slice(25), encode({ stage: 'VERIFICATION' }),
      encode({ stage: 'REPAIR' }), encode({ draft: 'Bản sửa đang sinh' }),
      ...(terminalMode === 'truncated' ? [] : [encode(terminalMode === 'error'
        ? { error: { detail: 'Lỗi xử lý streaming.' } } : { result: response })])];
    let reads = 0;
    return {
      ok: true, status: 200,
      headers: { get: () => 'application/x-ndjson' },
      body: { getReader: () => ({
        read: async () => {
          const pending = elements['#chatBody'].children.at(-1);
          const text = (node) => [node.textContent || '', ...node.children.map(text)].join(' ');
          if (reads === 2) {
            assert.match(text(pending), /Đang tra cứu/);
            assert.match(text(pending), /Tra cứu .*Chuẩn bị căn cứ .*Soạn trả lời .*Đối chiếu/);
          }
          if (reads === 4) {
            assert.match(text(pending), /Bản nháp <script>Tiếng Việt<\/script>/);
            assert.match(text(pending), /chưa kiểm chứng/);
            assert.doesNotMatch(storage.get('lexi.conversations.v1'), /Bản nháp <script>/);
          }
          if (reads === 5) assert.match(text(pending), /Đang đối chiếu câu trả lời với nguồn/);
          if (reads === 6) {
            assert.match(text(pending), /Đang điều chỉnh/);
            assert.doesNotMatch(text(pending), /Bản nháp <script>/);
          }
          reads++;
          return chunks.length ? { value: chunks.shift(), done: false } : { done: true };
        },
        cancel: async () => {},
      }) },
    };
  },
};
vm.runInNewContext(fs.readFileSync(process.argv[1], 'utf8'), sandbox);
assert.equal(elements['#chatInput'].value, 'Giải thích Điều 1');
assert.equal(elements['#chatPanel'].hidden, false);
assert.equal(requests.length, 0, 'opening a question must not submit it');
assert.equal(elements['#chatPanel'].dataset.empty, 'true');
elements['#toggleHistory'].listeners.click();
assert.equal(elements['#toggleHistory'].attributes['aria-expanded'], 'true');
assert.equal(elements['#chatSearch'].focused, true);
elements['#hideHistory'].listeners.click();
assert.equal(elements['#toggleHistory'].attributes['aria-expanded'], 'false');
elements['#suggestions'].listeners.click({ target: { closest: () => ({
  dataset: { question: 'Câu hỏi gợi ý' }, textContent: 'Nhãn và mô tả hiển thị',
}) } });
assert.equal(elements['#chatInput'].value, 'Câu hỏi gợi ý');
assert.equal(requests.length, 0);
sandbox.location.hash = '#documents';
vm.runInNewContext('showPage()', sandbox);
bubble.listeners.click();
assert.equal(sandbox.location.hash, '#documents', 'quick chat must keep the current page');
assert.equal(elements['#chatPanel'].hidden, false);
assert.equal(elements['#chatPanel'].dataset.mode, 'popup');
elements['#toggleChatSettings'].listeners.click();
assert.equal(elements['#chatSettings'].hidden, false);
assert.equal(elements['#toggleChatSettings'].attributes['aria-expanded'], 'true');
documentListeners.keydown({ key: 'Escape' });
assert.equal(elements['#chatSettings'].hidden, true);
assert.equal(elements['#chatPanel'].hidden, false, 'Escape closes settings before the chat');
assert.equal(elements['#toggleChatSettings'].focused, true);
elements['#toggleChatSettings'].listeners.click();
elements['#toggleChatSettings'].listeners.click();
assert.equal(elements['#chatSettings'].hidden, true);

assert.equal(elements['#top'].hidden, false);
assert.equal(elements['#expandChat'].hidden, false);
assert.equal(bubble.attributes['aria-expanded'], 'true');
elements['#closeChat'].listeners.click();
assert.equal(elements['#chatPanel'].hidden, true);
assert.equal(sandbox.location.hash, '#documents');
bubble.listeners.click();
elements['#expandChat'].listeners.click();
assert.equal(sandbox.location.hash, '#chat');
assert.equal(elements['#chatPanel'].dataset.mode, 'page');
assert.equal(elements['#chatInput'].value, 'Câu hỏi gợi ý');
elements['#toggleChatSettings'].listeners.click();
assert.equal(elements['#chatSettings'].hidden, false);
elements['#closeChat'].listeners.click();
chatNavigation.listeners.click();
assert.equal(elements['#chatSettings'].hidden, true);
assert.equal(sandbox.location.hash, '#chat');
assert.equal(elements['#chatPanel'].dataset.mode, 'page');

(async () => {
  const submit = () => elements['#chatForm'].listeners.submit({ preventDefault() {} });
  elements['#chatInput'].value = 'Câu hỏi B0';
  elements['#systemSelect'].value = 'b0';
  const firstRequest = submit();
  assert.equal(elements['#newChat'].disabled, true);
  assert.equal(elements['#chatPanel'].dataset.empty, 'false');
  elements['#newChat'].listeners.click();
  assert.equal(JSON.parse(storage.get('lexi.conversations.v1')).length, 1);
  await firstRequest;
  assert.equal(elements['#newChat'].disabled, false);
  assert.equal(requests[0].url, '/api/ask');
  assert.equal(requests[0].init.method, 'POST');
  assert.equal(requests[0].init.headers.Accept, 'application/x-ndjson');
  assert.deepEqual(JSON.parse(requests[0].init.body), {
    question: 'Câu hỏi B0', system: 'b0', legal_as_of: null, legal_interval: null,
    case_facts: [],
  });
  assert.equal(elements['#systemSelect'].disabled, false);
  assert.equal(elements['#documentList'].children.length, 1);
  elements['#searchInput'].value = 'không khớp';
  elements['#searchInput'].listeners.input();
  assert.equal(elements['#documentList'].children[0].hidden, true);
  elements['#searchInput'].value = '45/2019';
  elements['#searchInput'].listeners.input();
  assert.equal(elements['#documentList'].children[0].hidden, false);

  const flatten = (node) => [node.textContent || '', ...node.children.map(flatten)].join(' ');
  let rendered = flatten(elements['#chatBody']);
  assert.doesNotMatch(rendered, /Bản sửa đang sinh|Bản nháp <script>/);
  assert.match(rendered, /2024-01-01/);
  assert.match(rendered, /2024-02-01 – 2024-03-01/);
  assert.match(rendered, /<img src=x onerror=alert\(1\)>/);
  assert.match(rendered, /Trích nguồn một phần/);
  assert.match(rendered, /Phạm vi nguồn do mô hình tự đánh giá/);
  assert.match(rendered, /Chưa xác minh hiệu lực tại thời điểm tra cứu/);
  assert.match(rendered, /Trích nguyên văn nguồn, chưa kết luận áp dụng cho vụ việc/);
  assert.match(rendered, /một đoạn của Điều/);
  assert.doesNotMatch(rendered, /Đã trả lời/);
  const sufficientExcerpt = { ...response, status: 'ANSWERED', coverage: 'SUFFICIENT',
    evidence: [], citations: [], evidence_path: [] };
  sandbox.appendAskResponse(sufficientExcerpt);
  assert.match(flatten(elements['#chatBody']), /Trích nguồn theo câu hỏi/);
  assert.doesNotMatch(flatten(elements['#chatBody']), /Đã trả lời/);
  assert.match(rendered, /<script>alert\(1\)<\/script>/);
  assert.match(rendered, /Căn cứ 1 —\[dẫn chiếu\]→ Căn cứ liên quan/);
  assert.match(rendered, /Mối liên hệ giữa các căn cứ/);
  assert.doesNotMatch(rendered, /edge-1|path-1|issue-1|REFERENCES/);
  const links = [];
  const visit = (node) => { if (node.tagName === 'a') links.push(node); node.children.forEach(visit); };
  visit(elements['#chatBody']);
  assert.equal(links.length, 1);
  assert.equal(links[0].href, 'https://vbpl.example/doc');
  assert.equal(links[0].rel, 'noopener noreferrer');

  response = { answer: 'Đã trả lời', status: 'ANSWERED', system: 'C1', legal_as_of: '2024-03-01', evidence: [], citations: [], evidence_path: [] };
  elements['#chatInput'].value = 'Câu hỏi C1';
  elements['#systemSelect'].value = 'c1';
  elements['#legalAsOf'].value = '2024-03-01';
  await submit();
  assert.deepEqual(JSON.parse(requests[1].init.body), {
    question: 'Câu hỏi C1', system: 'c1', legal_as_of: '2024-03-01', legal_interval: null, case_facts: [],
  });
  rendered = flatten(elements['#chatBody']);
  assert.match(rendered, /Thời điểm tra cứu: 2024-03-01/);
  elements['#legalTimeMode'].value = 'interval';
  elements['#legalTimeMode'].listeners.change();
  assert.equal(elements['#legalAsOf'].parentElement.hidden, true);
  assert.equal(elements['#legalIntervalStart'].required, true);
  elements['#legalIntervalStart'].value = '2024-01-01';
  elements['#legalIntervalEnd'].value = '2024-03-01';
  elements['#legalIntervalStart'].listeners.change();
  assert.equal(elements['#legalIntervalEnd'].min, '2024-01-01');
  response = { ...response, legal_as_of: null, legal_interval: { start: '2024-01-01', end: '2024-03-01' } };
  elements['#chatInput'].value = 'Câu hỏi lịch sử';
  await submit();
  assert.deepEqual(JSON.parse(requests[2].init.body), {
    question: 'Câu hỏi lịch sử', system: 'c1', legal_as_of: null,
    legal_interval: { start: '2024-01-01', end: '2024-03-01' }, case_facts: [],
  });
  assert.match(flatten(elements['#chatBody']), /2024-01-01 – 2024-03-01/);
  elements['#legalIntervalStart'].value = '2024-04-01';
  elements['#chatInput'].value = 'Khoảng sai';
  await submit();
  assert.equal(requests.length, 3);
  elements['#legalTimeMode'].value = 'date';
  elements['#caseFactType'].value = 'CONTRACT_SIGNED';
  elements['#caseFactDate'].value = '2020-01-02';
  elements['#addCaseFact'].listeners.click();
  elements['#chatInput'].value = 'Hỏi theo mốc sự kiện';
  await submit();
  assert.deepEqual(JSON.parse(requests[3].init.body).case_facts, [
    { case_fact_id: 'event-1', type: 'CONTRACT_SIGNED', value: '2020-01-02' },
  ]);
  const saved = JSON.parse(storage.get('lexi.conversations.v1'));
  assert.equal(saved.length, 1);
  assert.equal(saved[0].messages.length, 8);
  assert.equal(saved[0].messages[1].result.answer, '<img src=x onerror=alert(1)>');
  assert.deepEqual(saved[0].messages[1].result.evidence[0].source_window, { word_start: 12, word_end: 13, total_words: 28 });
  assert.equal(elements['#top'].hidden, true);
  sandbox.location.hash = '#about';
  vm.runInNewContext('showPage()', sandbox);
  assert.equal(elements['#chatPanel'].hidden, true);
  assert.equal(elements['#about'].hidden, false);
  elements['#newChat'].listeners.click();
  assert.equal(JSON.parse(storage.get('lexi.conversations.v1')).length, 2);
  assert.equal(elements['#chatInput'].value, '');
  assert.equal(elements['#chatPanel'].dataset.empty, 'true');
  assert.equal(elements['#legalAsOf'].value, '');
  assert.equal(elements['#caseFactList'].children.length, 0);
  elements['#chatHistory'].children[1].children[0].listeners.click();
  assert.equal(elements['#legalAsOf'].value, '2024-03-01');
  assert.equal(elements['#caseFactList'].children.length, 1);
  assert.match(flatten(elements['#chatBody']), /<img src=x onerror=alert\(1\)>/);
  elements['#chatInput'].value = 'Bản nháp';
  elements['#chatInput'].listeners.input();
  elements['#chatHistory'].children[1].children[1].listeners.click();
  assert.equal(JSON.parse(storage.get('lexi.conversations.v1'))[1].title, 'Tên mới');
  elements['#chatHistory'].children[0].children[0].listeners.click();
  elements['#chatHistory'].children[1].children[0].listeners.click();
  assert.equal(elements['#chatInput'].value, 'Bản nháp');
  elements['#chatHistory'].children[0].children[2].listeners.click();
  assert.equal(JSON.parse(storage.get('lexi.conversations.v1')).length, 1);
  elements['#chatSearch'].value = 'không có';
  elements['#chatSearch'].listeners.input();
  assert.match(flatten(elements['#chatHistory']), /Không tìm thấy/);
  elements['#chatSearch'].value = '';
  sandbox.location.search = '';
  const reloaded = { ...sandbox, history: { replaceState() {} } };
  vm.runInNewContext(fs.readFileSync(process.argv[1], 'utf8'), reloaded);
  assert.equal(elements['#chatInput'].value, 'Bản nháp');
  assert.match(flatten(elements['#chatBody']), /<img src=x onerror=alert\(1\)>/);
  storage.set('lexi.conversations.v1', '{bad json');
  vm.runInNewContext(fs.readFileSync(process.argv[1], 'utf8'), { ...sandbox, history: { replaceState() {} } });
  assert.match(elements['#historyStatus'].textContent, /Không đọc được lịch sử/);
  const unavailableStorage = { getItem() { throw new Error('blocked'); }, setItem() { throw new Error('full'); } };
  vm.runInNewContext(fs.readFileSync(process.argv[1], 'utf8'), { ...sandbox, localStorage: unavailableStorage, history: { replaceState() {} } });
  elements['#newChat'].listeners.click();
  assert.match(elements['#historyStatus'].textContent, /Không lưu được lịch sử/);
  response = { answer: 'Mô hình trả lời đang không khả dụng.', status: 'RUN_FAILURE',
    reason_code: 'GENERATOR_UNAVAILABLE', system: 'B0', legal_as_of: null,
    evidence: [], citations: [], evidence_path: [] };
  elements['#chatInput'].value = 'Câu hỏi khi model gặp lỗi';
  await submit();
  rendered = flatten(elements['#chatBody']);
  assert.match(rendered, /Chưa xử lý được câu hỏi/);
  assert.match(rendered, /Mô hình trả lời đang không khả dụng/);
  assert.doesNotMatch(rendered, /Chưa đủ căn cứ/);

  for (const mode of ['error', 'truncated']) {
    terminalMode = mode;
    elements['#chatInput'].value = 'Hỏi khi stream bị lỗi';
    await submit();
    rendered = flatten(elements['#chatBody']);
    assert.doesNotMatch(rendered, /Bản sửa đang sinh|Bản nháp <script>/);
    assert.match(rendered, mode === 'error' ? /Lỗi xử lý streaming/ : /Kết nối đã đóng/);
    assert.doesNotMatch(storage.get('lexi.conversations.v1'), /Bản sửa đang sinh|Bản nháp <script>/);
    assert.equal(elements['#systemSelect'].disabled, false);
  }

})().catch((error) => { console.error(error); process.exitCode = 1; });
"""


def test_frontend_home_posts_selected_system_and_renders_safe_api_response() -> None:
    html = HOME.read_text(encoding="utf-8")
    javascript = HOME_JS.read_text(encoding="utf-8")

    assert "Trợ lý pháp luật" in html
    assert "./static/img/logo.svg" in html
    assert "./static/img/logo-without-text.svg" in html
    assert "data-open-chat" in html
    assert 'id="chatPanel"' in html
    assert 'id="systemSelect"' in html
    assert 'value="c1" selected' in html
    assert 'value="b0"' in html
    assert 'id="legalAsOf" name="legal_as_of" type="date"' in html
    assert 'id="caseFactType"' in html
    assert 'id="caseFactDate"' in html
    assert "schema API" not in html
    assert "https://vbpl.vn/" in html
    assert "Bộ Tư pháp" not in html
    assert 'fetch("/api/ask"' in javascript
    assert "system: systemSelect.value" in javascript
    assert "case_facts: caseFacts.map" in javascript
    assert "caseFacts.push" in javascript
    assert "legal_interval: legalTimeMode.value" in javascript
    assert "text.textContent = evidence.text" in javascript
    assert "new URL(value)" in javascript
    assert '["http:", "https:"]' in javascript
    assert 'link.rel = "noopener noreferrer"' in javascript
    assert "setPending(true)" in javascript


def test_frontend_javascript_request_and_response_contract() -> None:
    node = shutil.which("node")
    if node is None:
        pytest.skip("Node.js không có sẵn để chạy kiểm tra hành vi frontend")

    subprocess.run(
        [node, "-e", NODE_CONTRACT_CHECK, str(HOME_JS)],
        check=True,
        capture_output=True,
        text=True,
    )
