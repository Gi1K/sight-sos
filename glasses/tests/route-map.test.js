import test from 'node:test';
import assert from 'node:assert/strict';
import { createRouteMap, routeView } from '../examples/agent/lib/sightsos/route-map.js';

const coordinates = [
  [127.05977, 37.50684],
  [127.06011, 37.50633],
  [127.05977, 37.5041],
];
const template = 'https://tiles.openfreemap.org/planet/build/{z}/{x}/{y}.pbf';
const nav = { main: '→ 안심지킴이집', level: 'nav' };
const active = (id = 'a') => ({
  incident_id: 'demo',
  place_id: 'place',
  route_id: id,
  coordinates,
});

function harness() {
  const frames = [],
    requests = [];
  const source = { route: active(), tileCode: 200, routeCode: 200, time: 0 };
  const map = createRouteMap({
    backendURL: 'https://sight.example/',
    setMap: (x) => frames.push(x),
    now: () => source.time,
    fetchImpl: async (url, opt) => {
      requests.push([url, opt]);
      if (url.endsWith('/api/nav/route'))
        return Response.json(await source.route, { status: source.routeCode });
      if (url.endsWith('/planet')) return Response.json({ tiles: [template], maxzoom: 14 });
      return new Response(new Uint8Array([26, 1, 0]), {
        status: source.tileCode,
        headers: { 'content-type': 'application/vnd.mapbox-vector-tile' },
      });
    },
  });
  return { frames, requests, source, map };
}

test('keeps route coordinates ordered as GPX latitude and longitude and fits the map to its bounds', () => {
  const r = routeView(coordinates, 430, 14);
  assert.match(r.gpx, /lat="37.50684" lon="127.05977".*lat="37.5041" lon="127.05977"/);
  assert.ok(r.zoom <= 14 && r.lng > 127.059 && r.lat > 37.504);
  assert.ok(
    routeView(
      [
        [127, 37],
        [127, 37.5],
      ],
      430,
      14,
    ).zoom < r.zoom,
  );
  assert.equal(
    routeView(
      [
        [127, 37],
        [0, '<xml>'],
      ],
      430,
      14,
    ),
    null,
  );
});
test('fetches geometry on nav, reuses identical route, replaces a same-place reroute and hides empty routes', async () => {
  const { map, requests, frames, source } = harness();
  await map.update(nav, 430);
  assert.ok(frames.at(-1).gpx);
  assert.equal(requests[0][1].headers['ngrok-skip-browser-warning'], '1');
  assert.ok(requests.slice(2).every(([url, options]) => url.endsWith('.pbf') && !options.method));
  await map.update(nav, 430);
  assert.equal(frames.length, 1);
  source.route = active('b');
  await map.update(nav, 430);
  assert.equal(frames.length, 2);
  assert.ok(frames[1].gpx);
  source.route = { incident_id: 'demo', place_id: 'place', route_id: null, coordinates: [] };
  await map.update({ level: 'nav', main: '안심지킴이집' }, 430);
  assert.equal(frames.at(-1), null);
});
test('late responses cannot restore a paused or closed map; short viewports and failed tiles show text only', async () => {
  const { map, frames, requests, source } = harness();
  const delayed = Promise.withResolvers();
  source.route = delayed.promise;
  const pending = map.update(nav, 430);
  await map.update({ level: 'warn', main: '위치 정확도 낮음' }, 430);
  delayed.resolve(active());
  await pending;
  assert.deepEqual(frames, []);
  await map.update(nav, 430, 35);
  assert.equal(requests.length, 1);
  source.route = active();
  source.tileCode = 503;
  await map.update(nav, 430);
  assert.deepEqual(frames, []);
});

const fixAt = (meters, accuracy_m = 4) => ({
  lng: coordinates[0][0],
  lat: coordinates[0][1] - meters / 111195,
  accuracy_m,
});

test('follows a measured fix on one route after 10m or 5s, with no route or tile refetch for GPS', async () => {
  const { map, frames, requests, source } = harness();
  await map.update(nav, 430, 104, fixAt(0, 50));
  assert.equal(frames[0].lat, fixAt(0).lat);
  const initial = requests.length;
  await map.follow(fixAt(9));
  source.time = 4999;
  await map.follow(fixAt(9));
  assert.equal(frames.length, 1);
  source.time = 5000;
  await map.follow(fixAt(9));
  await map.follow(fixAt(20));
  assert.deepEqual(
    frames.map((f) => f.lat),
    [0, 9, 20].map((m) => fixAt(m).lat),
  );
  assert.ok(
    frames[2].located && frames[2].pastGpx.includes('<trkpt') && frames[2].gpx.includes('<trkpt'),
  );
  source.time = 10000;
  await map.follow(fixAt(20));
  assert.equal(requests.length, initial);
  assert.equal(frames.length, 3);
});

test('bad and absent fixes keep the overview or the last good map; a failed route or tile fetch does not blank it', async () => {
  const { map, frames, requests, source } = harness();
  await map.update(nav, 430, 104, fixAt(0, 51));
  assert.equal(frames[0].located, false);
  for (const fix of [
    null,
    fixAt(100, 51),
    fixAt(100, -1),
    fixAt(100, NaN),
    { lng: 0, lat: 0, accuracy_m: 1 },
  ])
    await map.follow(fix);
  assert.equal(frames.length, 1);
  await map.follow(fixAt(12));
  const good = frames.at(-1),
    count = requests.length;
  assert.equal(good.lat, fixAt(12).lat);
  await map.follow(fixAt(200, 60));
  assert.equal(frames.at(-1), good);
  source.tileCode = 503;
  const distant = { lng: 127.22, lat: 37.48, accuracy_m: 4 };
  await map.follow(distant);
  assert.equal(frames.length, 2);
  assert.ok(requests.length > count);
  const failed = requests.length;
  await map.follow(distant);
  assert.equal(requests.length, failed);
  source.time += 5000;
  source.tileCode = 200;
  await map.follow(distant);
  assert.equal(frames.at(-1).lat, distant.lat);
  assert.equal(frames.at(-1).pastGpx, '');
  source.routeCode = 503;
  const saved = frames.at(-1);
  await map.update(nav, 430, 104, distant);
  assert.equal(frames.at(-1), saved);
  await map.update({ level: 'warn', main: '일시정지' }, 430);
  await map.follow(fixAt(20));
  assert.equal(frames.at(-1), null);
});
