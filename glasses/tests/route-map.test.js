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
  const source = { route: active(), tileCode: 200 };
  const map = createRouteMap({
    backendURL: 'https://sight.example/',
    setMap: (x) => frames.push(x),
    fetchImpl: async (url, opt) => {
      requests.push([url, opt]);
      if (url.endsWith('/api/nav/route')) return Response.json(await source.route);
      if (url.endsWith('/planet')) return Response.json({ tiles: [template], maxzoom: 14 });
      return new Response(null, {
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
  assert.equal(requests[2][1].method, 'HEAD');
  await map.update(nav, 430);
  assert.equal(frames.length, 1);
  source.route = active('b');
  await map.update(nav, 430);
  assert.equal(frames.length, 3);
  assert.equal(frames[1], null);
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
