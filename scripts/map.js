(function () {
  const viewer = document.getElementById('world-map');
  const viewport = document.getElementById('world-map-viewport');
  const canvas = document.getElementById('world-map-canvas');
  const context = canvas.getContext('2d');
  const status = document.getElementById('world-map-status');
  if (!context) {
    status.textContent = 'This browser cannot display the map viewer.';
    return;
  }

  const zoomIn = document.querySelector('[data-map-action="zoom-in"]');
  const zoomOut = document.querySelector('[data-map-action="zoom-out"]');
  const fitMap = document.querySelector('[data-map-action="fit"]');
  const zoomReadout = document.getElementById('world-map-zoom');
  const padding = 12;
  const maxZoom = 10;
  const zoomStep = 1.4;
  const pointers = new Map();
  const tiles = new Map();
  let map;
  let imageRoot;
  let overview;
  let width = 0;
  let height = 0;
  let pixelRatio = 1;
  let fitScale = 1;
  let scale = 1;
  let offsetX = 0;
  let offsetY = 0;
  let frame = 0;

  function clamp(value, minimum, maximum) {
    return Math.max(minimum, Math.min(value, maximum));
  }

  function constrainAxis(offset, extent, available) {
    if (extent <= available - 2 * padding) return (available - extent) / 2;
    return clamp(offset, available - extent - padding, padding);
  }

  function scheduleDraw() {
    if (!frame) frame = requestAnimationFrame(draw);
  }

  function updateView() {
    offsetX = constrainAxis(offsetX, map.width * scale, width);
    offsetY = constrainAxis(offsetY, map.height * scale, height);
    const zoom = scale / fitScale;
    zoomIn.disabled = zoom >= maxZoom - 0.001;
    zoomOut.disabled = zoom <= 1.001;
    zoomReadout.value = `${Math.round(zoom * 100)}%`;
    scheduleDraw();
  }

  function moveView(nextScale, fromX, fromY, toX = fromX, toY = fromY) {
    if (!overview) return;
    nextScale = clamp(nextScale, fitScale, fitScale * maxZoom);
    const ratio = nextScale / scale;
    offsetX = toX - (fromX - offsetX) * ratio;
    offsetY = toY - (fromY - offsetY) * ratio;
    scale = nextScale;
    updateView();
  }

  function resize(reset = false) {
    if (!overview) return;
    const zoom = scale / fitScale;
    const centerX = (width / 2 - offsetX) / scale;
    const centerY = (height / 2 - offsetY) / scale;
    width = viewport.clientWidth;
    height = viewport.clientHeight;
    if (width <= 2 * padding || height <= 2 * padding) return;

    pixelRatio = Math.min(window.devicePixelRatio || 1, 2);
    canvas.width = Math.round(width * pixelRatio);
    canvas.height = Math.round(height * pixelRatio);
    fitScale = Math.min(
      (width - 2 * padding) / map.width,
      (height - 2 * padding) / map.height
    );
    if (reset) {
      fit();
      return;
    }
    scale = fitScale * zoom;
    offsetX = width / 2 - centerX * scale;
    offsetY = height / 2 - centerY * scale;
    updateView();
  }

  function fit() {
    if (!overview) return;
    scale = fitScale;
    offsetX = (width - map.width * scale) / 2;
    offsetY = (height - map.height * scale) / 2;
    updateView();
  }

  function getTile(column, row) {
    const key = `${column}-${row}`;
    if (!tiles.has(key)) {
      const tile = new Image();
      tiles.set(key, tile);
      tile.src = new URL(`${key}.webp`, imageRoot).href;
      tile.decode().then(scheduleDraw).catch(() => {
        // The overview remains visible wherever a detail tile is unavailable.
      });
    }
    return tiles.get(key);
  }

  function drawDetail() {
    const side = map.tileSize;
    const firstColumn = clamp(Math.floor(-offsetX / scale / side), 0, map.columns - 1);
    const lastColumn = clamp(Math.floor((width - offsetX) / scale / side), 0, map.columns - 1);
    const firstRow = clamp(Math.floor(-offsetY / scale / side), 0, map.rows - 1);
    const lastRow = clamp(Math.floor((height - offsetY) / scale / side), 0, map.rows - 1);
    const align = value => Math.round(value * pixelRatio) / pixelRatio;
    for (let row = firstRow; row <= lastRow; row++) {
      for (let column = firstColumn; column <= lastColumn; column++) {
        const tile = getTile(column, row);
        if (!tile.complete || !tile.naturalWidth) continue;
        const left = align(offsetX + column * side * scale);
        const top = align(offsetY + row * side * scale);
        const right = align(offsetX + (column * side + tile.naturalWidth) * scale);
        const bottom = align(offsetY + (row * side + tile.naturalHeight) * scale);
        context.drawImage(tile, left, top, right - left, bottom - top);
      }
    }
  }

  function draw() {
    frame = 0;
    context.setTransform(pixelRatio, 0, 0, pixelRatio, 0, 0);
    context.fillStyle = '#101f25';
    context.fillRect(0, 0, width, height);
    context.drawImage(overview, offsetX, offsetY, map.width * scale, map.height * scale);
    if (scale * pixelRatio >= overview.naturalWidth / map.width) drawDetail();
  }

  function zoomBy(factor) {
    moveView(scale * factor, width / 2, height / 2);
  }

  zoomIn.addEventListener('click', () => zoomBy(zoomStep));
  zoomOut.addEventListener('click', () => zoomBy(1 / zoomStep));
  fitMap.addEventListener('click', fit);

  async function loadMap() {
    status.textContent = 'Loading world map…';
    try {
      const manifestURL = new URL(viewer.dataset.manifest, document.baseURI);
      const response = await fetch(manifestURL);
      if (!response.ok) throw new Error('Map manifest is unavailable');
      map = await response.json();
      if (![map.width, map.height, map.tileSize, map.columns, map.rows].every(n => Number.isSafeInteger(n) && n > 0) ||
          map.columns !== Math.ceil(map.width / map.tileSize) || map.rows !== Math.ceil(map.height / map.tileSize) ||
          !/^\d+(?:\.\d+)+-[a-f0-9]{12}$/.test(map.directory)) {
        throw new Error('Map manifest has an invalid layout');
      }
      imageRoot = new URL(`${map.directory}/`, manifestURL);
      const image = new Image();
      image.src = new URL('overview.webp', imageRoot).href;
      await image.decode();
      overview = image;
      fitMap.disabled = false;
      status.textContent = '';
      resize(true);
    } catch (error) {
      status.textContent = 'The world map could not be loaded. Refresh to try again.';
    }
  }

  function position(event) {
    const bounds = viewport.getBoundingClientRect();
    return { x: event.clientX - bounds.left, y: event.clientY - bounds.top };
  }

  function gesture() {
    const [first, second] = pointers.values();
    if (!second) return { x: first.x, y: first.y, distance: 0 };
    return {
      x: (first.x + second.x) / 2,
      y: (first.y + second.y) / 2,
      distance: Math.hypot(first.x - second.x, first.y - second.y)
    };
  }

  viewport.addEventListener('pointerdown', event => {
    if (!overview || event.button !== 0 || pointers.size >= 2) return;
    pointers.set(event.pointerId, position(event));
    viewport.setPointerCapture(event.pointerId);
    viewport.classList.add('is-dragging');
  });

  viewport.addEventListener('pointermove', event => {
    if (!pointers.has(event.pointerId)) return;
    const previous = gesture();
    pointers.set(event.pointerId, position(event));
    const current = gesture();
    const factor = previous.distance > 0 ? current.distance / previous.distance : 1;
    moveView(scale * factor, previous.x, previous.y, current.x, current.y);
  });

  function releasePointer(event) {
    pointers.delete(event.pointerId);
    if (!pointers.size) viewport.classList.remove('is-dragging');
  }

  viewport.addEventListener('pointerup', releasePointer);
  viewport.addEventListener('pointercancel', releasePointer);
  viewport.addEventListener('lostpointercapture', releasePointer);

  viewport.addEventListener('wheel', event => {
    if (!overview) return;
    event.preventDefault();
    const point = position(event);
    const multiplier = event.deltaMode === 1 ? 16 : event.deltaMode === 2 ? height : 1;
    const delta = clamp(event.deltaY * multiplier, -120, 120);
    moveView(scale * Math.exp(-delta * 0.003), point.x, point.y);
  }, { passive: false });

  viewport.addEventListener('keydown', event => {
    if (!overview || event.altKey || event.ctrlKey || event.metaKey) return;
    const directions = { ArrowLeft: [48, 0], ArrowRight: [-48, 0], ArrowUp: [0, 48], ArrowDown: [0, -48] };
    if (directions[event.key]) {
      const [x, y] = directions[event.key];
      moveView(scale, 0, 0, x, y);
    } else if (event.key === '+' || event.key === '=') {
      zoomBy(zoomStep);
    } else if (event.key === '-') {
      zoomBy(1 / zoomStep);
    } else if (event.key === 'Home') {
      fit();
    } else {
      return;
    }
    event.preventDefault();
  });

  new ResizeObserver(() => resize()).observe(viewport);
  loadMap();
}());
