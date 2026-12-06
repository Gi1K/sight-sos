// Ink renders 512-pixel Web Mercator tiles. Leave room for the endpoint dots.
const TILE_JSON = 'https://tiles.openfreemap.org/planet';
const MAX_HEIGHT = 104;
export const MAP_STYLE = JSON.stringify({
  background: '#000000',
  land: '#020802',
  water: '#051405',
  building: '#0b260d',
  boundary: '#113913',
  road: '#1b5b20',
  labelPoint: '#123a15',
  lineWidth: 1,
  pointRadius: 1,
});

const DEG = Math.PI / 180;
const METERS_PER_DEG = 6371000 * DEG;

function mapPoint(lng, lat) {
  return [(lng + 180) / 360, (1 - Math.asinh(Math.tan(lat * DEG)) / Math.PI) / 2];
}

function usableFix(fix) {
  return (
    fix &&
    Number.isFinite(fix.lat) &&
    Math.abs(fix.lat) <= 85.0511 &&
    Number.isFinite(fix.lng) &&
    Math.abs(fix.lng) <= 180 &&
    (fix.lat !== 0 || fix.lng !== 0) &&
    Number.isFinite(fix.accuracy_m) &&
    fix.accuracy_m >= 0 &&
    fix.accuracy_m <= 50
  );
}

function movedMeters(a, b) {
  return (
    METERS_PER_DEG *
    Math.hypot(b.lat - a.lat, (b.lng - a.lng) * Math.cos(((a.lat + b.lat) * DEG) / 2))
  );
}

function gpx(points) {
  if (points.length < 2) return '';
  const track = points.map(([lng, lat]) => `<trkpt lat="${lat}" lon="${lng}"/>`).join('');
  return (
    '<gpx version="1.1" creator="SIGHT SOS" xmlns="http://www.topografix.com/GPX/1/1"><trk><trkseg>' +
    track +
    '</trkseg></trk></gpx>'
  );
}

// Project onto the nearest segment only to shade the route. The location marker
// and viewport always use the measured coordinates, including beside the path.
function splitTrack(points, fix) {
  let closest = Infinity,
    cut = 0,
    foot;
  const xScale = Math.cos(fix.lat * DEG);
  for (let i = 1; i < points.length; i++) {
    const a = points[i - 1],
      b = points[i];
    const dx = (b[0] - a[0]) * xScale,
      dy = b[1] - a[1];
    const px = (fix.lng - a[0]) * xScale,
      py = fix.lat - a[1];
    const length2 = dx * dx + dy * dy;
    if (!length2) continue;
    const t = Math.max(0, Math.min(1, (px * dx + py * dy) / length2));
    const distance = Math.hypot(px - t * dx, py - t * dy);
    if (distance < closest) {
      closest = distance;
      cut = i;
      foot = [a[0] + t * (b[0] - a[0]), a[1] + t * dy];
    }
  }
  if (closest * METERS_PER_DEG > 50) return { pastGpx: '', gpx: gpx(points) };
  return { pastGpx: gpx([...points.slice(0, cut), foot]), gpx: gpx([foot, ...points.slice(cut)]) };
}

export function routeView(coordinates, width, maxZoom, height = MAX_HEIGHT, fix = null) {
  if (!Array.isArray(coordinates) || coordinates.length < 2) return null;
  let west = 1,
    east = 0,
    north = 1,
    south = 0;
  for (const pair of coordinates) {
    if (!Array.isArray(pair) || pair.length !== 2) return null;
    const [lng, lat] = pair;
    if (
      !Number.isFinite(lng) ||
      !Number.isFinite(lat) ||
      Math.abs(lng) > 180 ||
      Math.abs(lat) > 85.0511
    )
      return null;
    const [x, y] = mapPoint(lng, lat);
    west = Math.min(west, x);
    east = Math.max(east, x);
    north = Math.min(north, y);
    south = Math.max(south, y);
  }
  if (usableFix(fix)) {
    return {
      lng: fix.lng,
      lat: fix.lat,
      zoom: maxZoom,
      located: true,
      ...splitTrack(coordinates, fix),
    };
  }
  const scale = Math.min(
    (width - 20) / (512 * (east - west)),
    (height - 16) / (512 * (south - north)),
  );
  return {
    lng: (west + east) * 180 - 180,
    lat: Math.atan(Math.sinh(Math.PI * (1 - north - south))) / DEG,
    zoom: Math.max(0, Math.min(maxZoom, Math.floor(Math.log2(scale)))),
    located: false,
    pastGpx: '',
    gpx: gpx(coordinates),
  };
}

function visibleTiles(tiles, view, width, height) {
  const n = 2 ** view.zoom;
  const [x, y] = mapPoint(view.lng, view.lat).map((v) => v * n);
  const urls = [];
  for (let col = Math.floor(x - width / 1024); col <= Math.floor(x + width / 1024); col++) {
    for (
      let row = Math.max(0, Math.floor(y - height / 1024));
      row <= Math.min(n - 1, Math.floor(y + height / 1024));
      row++
    ) {
      urls.push(
        tiles
          .replace('{z}', view.zoom)
          .replace('{x}', ((col % n) + n) % n)
          .replace('{y}', row),
      );
    }
  }
  return [...new Set(urls)];
}

