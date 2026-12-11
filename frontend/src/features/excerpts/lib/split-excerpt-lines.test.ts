import assert from "node:assert/strict";
import { test } from "node:test";

import { splitExcerptLines } from "./split-excerpt-lines.ts";

test("splits Chinese sentences after their ending punctuation", () => {
  assert.deepEqual(splitExcerptLines("人生就像一场旅行。不必在乎目的地！你在乎什么？"), [
    "人生就像一场旅行。",
    "不必在乎目的地！",
    "你在乎什么？",
  ]);
});

test("splits on newlines", () => {
  assert.deepEqual(splitExcerptLines("第一行\n第二行\r\n第三行"), ["第一行", "第二行", "第三行"]);
});

test("keeps a decimal number in one piece", () => {
  assert.deepEqual(splitExcerptLines("3.14"), ["3.14"]);
  assert.deepEqual(splitExcerptLines("圆周率约为3.14。它是无理数."), [
    "圆周率约为3.14。",
    "它是无理数.",
  ]);
});

test("drops blank pieces and pieces under two characters", () => {
  assert.deepEqual(splitExcerptLines("啊\n\n   \n\u3000\n真好！"), ["真好！"]);
});

test("keeps closing quotes with their sentence", () => {
  assert.deepEqual(splitExcerptLines("“你来了？”他问。"), ["“你来了？”", "他问。"]);
  assert.deepEqual(splitExcerptLines("Stay hungry. Stay foolish!"), [
    "Stay hungry.",
    "Stay foolish!",
  ]);
});
