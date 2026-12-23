// Upload helper for the admin area: checks the file before it is sent and shrinks big photos in the
// browser, because Vercel rejects uploads over about 4.5 MB. The server checks everything again.
(() => {
  const MAX_BYTES = 4000000;
  const MAX_SIDE = 2000;

  function note(input, text) {
    let el = input.closest('label, div').querySelector('.file-msg');
    if (!el) {
      el = document.createElement('small');
      el.className = 'file-msg';
      input.insertAdjacentElement('afterend', el);
    }
    el.textContent = text || '';
    el.hidden = !text;
  }

  async function shrink(file) {
    if (!/^image\/(jpeg|png|webp)$/.test(file.type)) return file;
    let bitmap;
    try {
      bitmap = await createImageBitmap(file);
    } catch (e) {
      return file; // let the server decide
    }
    const scale = Math.min(1, MAX_SIDE / Math.max(bitmap.width, bitmap.height));
    if (scale === 1 && file.size <= 1500000) {
      bitmap.close();
      return file;
    }
    const canvas = document.createElement('canvas');
    canvas.width = Math.max(1, Math.round(bitmap.width * scale));
    canvas.height = Math.max(1, Math.round(bitmap.height * scale));
    canvas.getContext('2d').drawImage(bitmap, 0, 0, canvas.width, canvas.height);
    bitmap.close();
    const type = file.type === 'image/png' ? 'image/webp' : 'image/jpeg';
    const blob = await new Promise((resolve) => canvas.toBlob(resolve, type, 0.86));
    if (!blob || (scale === 1 && blob.size >= file.size)) return file;
    const ext = blob.type === 'image/webp' ? 'webp' : blob.type === 'image/png' ? 'png' : 'jpg';
    return new File([blob], file.name.replace(/\.[^.]+$/, '') + '.' + ext, { type: blob.type });
  }

  document.addEventListener('change', async (event) => {
    const input = event.target;
    if (!(input instanceof HTMLInputElement) || input.type !== 'file' || !input.dataset.media) return;
    const file = input.files && input.files[0];
    note(input, '');
    if (!file) return;

    const allowVideo = input.dataset.media.includes('video');
    let out = file;
    if (file.type.startsWith('image/')) {
      out = await shrink(file);
    } else if (!(allowVideo && /^video\/(mp4|webm)$/.test(file.type))) {
      note(input, allowVideo ? 'Use a JPG, PNG or WebP photo, or an MP4 or WebM video.' : 'Use a JPG, PNG or WebP photo.');
      input.value = '';
      return;
    }

    if (out.size > MAX_BYTES) {
      const mb = (out.size / 1e6).toFixed(1);
      note(input, `This file is ${mb} MB and the limit is 4 MB.` + (allowVideo && file.type.startsWith('video/') ? ' For longer videos, paste a YouTube or Vimeo link in the project details.' : ''));
      input.value = '';
      return;
    }
    if (out !== file) {
      const transfer = new DataTransfer();
      transfer.items.add(out);
      input.files = transfer.files;
    }
  });
})();