import assert from "node:assert/strict";
import { test } from "node:test";

import { ExcerptPhotoError, prepareExcerptPhoto } from "./prepare-excerpt-photo.ts";

test("keeps a small jpeg without re-encoding", async () => {
  const file = new File([new Uint8Array(32)], "page.jpg", { type: "image/jpeg" });
  assert.equal(await prepareExcerptPhoto(file), file);
});

test("rejects an empty file", async () => {
  const file = new File([], "page.jpg", { type: "image/jpeg" });
  await assert.rejects(() => prepareExcerptPhoto(file), ExcerptPhotoError);
});
