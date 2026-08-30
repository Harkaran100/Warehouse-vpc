export type ZonePoint = {
  readonly x: number;
  readonly y: number;
};

export type ZoneGeometryIssue = "DEGENERATE" | "DUPLICATE_POINT" | "SELF_INTERSECTION";

const geometryEpsilon = 1e-9;

function pointsEqual(left: ZonePoint, right: ZonePoint): boolean {
  return Math.abs(left.x - right.x) <= geometryEpsilon
    && Math.abs(left.y - right.y) <= geometryEpsilon;
}

function orientation(first: ZonePoint, second: ZonePoint, third: ZonePoint): number {
  return (second.x - first.x) * (third.y - first.y)
    - (second.y - first.y) * (third.x - first.x);
}

function pointOnSegment(point: ZonePoint, start: ZonePoint, end: ZonePoint): boolean {
  return Math.abs(orientation(start, end, point)) <= geometryEpsilon
    && point.x >= Math.min(start.x, end.x) - geometryEpsilon
    && point.x <= Math.max(start.x, end.x) + geometryEpsilon
    && point.y >= Math.min(start.y, end.y) - geometryEpsilon
    && point.y <= Math.max(start.y, end.y) + geometryEpsilon;
}

function segmentsIntersect(
  firstStart: ZonePoint,
  firstEnd: ZonePoint,
  secondStart: ZonePoint,
  secondEnd: ZonePoint,
): boolean {
  const firstStartSide = orientation(secondStart, secondEnd, firstStart);
  const firstEndSide = orientation(secondStart, secondEnd, firstEnd);
  const secondStartSide = orientation(firstStart, firstEnd, secondStart);
  const secondEndSide = orientation(firstStart, firstEnd, secondEnd);

  if (
    ((firstStartSide > geometryEpsilon && firstEndSide < -geometryEpsilon)
      || (firstStartSide < -geometryEpsilon && firstEndSide > geometryEpsilon))
    && ((secondStartSide > geometryEpsilon && secondEndSide < -geometryEpsilon)
      || (secondStartSide < -geometryEpsilon && secondEndSide > geometryEpsilon))
  ) return true;

  return (Math.abs(firstStartSide) <= geometryEpsilon && pointOnSegment(firstStart, secondStart, secondEnd))
    || (Math.abs(firstEndSide) <= geometryEpsilon && pointOnSegment(firstEnd, secondStart, secondEnd))
    || (Math.abs(secondStartSide) <= geometryEpsilon && pointOnSegment(secondStart, firstStart, firstEnd))
    || (Math.abs(secondEndSide) <= geometryEpsilon && pointOnSegment(secondEnd, firstStart, firstEnd));
}

function adjacentEdgesOverlap(
  firstStart: ZonePoint,
  firstEnd: ZonePoint,
  secondStart: ZonePoint,
  secondEnd: ZonePoint,
): boolean {
  if (pointsEqual(firstStart, secondStart)) {
    return pointOnSegment(firstEnd, secondStart, secondEnd)
      || pointOnSegment(secondEnd, firstStart, firstEnd);
  }
  if (pointsEqual(firstStart, secondEnd)) {
    return pointOnSegment(firstEnd, secondEnd, secondStart)
      || pointOnSegment(secondStart, firstStart, firstEnd);
  }
  if (pointsEqual(firstEnd, secondStart)) {
    return pointOnSegment(firstStart, secondStart, secondEnd)
      || pointOnSegment(secondEnd, firstStart, firstEnd);
  }
  if (pointsEqual(firstEnd, secondEnd)) {
    return pointOnSegment(firstStart, secondEnd, secondStart)
      || pointOnSegment(secondStart, firstStart, firstEnd);
  }
  return false;
}

function polygonArea(points: readonly ZonePoint[]): number {
  return points.reduce((total, point, index) => {
    const next = points[(index + 1) % points.length];
    return next === undefined ? total : total + point.x * next.y - next.x * point.y;
  }, 0) / 2;
}

export function zoneGeometryIssue(
  points: readonly ZonePoint[],
  closed: boolean,
): ZoneGeometryIssue | undefined {
  if (points.some((point, index) => points.slice(0, index).some((other) => pointsEqual(point, other)))) {
    return "DUPLICATE_POINT";
  }
  if (
    closed
    && points.length >= 3
    && points.slice(2).every((point) => (
      Math.abs(orientation(points[0] as ZonePoint, points[1] as ZonePoint, point))
      <= geometryEpsilon
    ))
  ) {
    return "DEGENERATE";
  }

  const edges = points.slice(0, -1).map((point, index) => ({
    endIndex: index + 1,
    startIndex: index,
    start: point,
    end: points[index + 1] as ZonePoint,
  }));
  if (closed && points.length >= 3) {
    edges.push({
      endIndex: 0,
      startIndex: points.length - 1,
      start: points[points.length - 1] as ZonePoint,
      end: points[0] as ZonePoint,
    });
  }

  for (let firstIndex = 0; firstIndex < edges.length; firstIndex += 1) {
    const first = edges[firstIndex];
    if (first === undefined) continue;
    for (let secondIndex = firstIndex + 1; secondIndex < edges.length; secondIndex += 1) {
      const second = edges[secondIndex];
      if (second === undefined) continue;
      const adjacent = first.startIndex === second.startIndex
        || first.startIndex === second.endIndex
        || first.endIndex === second.startIndex
        || first.endIndex === second.endIndex;
      if (
        segmentsIntersect(first.start, first.end, second.start, second.end)
        && (!adjacent || adjacentEdgesOverlap(first.start, first.end, second.start, second.end))
      ) {
        return "SELF_INTERSECTION";
      }
    }
  }

  if (closed && points.length >= 3 && Math.abs(polygonArea(points)) <= geometryEpsilon) {
    return "DEGENERATE";
  }
  return undefined;
}
