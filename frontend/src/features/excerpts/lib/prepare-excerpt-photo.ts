const PASSTHROUGH_TYPES = new Set(["image/jpeg", "image/png", "image/webp", "image/gif"]);
const MAX_BYTES = 8 * 1024 * 1024;
const MAX_EDGE = 2560;

export class ExcerptPhotoError extends Error {
  readonly code: "unsupported" | "too-large";

  constructor(code: "unsupported" | "too-large") {
    super(code);
    this.code = code;
  }
}

function renderJpeg(bitmap: ImageBitmap, scale: number, quality: number): Promise<Blob> {
  const canvas = document.createElement("canvas");
  canvas.width = Math.max(1, Math.round(bitmap.width * scale));
  canvas.height = Math.max(1, Math.round(bitmap.height * scale));
  const context = canvas.getContext("2d");
  if (!context) return Promise.reject(new ExcerptPhotoError("unsupported"));
  context.drawImage(bitmap, 0, 0, canvas.width, canvas.height);
  return new Promise((resolve, reject) => {
    canvas.toBlob(
      (blob) => (blob ? resolve(blob) : reject(new ExcerptPhotoError("unsupported"))),
      "image/jpeg",
      quality,
    );
  });
}

export async function prepareExcerptPhoto(file: File): Promise<File> {
  if (PASSTHROUGH_TYPES.has(file.type) && file.size > 0 && file.size <= MAX_BYTES) return file;

  let bitmap: ImageBitmap | null = null;
  try {
    bitmap = await createImageBitmap(file);
  } catch {
    bitmap = null;
  }
  if (!bitmap) throw new ExcerptPhotoError("unsupported");

  try {
    const edge = Math.max(bitmap.width, bitmap.height);
    let scale = edge > MAX_EDGE ? MAX_EDGE / edge : 1;
    let quality = 0.9;
    for (let attempt = 0; attempt < 6; attempt += 1) {
      const blob = await renderJpeg(bitmap, scale, quality);
      if (blob.size <= MAX_BYTES) {
        return new File([blob], "excerpt.jpg", { type: "image/jpeg" });
      }
      if (quality > 0.55) quality -= 0.15;
      else scale *= 0.7;
    }
    throw new ExcerptPhotoError("too-large");
  } finally {
    bitmap.close();
  }
}
