"""Kiểm tra hình học lụa và vòng đời chuyển động trang chủ."""

import shutil
import subprocess
from pathlib import Path

import pytest


def test_ribbon_geometry_and_motion_preferences():
    node = shutil.which("node")
    if node is None:
        pytest.skip("Node.js không có sẵn")
    script = Path(__file__).parents[2] / "frontend/static/js/ribbons.js"
    check = r"""
const assert = require('node:assert/strict');
const fs = require('node:fs');
const vm = require('node:vm');
class Element {
  constructor() { this.attributes = {}; this.children = []; }
  setAttribute(name, value) { this.attributes[name] = value; }
  append(...nodes) { this.children.push(...nodes); }
}
const svg = new Element(), sheen = new Element();
let fallbackRemoved = false, intersection, nextFrame = 0;
svg.closest = () => new Element();
svg.querySelector = selector => selector === '#silkSheen' ? sheen : { remove() {fallbackRemoved = true;} };
const frames = new Map(), events = {};
const reduced = {matches: false, addEventListener: (_, fn) => {events.reduced = fn;} };
const document = {hidden: false, querySelector: () => svg, createElementNS: () => new Element(),
  addEventListener: (name, fn) => {events[name] = fn;} };
vm.runInNewContext(fs.readFileSync(process.argv[1], 'utf8'), {document, Math, Object, String,
  matchMedia: () => reduced,
  requestAnimationFrame: fn => { frames.set(++nextFrame, fn); return nextFrame; },
  cancelAnimationFrame: id => frames.delete(id),
  IntersectionObserver: class { constructor(fn) {intersection = fn;} observe() {} },
});
assert.ok(fallbackRemoved);
assert.equal(svg.children.length, 3);
assert.equal(frames.size, 1);
const paths = () => svg.children.flatMap(group => group.children).map(path => path.attributes.d);
assert.ok(paths().every(d => d && !/NaN|Infinity/.test(d)));
const first = paths();
function step(timestamp) {
  const [id, callback] = frames.entries().next().value;
  frames.delete(id); callback(timestamp);
}
step(0); step(1000 / 60); step(2000 / 60);
assert.notDeepEqual(paths(), first, 'thân lụa phải thay hình, không chỉ dịch chuyển cả lớp');
document.hidden = true; events.visibilitychange(); assert.equal(frames.size, 0);
document.hidden = false; events.visibilitychange(); assert.equal(frames.size, 1);
intersection([{isIntersecting: false}]); assert.equal(frames.size, 0);
intersection([{isIntersecting: true}]); assert.equal(frames.size, 1);
reduced.matches = true; events.reduced(); assert.equal(frames.size, 0);
const still = paths(); events.reduced(); assert.deepEqual(paths(), still);
reduced.matches = false; events.reduced(); assert.equal(frames.size, 1);
step(1000000); step(1000016);
assert.ok(paths().every(d => d && !/NaN|Infinity/.test(d)));
"""
    result = subprocess.run(
        [node, "-e", check, str(script)], capture_output=True, text=True, check=False
    )
    assert result.returncode == 0, result.stderr
