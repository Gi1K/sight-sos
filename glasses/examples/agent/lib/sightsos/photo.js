// 서버 `capture` 명령 → 사진 한 장 → `POST /api/photo` (docs/03_CONTRACTS.md §4.2, multipart).
// 촬영은 레시피와 같은 방식: 페이지가 <camera>를 띄우고 0.7초 예열 뒤 wx.media.createCameraContext().takePhoto().

const MAX_PHOTO_BYTES = 8 * 1024 * 1024;

export function toBytes(data) {
  if (!data) return new Uint8Array(0);
  if (ArrayBuffer.isView(data))
    return new Uint8Array(data.buffer, data.byteOffset, data.byteLength);
  return new Uint8Array(data);
}

export function photoType(bytes) {
  if (bytes[0] === 0xff && bytes[1] === 0xd8 && bytes[2] === 0xff) return 'image/jpeg';
  if (bytes[0] === 0x89 && bytes[1] === 0x50 && bytes[2] === 0x4e && bytes[3] === 0x47)
    return 'image/png';
  if (
    bytes[0] === 0x52 &&
    bytes[1] === 0x49 &&
    bytes[2] === 0x46 &&
    bytes[3] === 0x46 &&
    bytes[8] === 0x57 &&
    bytes[9] === 0x45 &&
    bytes[10] === 0x42 &&
    bytes[11] === 0x50
  )
    return 'image/webp';
  return null;
}

// Ink can return PNG or WebP. The situation-card contract takes an actual JPEG.
export async function jpegBytes(bytes) {
  const type = photoType(bytes);
  if (type === 'image/jpeg') return bytes;
  if (!type) throw new Error('unsupported photo format');
  const bitmap = await createImageBitmap(new Blob([bytes], { type }));
  try {
    const blob = await createImageBlob(bitmap, { type: 'image/jpeg', quality: 0.9 });
    const encoded = toBytes(await blob.arrayBuffer());
    if (photoType(encoded) !== 'image/jpeg' || encoded.length > MAX_PHOTO_BYTES)
      throw new Error('invalid JPEG');
    return encoded;
  } finally {
    bitmap.close();
  }
}

/** 카메라 미리보기가 이미 떠 있다고 가정하고 한 장 찍는다. @returns {Promise<{bytes: Uint8Array, capturedAt: number}>} */
export async function takeStill(wx, { quality = 'high' } = {}) {
  const camera = wx && wx.media && wx.media.createCameraContext && wx.media.createCameraContext();
  if (!camera || !camera.takePhoto) throw new Error('camera unavailable');
  const photo = await camera.takePhoto({ quality, enableSystemPreview: false });
  const capturedAt = Date.now(); // 셔터 직후 시각 (계약: captured_at)
  const bytes = toBytes(photo && photo.data);
  if (!bytes.length) throw new Error('empty photo');
  if (bytes.length > MAX_PHOTO_BYTES) throw new Error('photo too large');
  return { bytes: await jpegBytes(bytes), capturedAt };
}

export async function uploadPhoto({
  backendURL,
  token,
  requestId,
  capturedAt,
  bytes,
  signal,
  source = 'rokid_camera',
  fetchImpl = globalThis.fetch,
}) {
  const type = 'image/jpeg';
  const form = new FormData();
  form.append('request_id', String(requestId));
  form.append('captured_at', String(capturedAt));
  form.append('source', source);
  form.append('file', new File([bytes], 'photo.jpg', { type }));
  const url = `${String(backendURL).replace(/\/+$/, '')}/api/photo`;
  const res = await fetchImpl(url, {
    method: 'POST',
    headers: { 'X-Glasses-Token': token || '', 'ngrok-skip-browser-warning': '1' },
    body: form,
    signal,
  });
  if (!res.ok) throw new Error(`upload HTTP ${res.status}`);
  const result = await res.json();
  if (result?.ok !== true) throw new Error('photo not accepted');
  return result;
}
