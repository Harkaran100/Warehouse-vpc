import assert from "node:assert/strict";
import test from "node:test";

import { zoneGeometryIssue } from "../src/app/zone-geometry.ts";

test("zone geometry accepts open tracing and a simple finished polygon", () => {
  const rectangle = [
    { x: 10, y: 10 },
    { x: 110, y: 10 },
    { x: 110, y: 90 },
    { x: 10, y: 90 },
  ];

  assert.equal(zoneGeometryIssue(rectangle, false), undefined);
  assert.equal(zoneGeometryIssue(rectangle, true), undefined);
});

test("zone geometry detects a crossing as soon as the crossing edge is added", () => {
  const crossedTrace = [
    { x: 10, y: 10 },
    { x: 110, y: 90 },
    { x: 110, y: 10 },
    { x: 10, y: 90 },
  ];

  assert.equal(zoneGeometryIssue(crossedTrace.slice(0, 3), false), undefined);
  assert.equal(zoneGeometryIssue(crossedTrace, false), "SELF_INTERSECTION");
});

test("zone geometry rejects an adjacent-edge U-turn without rejecting forward tracing", () => {
  assert.equal(zoneGeometryIssue([
    { x: 10, y: 10 },
    { x: 110, y: 10 },
    { x: 60, y: 10 },
  ], false), "SELF_INTERSECTION");
  assert.equal(zoneGeometryIssue([
    { x: 10, y: 10 },
    { x: 60, y: 10 },
    { x: 110, y: 10 },
  ], false), undefined);
});

test("zone geometry rejects an intersecting closing edge, duplicate point, and flat polygon", () => {
  assert.equal(zoneGeometryIssue([
    { x: 10, y: 10 },
    { x: 110, y: 10 },
    { x: 10, y: 90 },
    { x: 110, y: 90 },
  ], true), "SELF_INTERSECTION");
  assert.equal(zoneGeometryIssue([
    { x: 10, y: 10 },
    { x: 110, y: 10 },
    { x: 10, y: 10 },
  ], false), "DUPLICATE_POINT");
  assert.equal(zoneGeometryIssue([
    { x: 10, y: 10 },
    { x: 60, y: 10 },
    { x: 110, y: 10 },
  ], true), "DEGENERATE");
});