export function createRouteMap({
  backendURL,
  setMap,
  fetchImpl = globalThis.fetch,
  now = Date.now,
}) {
  let target, width, height, latestFix, route, published, tileset, request;
  let retryAt = 0,
    queued = false,
    queuedRoute = false;
  const verified = new Set();

  function hide() {
    route = null;
    if (published) setMap(null);
    published = null;
  }
  function clear() {
    target = null;
    latestFix = null;
    request?.abort();
    request = null;
    queued = queuedRoute = false;
    retryAt = 0;
    hide();
  }

  async function loadTileset(signal) {
    const res = await fetchImpl(TILE_JSON, { signal, credentials: 'omit' });
    if (!res.ok) throw new Error('tiles unavailable');
    const info = await res.json();
    const url = info.tiles?.[0];
    if (
      typeof url !== 'string' ||
      !url.startsWith('https://tiles.openfreemap.org/planet/') ||
      !url.includes('/{z}/{x}/{y}') ||
      !Number.isInteger(info.maxzoom) ||
      info.maxzoom < 0
    )
      throw new Error('invalid tile template');
    return { url, maxZoom: Math.min(22, info.maxzoom) };
  }

  async function verifyTile(url, signal) {
    if (verified.has(url)) return;
    const res = await fetchImpl(url, { signal, credentials: 'omit' });
    if (
      !res.ok ||
      !/mapbox-vector-tile|protobuf|octet-stream/i.test(res.headers.get('content-type') || '') ||
      !(await res.arrayBuffer()).byteLength
    )
      throw new Error('tile unavailable');
    if (signal.aborted) return;
    if (verified.size >= 24) verified.delete(verified.values().next().value);
    verified.add(url);
  }

  async function refresh(readRoute) {
    if (!target || now() < retryAt) return;
    if (request) {
      queued = true;
      queuedRoute ||= readRoute;
      return;
    }
    const ctl = new AbortController();
    request = ctl;
    const timer = setTimeout(() => ctl.abort(), 5000);
    try {
      if (readRoute) {
        const res = await fetchImpl(backendURL.replace(/\/$/, '') + '/api/nav/route', {
          signal: ctl.signal,
          headers: { 'ngrok-skip-browser-warning': '1' },
          cache: 'no-store',
        });
        if (!res.ok) throw new Error('route unavailable');
        const data = await res.json();
        if (request !== ctl || ctl.signal.aborted) return;
        if (!data?.incident_id || !data.place_id || !data.route_id) {
          hide();
          return;
        }
        const id = JSON.stringify([data.incident_id, data.place_id, data.route_id]);
        if (route?.id !== id) route = { id, coordinates: data.coordinates };
      }
      if (!route) return;
      const fix = latestFix || (published?.id === route.id ? published.fix : null);
      if (published?.id === route.id && width === published.width && height === published.height) {
        if (
          !fix ||
          (published.fix &&
            ((fix.lat === published.fix.lat && fix.lng === published.fix.lng) ||
              (movedMeters(published.fix, fix) < 10 && now() - published.at < 5000)))
        )
          return;
      }
      const layout = { id: route.id, width, height, fix };
      const meta = tileset || (await loadTileset(ctl.signal));
      if (request !== ctl || ctl.signal.aborted) return;
      tileset = meta;
      const view = routeView(route.coordinates, layout.width, meta.maxZoom, layout.height, fix);
      if (!view) return;
      await Promise.all(
        visibleTiles(meta.url, view, layout.width, layout.height).map((url) =>
          verifyTile(url, ctl.signal),
        ),
      );
      if (request !== ctl || ctl.signal.aborted) return;
      published = { ...layout, at: now() };
      setMap({ ...view, height: layout.height, tiles: meta.url, style: MAP_STYLE });
    } catch {
      if (request === ctl) {
        ctl.abort();
        retryAt = now() + 4000;
      }
    } finally {
      clearTimeout(timer);
      if (request === ctl) {
        request = null;
        if (queued) {
          const read = queuedRoute;
          queued = queuedRoute = false;
          void refresh(read);
        }
      }
    }
  }

  return {
    update(hud, w, availableHeight = MAX_HEIGHT, fix) {
      if (hud?.level !== 'nav' || !hud.main || !w || availableHeight < 48) {
        clear();
        return;
      }
      if (hud.main !== target) clear();
      target = hud.main;
      width = w;
      height = Math.min(MAX_HEIGHT, availableHeight);
      if (fix !== undefined) latestFix = usableFix(fix) ? fix : null;
      return refresh(true);
    },
    follow(fix) {
      latestFix = usableFix(fix) ? fix : null;
      if (latestFix && route) return refresh(false);
    },
    clear,
  };
}
