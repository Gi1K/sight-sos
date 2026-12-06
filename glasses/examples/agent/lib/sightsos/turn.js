// Ink views form a scalable 100 × 100 drawing. No device font or external image is required.
function stroke(x1, y1, x2, y2, thickness) {
  const dx = x2 - x1;
  const dy = y2 - y1;
  const width = Math.hypot(dx, dy) + thickness;
  const angle = (Math.atan2(dy, dx) * 180) / Math.PI;
  return `left:${(x1 + x2 - width) / 2}%;top:${(y1 + y2 - thickness) / 2}%;width:${width}%;height:${thickness}%;border-radius:8px;transform:rotate(${angle}deg)`;
}

function path(points, thickness = 11) {
  return points.slice(1).map((end, i) => stroke(...points[i], ...end, thickness));
}

function arrow(shaft, head, mirror = false) {
  const oriented = (points) => points.map(([x, y]) => [mirror ? 100 - x : x, y]);
  return [...path(oriented(shaft)), ...path(oriented(head))];
}

const rightShaft = [
  [18, 90],
  [18, 39],
  [87, 39],
];
const rightHead = [
  [62, 14],
  [87, 39],
  [62, 64],
];
const slightShaft = [
  [22, 90],
  [22, 68],
  [79, 11],
];
const slightHead = [
  [45, 11],
  [79, 11],
  [79, 45],
];
const upHead = [
  [24, 35],
  [50, 9],
  [76, 35],
];

function finishFlag() {
  const pieces = path(
    [
      [18, 91],
      [18, 13],
    ],
    9,
  );
  // A bordered two-row checkerboard reads against both dark and bright backgrounds.
  pieces.push(
    ...path(
      [
        [20, 13],
        [88, 13],
        [88, 51],
        [20, 51],
      ],
      4,
    ),
  );
  for (const [x, y] of [
    [20, 13],
    [54, 13],
    [37, 32],
    [71, 32],
  ]) {
    pieces.push(`left:${x}%;top:${y}%;width:17%;height:19%`);
  }
  return pieces;
}

const signs = new Map([
  ['right', arrow(rightShaft, rightHead)],
  ['left', arrow(rightShaft, rightHead, true)],
  ['slight_right', arrow(slightShaft, slightHead)],
  ['slight_left', arrow(slightShaft, slightHead, true)],
  [
    'straight',
    arrow(
      [
        [50, 91],
        [50, 9],
      ],
      upHead,
    ),
  ],
  [
    'uturn',
    arrow(
      [
        [78, 92],
        [78, 33],
        [72, 19],
        [60, 11],
        [45, 11],
        [32, 19],
        [26, 33],
        [26, 68],
      ],
      [
        [8, 50],
        [26, 68],
        [44, 50],
      ],
    ),
  ],
  [
    'crosswalk',
    [
      ...arrow(
        [
          [50, 49],
          [50, 9],
        ],
        upHead,
      ),
      ...path(
        [
          [24, 60],
          [76, 60],
        ],
        7,
      ),
      ...path(
        [
          [18, 75],
          [82, 75],
        ],
        8,
      ),
      ...path(
        [
          [12, 91],
          [88, 91],
        ],
        9,
      ),
    ],
  ],
  ['arrive', finishFlag()],
]);

export function turnView(level, turn) {
  if (level !== 'nav' || !turn || !signs.has(turn.dir)) return null;
  const meters = turn.dist_m;
  if (!Number.isInteger(meters) || meters < 0 || meters > 60) return null;
  return { parts: signs.get(turn.dir), meters, near: meters <= 15 };
}
