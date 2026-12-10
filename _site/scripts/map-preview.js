(function () {
  const dialog = document.getElementById('map-preview');
  if (!dialog || typeof dialog.showModal !== 'function') return;

  const heading = dialog.querySelector('#map-preview-title');
  const fullMapLink = dialog.querySelector('.map-preview-full');
  const closeButton = dialog.querySelector('.map-preview-close');
  const frame = dialog.querySelector('.map-preview-frame');
  const mapPath = new URL(dialog.dataset.mapUrl, document.baseURI).pathname;
  let opener;
  let pressedBackdrop = false;

  function isBackdrop(event) {
    if (event.target !== dialog) return false;

    // The browser reports backdrop events on the dialog itself.
    const { left, right, top, bottom } = dialog.getBoundingClientRect();
    return event.clientX < left || event.clientX > right ||
      event.clientY < top || event.clientY > bottom;
  }

  document.addEventListener('click', event => {
    const link = event.target.closest('a[data-map-preview]');
    if (!link || event.defaultPrevented || event.button !== 0 ||
        event.altKey || event.ctrlKey || event.metaKey || event.shiftKey) return;

    const mapUrl = new URL(link.href);
    if (mapUrl.origin !== window.location.origin || mapUrl.pathname !== mapPath) return;

    event.preventDefault();
    opener = link;
    heading.textContent = link.dataset.mapTitle || 'Map preview';
    fullMapLink.href = mapUrl.href;
    const previewUrl = new URL(frame.dataset.src, document.baseURI);
    previewUrl.search = mapUrl.search;
    dialog.showModal();
    frame.src = previewUrl.href;
  });

  closeButton.addEventListener('click', () => dialog.close());
  dialog.addEventListener('pointerdown', event => {
    pressedBackdrop = isBackdrop(event);
  });
  dialog.addEventListener('click', event => {
    if (pressedBackdrop && isBackdrop(event)) dialog.close();
    pressedBackdrop = false;
  });
  frame.addEventListener('load', () => {
    // Key events inside the same-origin frame do not reach the parent dialog.
    frame.contentDocument?.addEventListener('keydown', event => {
      if (event.key !== 'Escape' || !dialog.open) return;
      event.preventDefault();
      dialog.close();
    });
  });
  dialog.addEventListener('close', () => {
    if (dialog.open) return;
    pressedBackdrop = false;
    frame.removeAttribute('src');
    opener?.focus({ preventScroll: true });
    opener = null;
  });
}());
