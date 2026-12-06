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

export function routeView(coordinates, width, maxZoom, height = MAX_HEIGHT) {
  if (!Array.isArray(coordinates) || coordinates.length < 2) return null;
  let west = 1,
    east = 0,
    north = 1,
    south = 0;
  const track = [];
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
    const x = (lng + 180) / 360;
    const y = (1 - Math.asinh(Math.tan((lat * Math.PI) / 180)) / Math.PI) / 2;
    west = Math.min(west, x);
    east = Math.max(east, x);
    north = Math.min(north, y);
    south = Math.max(south, y);
    track.push(`<trkpt lat="${lat}" lon="${lng}"/>`);
  }
  const scale = Math.min(
    (width - 20) / (512 * (east - west)),
    (height - 16) / (512 * (south - north)),
  );
  const zoom = Math.max(0, Math.min(maxZoom, Math.floor(Math.log2(scale))));
  const x = (west + east) / 2,
    y = (north + south) / 2;
  return {
    lng: x * 360 - 180,
    lat: (Math.atan(Math.sinh(Math.PI * (1 - 2 * y))) * 180) / Math.PI,
    zoom,
    tileX: Math.min(2 ** zoom - 1, Math.floor(x * 2 ** zoom)),
    tileY: Math.floor(y * 2 ** zoom),
    gpx:
      '<gpx version="1.1" creator="SIGHT SOS" xmlns="http://www.topografix.com/GPX/1/1"><trk><trkseg>' +
      track.join('') +
      '</trkseg></trk></gpx>',
  };
}

export function createRouteMap({
  backendURL,
  setMap,
  fetchImpl = globalThis.fetch,
  now = Date.now,
}) {
  let hudTarget,
    request,
    published,
    tileset,
    retryAt = 0;
  let refreshPending = false;
  function hide() {
    if (published) {
      published = null;
      setMap(null);
    }
  }
  function clear() {
    hudTarget = undefined;
    request?.abort();
    request = null;
    refreshPending = false;
    retryAt = 0;
    hide();
  }

  async function update(hud, width, availableHeight = MAX_HEIGHT) {
    const height = Math.min(MAX_HEIGHT, availableHeight);
    if (hud?.level !== 'nav' || !hud.main || !width || height < 48) {
      clear();
      return;
    }
    if (hud.main !== hudTarget) {
      clear();
      hudTarget = hud.main;
    }
    if (request) {
      refreshPending = true;
      return;
    }
    if (now() < retryAt) return;
    const ctl = new AbortController();
    request = ctl;
    const timer = setTimeout(() => ctl.abort(), 5000);
    try {
      const r = await fetchImpl(backendURL.replace(/\/$/, '') + '/api/nav/route', {
        signal: ctl.signal,
        headers: { 'ngrok-skip-browser-warning': '1' },
        cache: 'no-store',
      });
      if (!r.ok) throw new Error('route unavailable');
      const route = await r.json();
      if (request !== ctl || ctl.signal.aborted) return;
      if (!route?.incident_id || !route.place_id || !route.route_id || !route.coordinates?.length) {
        hide();
        return;
      }
      const key = JSON.stringify([
        route.incident_id,
        route.place_id,
        route.route_id,
        width,
        height,
      ]);
      if (key === published) return;
      hide();

      if (!tileset) {
        const meta = await fetchImpl(TILE_JSON, { signal: ctl.signal, credentials: 'omit' });
        if (!meta.ok) throw new Error('tiles unavailable');
        const info = await meta.json();
        const url = info.tiles?.[0];
        if (
          typeof url !== 'string' ||
          !url.startsWith('https://tiles.openfreemap.org/planet/') ||
          !url.includes('/{z}/{x}/{y}') ||
          !Number.isInteger(info.maxzoom)
        )
          throw new Error('invalid tile template');
        if (request !== ctl || ctl.signal.aborted) return;
        tileset = { url, maxZoom: Math.min(22, info.maxzoom) };
      }
      const view = routeView(route.coordinates, width, tileset.maxZoom, height);
      if (!view) return;
      const center = tileset.url
        .replace('{z}', view.zoom)
        .replace('{x}', view.tileX)
        .replace('{y}', view.tileY);
      const tile = await fetchImpl(center, {
        method: 'HEAD',
        signal: ctl.signal,
        credentials: 'omit',
      });
      if (
        !tile.ok ||
        !/mapbox-vector-tile|protobuf|octet-stream/i.test(tile.headers.get('content-type') || '')
      ) {
        tileset = null;
        throw new Error('tile unavailable');
      }
      if (request !== ctl || ctl.signal.aborted) return;
      published = key;
      setMap({ ...view, height, tiles: tileset.url, style: MAP_STYLE });
    } catch {
      if (request === ctl) {
        hide();
        retryAt = now() + 4000;
      }
    } finally {
      clearTimeout(timer);
      if (request === ctl) {
        request = null;
        if (refreshPending) {
          refreshPending = false;
          void update(hud, width, availableHeight);
        }
      }
    }
  }
  return { update, clear };
}
