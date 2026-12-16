export const MAX_IMAGE_EDGE = 1600;
export const MAX_CHAT_IMAGES = 3;

export function readFileAsDataUrl(file: File): Promise<string> {
  return new Promise((resolve, reject) => {
    const reader = new FileReader();
    reader.onload = () => resolve(String(reader.result));
    reader.onerror = () => reject(new Error('The image could not be read.'));
    reader.readAsDataURL(file);
  });
}

/** Resize a large image in the browser before it is uploaded. */
export async function prepareImage(file: File): Promise<{ mime: string; data: string; name: string }> {
  if (!file.type.startsWith('image/')) throw new Error('Please attach an image file.');
  if (file.size > 15 * 1024 * 1024) throw new Error('The image is larger than 15 MB.');
  const dataUrl = await readFileAsDataUrl(file);
  if (file.size < 400 * 1024 || file.type === 'image/gif') {
    return { mime: file.type, data: dataUrl.split(',')[1] || '', name: file.name };
  }
  try {
    const image = await loadImage(dataUrl);
    const scale = Math.min(1, MAX_IMAGE_EDGE / Math.max(image.width, image.height));
    if (scale === 1) return { mime: file.type, data: dataUrl.split(',')[1] || '', name: file.name };
    const canvas = document.createElement('canvas');
    canvas.width = Math.round(image.width * scale);
    canvas.height = Math.round(image.height * scale);
    const context = canvas.getContext('2d');
    if (!context) return { mime: file.type, data: dataUrl.split(',')[1] || '', name: file.name };
    context.drawImage(image, 0, 0, canvas.width, canvas.height);
    const compressed = canvas.toDataURL('image/jpeg', 0.86);
    return { mime: 'image/jpeg', data: compressed.split(',')[1] || '', name: file.name };
  } catch {
    return { mime: file.type, data: dataUrl.split(',')[1] || '', name: file.name };
  }
}

function loadImage(src: string): Promise<HTMLImageElement> {
  return new Promise((resolve, reject) => {
    const image = new Image();
    image.onload = () => resolve(image);
    image.onerror = () => reject(new Error('The image could not be decoded.'));
    image.src = src;
  });
}
