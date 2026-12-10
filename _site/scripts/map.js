(function () {
  const viewer = document.getElementById('world-map');
  const editable = !viewer.hasAttribute('data-preview');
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
  const coordinatesReadout = document.getElementById('world-map-coordinates');
  const defaultCoordinates = coordinatesReadout.textContent;
  const shareUrl = document.getElementById('world-map-share-url');
  const copyLink = document.getElementById('world-map-copy-link');
  const copyStatus = document.getElementById('world-map-copy-status');
  const removeMarkerButton = document.getElementById('world-map-remove-marker');
  const clearMarkersButton = document.getElementById('world-map-clear-markers');
  const markerColorButtons = Array.from(viewer.querySelectorAll('[data-marker-color]'));
  const markerCount = document.getElementById('world-map-marker-count');
  const controlsHelp = document.getElementById('map-controls-help');
  const defaultHelp = controlsHelp.textContent;
  const markerColors = new Map(markerColorButtons.map(button => [
    button.dataset.markerColor, button.style.getPropertyValue('--marker-color')
  ]));
  const coordinatePattern = /^-?(?:\d+(?:\.\d*)?|\.\d+)$/;
  const padding = 12;
  const maxZoom = 10;
  const zoomStep = 1.4;
  const maxMarkers = 50;
  const markerRadius = 11;
  const selectedPointRadius = markerRadius + 4;
  const markers = [];
  const pointers = new Map();
  const pointerOrigins = new Map();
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
  let selectedPoint = null;
  let markerTool = '';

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
    if (!overview) return;
    context.setTransform(pixelRatio, 0, 0, pixelRatio, 0, 0);
    context.fillStyle = '#101f25';
    context.fillRect(0, 0, width, height);
    context.drawImage(overview, offsetX, offsetY, map.width * scale, map.height * scale);
    if (scale * pixelRatio >= overview.naturalWidth / map.width) drawDetail();
    drawSelectedPoint();
    drawMarkers();
  }

  function worldToMap(point) {
    return {
      x: (point.x - map.bounds.minX) / (map.bounds.maxX - map.bounds.minX) * map.width,
      y: (map.bounds.maxZ - point.z) / (map.bounds.maxZ - map.bounds.minZ) * map.height
    };
  }

  function pointOnScreen(point) {
    const position = worldToMap(point);
    return { x: offsetX + position.x * scale, y: offsetY + position.y * scale };
  }

  function drawSelectedPoint() {
    if (!selectedPoint) return;
    const { x, y } = pointOnScreen(selectedPoint);
    context.save();
    context.lineWidth = 2;
    context.strokeStyle = '#102126';
    context.fillStyle = '#ffdb69';
    context.beginPath();
    context.arc(x, y, selectedPointRadius, 0, Math.PI * 2);
    context.fill();
    context.stroke();
    context.beginPath();
    context.arc(x, y, 4, 0, Math.PI * 2);
    context.fillStyle = '#a53622';
    context.fill();
    context.restore();
  }

  function drawMarkers() {
    context.save();
    context.lineWidth = 2;
    context.strokeStyle = '#102126';
    context.font = '700 11px system-ui, sans-serif';
    context.textAlign = 'center';
    context.textBaseline = 'middle';
    markers.forEach((marker, index) => {
      const { x, y } = pointOnScreen(marker);
      context.fillStyle = markerColors.get(marker.color);
      context.beginPath();
      context.arc(x, y, markerRadius, 0, Math.PI * 2);
      context.fill();
      context.stroke();
      context.fillStyle = '#102126';
      context.fillText(String(index + 1), x, y);
    });
    context.restore();
  }

  function roundedCoordinate(value) {
    return Math.round(value * 1000) / 1000;
  }

  function formatCoordinate(value) {
    return value.toFixed(3).replace(/\.?(?:0+)$/, '');
  }

  function normalizePoint(point) {
    return {
      x: clamp(roundedCoordinate(point.x), map.bounds.minX, map.bounds.maxX),
      z: clamp(roundedCoordinate(point.z), map.bounds.minZ, map.bounds.maxZ)
    };
  }

  function readSharedPoint(rawX, rawZ) {
    if (!coordinatePattern.test(rawX) || !coordinatePattern.test(rawZ)) return null;
    const x = Number(rawX);
    const z = Number(rawZ);
    if (x < map.bounds.minX || x > map.bounds.maxX || z < map.bounds.minZ || z > map.bounds.maxZ) return null;
    return normalizePoint({ x, z });
  }

  function updateShareLink(updateAddress = true) {
    const url = new URL(window.location.href);
    if (selectedPoint) {
      url.searchParams.set('x', String(selectedPoint.x));
      url.searchParams.set('z', String(selectedPoint.z));
      coordinatesReadout.textContent = `X: ${formatCoordinate(selectedPoint.x)} · Z: ${formatCoordinate(selectedPoint.z)}`;
    } else {
      url.searchParams.delete('x');
      url.searchParams.delete('z');
      coordinatesReadout.textContent = markers.length ? 'Markers ready to share.' : defaultCoordinates;
    }
    url.searchParams.delete('marker');
    for (const { x, z, color } of markers) {
      url.searchParams.append('marker', `${x},${z},${color}`);
    }
    if (updateAddress) window.history.replaceState(null, '', url);
    const hasPoints = selectedPoint !== null || markers.length > 0;
    shareUrl.value = hasPoints ? url.href : '';
    copyLink.disabled = !hasPoints;
    clearMarkersButton.disabled = !hasPoints;
    copyStatus.textContent = '';
    scheduleDraw();
  }

  function updateMarkerTools() {
    if (markerTool === 'remove' && !markers.length) markerTool = '';
    const addingMarker = markerColors.has(markerTool);
    viewport.dataset.markerMode = addingMarker ? 'add' : markerTool;
    for (const button of markerColorButtons) {
      button.setAttribute('aria-pressed', String(button.dataset.markerColor === markerTool));
    }
    removeMarkerButton.setAttribute('aria-pressed', String(markerTool === 'remove'));
    removeMarkerButton.disabled = !markers.length;
    markerCount.value = `${markers.length} ${markers.length === 1 ? 'marker' : 'markers'}`;
    if (addingMarker) {
      controlsHelp.textContent = markers.length === maxMarkers
        ? `This link has reached its ${maxMarkers}-marker limit.`
        : 'Click or tap the map to place a marker. Select the same color again to stop.';
    } else if (markerTool === 'remove') {
      controlsHelp.textContent = 'Click or tap a numbered marker to remove it.';
    } else {
      controlsHelp.textContent = defaultHelp;
    }
  }

  function toggleMarkerTool(tool) {
    markerTool = markerTool === tool ? '' : tool;
    updateMarkerTools();
  }

  function mapToWorld(point) {
    return {
      x: map.bounds.minX + point.x / map.width * (map.bounds.maxX - map.bounds.minX),
      z: map.bounds.maxZ - point.y / map.height * (map.bounds.maxZ - map.bounds.minZ)
    };
  }

  function removeMarkerAt(point) {
    let closestIndex = -1;
    let closestDistance = markerRadius + 8;
    // Scan from the topmost marker so overlapping markers are removed in the order they are drawn.
    for (let index = markers.length - 1; index >= 0; index--) {
      const position = pointOnScreen(markers[index]);
      const distance = Math.hypot(position.x - point.x, position.y - point.y);
      if (distance < closestDistance) {
        closestIndex = index;
        closestDistance = distance;
      }
    }
    if (closestIndex === -1) return;
    markers.splice(closestIndex, 1);
    updateMarkerTools();
    updateShareLink();
  }

  function selectAt(point) {
    if (markerTool === 'remove') {
      removeMarkerAt(point);
      return;
    }
    if (!markerTool && selectedPoint) {
      const selected = pointOnScreen(selectedPoint);
      if (Math.hypot(point.x - selected.x, point.y - selected.y) <= selectedPointRadius) {
        selectedPoint = null;
        updateShareLink();
        return;
      }
    }
    const x = (point.x - offsetX) / scale;
    const y = (point.y - offsetY) / scale;
    const mapPoint = { x: clamp(x, 0, map.width), y: clamp(y, 0, map.height) };
    const worldPoint = normalizePoint(mapToWorld(mapPoint));
    if (markerTool) {
      if (x !== mapPoint.x || y !== mapPoint.y || markers.length === maxMarkers) return;
      markers.push({ ...worldPoint, color: markerTool });
      updateMarkerTools();
    } else {
      selectedPoint = worldPoint;
    }
    updateShareLink();
  }

  function focusPoints(points) {
    if (!points.length) return;
    const positions = points.map(worldToMap);
    const xs = positions.map(point => point.x);
    const ys = positions.map(point => point.y);
    const left = Math.min(...xs);
    const right = Math.max(...xs);
    const top = Math.min(...ys);
    const bottom = Math.max(...ys);
    const spacing = 3 * padding;
    scale = clamp(Math.min(
      (width - 2 * spacing) / Math.max(1, right - left),
      (height - 2 * spacing) / Math.max(1, bottom - top)
    ), fitScale, fitScale * 2.5);
    offsetX = width / 2 - (left + right) / 2 * scale;
    offsetY = height / 2 - (top + bottom) / 2 * scale;
    updateView();
  }

  function zoomBy(factor) {
    moveView(scale * factor, width / 2, height / 2);
  }

  zoomIn.addEventListener('click', () => zoomBy(zoomStep));
  zoomOut.addEventListener('click', () => zoomBy(1 / zoomStep));
  fitMap.addEventListener('click', fit);
  for (const button of markerColorButtons) {
    button.addEventListener('click', () => toggleMarkerTool(button.dataset.markerColor));
  }
  removeMarkerButton.addEventListener('click', () => toggleMarkerTool('remove'));
  clearMarkersButton.addEventListener('click', () => {
    selectedPoint = null;
    markers.length = 0;
    markerTool = '';
    updateMarkerTools();
    updateShareLink();
  });
  copyLink.addEventListener('click', async () => {
    const url = shareUrl.value;
    if (!url) return;
    try {
      await navigator.clipboard.writeText(url);
      if (shareUrl.value === url) copyStatus.textContent = 'Link copied.';
    } catch (error) {
      if (shareUrl.value !== url) return;
      shareUrl.focus();
      shareUrl.select();
      copyStatus.textContent = 'Select the link and copy it.';
    }
  });

  async function loadMap() {
    status.textContent = 'Loading world map…';
    try {
      const manifestURL = new URL(viewer.dataset.manifest, document.baseURI);
      const response = await fetch(manifestURL);
      if (!response.ok) throw new Error('Map manifest is unavailable');
      map = await response.json();
      if (![map.width, map.height, map.tileSize, map.columns, map.rows].every(n => Number.isSafeInteger(n) && n > 0) ||
          map.columns !== Math.ceil(map.width / map.tileSize) || map.rows !== Math.ceil(map.height / map.tileSize)) {
        throw new Error('Map manifest has an invalid layout');
      }
      if (!map.bounds || !['minX', 'maxX', 'minZ', 'maxZ'].every(key => Number.isFinite(map.bounds[key])) ||
          map.bounds.maxX <= map.bounds.minX || map.bounds.maxZ <= map.bounds.minZ) {
        throw new Error('Map manifest has invalid coordinate bounds');
      }
      const params = new URLSearchParams(window.location.search);
      selectedPoint = readSharedPoint(params.get('x'), params.get('z'));
      for (const encodedMarker of params.getAll('marker')) {
        const [rawX, rawZ, color, extra] = encodedMarker.split(',', 4);
        if (extra !== undefined || !markerColors.has(color)) continue;
        const point = readSharedPoint(rawX, rawZ);
        if (!point) continue;
        markers.push({ ...point, color });
        if (markers.length === maxMarkers) break;
      }
      imageRoot = new URL('.', manifestURL);
      const image = new Image();
      image.src = new URL('overview.webp', imageRoot).href;
      await image.decode();
      overview = image;
      fitMap.disabled = false;
      status.textContent = '';
      resize(true);
      if (editable) {
        for (const button of markerColorButtons) button.disabled = false;
        if (!markers.length && selectedPoint) focusPoints([selectedPoint]);
        updateMarkerTools();
        updateShareLink(false);
      } else {
        focusPoints(selectedPoint ? [selectedPoint, ...markers] : markers);
      }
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
    const point = position(event);
    pointers.set(event.pointerId, point);
    pointerOrigins.set(event.pointerId, { ...point, moved: false });
    if (pointers.size === 2) {
      for (const origin of pointerOrigins.values()) origin.moved = true;
    }
    viewport.setPointerCapture(event.pointerId);
    viewport.classList.add('is-dragging');
  });

  viewport.addEventListener('pointermove', event => {
    if (!pointers.has(event.pointerId)) return;
    const origin = pointerOrigins.get(event.pointerId);
    const point = position(event);
    if (origin && Math.hypot(point.x - origin.x, point.y - origin.y) > 5) origin.moved = true;
    const previous = gesture();
    pointers.set(event.pointerId, point);
    const current = gesture();
    const factor = previous.distance > 0 ? current.distance / previous.distance : 1;
    moveView(scale * factor, previous.x, previous.y, current.x, current.y);
  });

  function releasePointer(event) {
    pointers.delete(event.pointerId);
    pointerOrigins.delete(event.pointerId);
    if (!pointers.size) viewport.classList.remove('is-dragging');
  }

  viewport.addEventListener('pointerup', event => {
    const origin = pointerOrigins.get(event.pointerId);
    if (editable && origin && !origin.moved && pointers.size === 1 && overview) {
      selectAt(position(event));
    }
    releasePointer(event);
  });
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
