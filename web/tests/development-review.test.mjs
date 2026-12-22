import assert from "node:assert/strict";
import test from "node:test";
import { parseReviewJsonl } from "../src/app/development-review/parse.ts";
import { matchingRecords, recordCandidates, ruleIds, summarizeCandidates } from "../src/app/development-review/summary.ts";

test("parses spatial observations and reports unknown completeness", () => {
  const output = parseReviewJsonl('{"type":"metadata","schema_version":1}\n{"type":"frame","frame_index":0,"timestamp_s":0,"observations":[]}');
  assert.equal(output.kind, "spatial");
  assert.equal(output.complete, null);
  assert.equal(output.records.length, 1);
});

test("finds individual rule IDs and multiple candidates in a frame", () => {
  const start = {type: "run_started", schema_version: 1, development_only: true,
    count_configuration: {}, spatial_configuration: {}};
  const frame = {type: "frame", frame_index: 4, timestamp_s: 1, count_candidates: [{rule_id: "workers"}, {rule_id: "forklifts"}],
    proximity_observations: [], proximity_candidates: [{worker_track_id: 1, vehicle_track_id: 2}],
    stationary_candidates: [{rule_id: "parked"}], line_crossing_candidates: []};
  const result = parseReviewJsonl([start, frame].map(JSON.stringify).join("\n"));
  assert.deepEqual(ruleIds(result), ["forklifts", "parked", "workers"]);
  assert.equal(recordCandidates(result, result.records[0]).length, 4);
  assert.equal(recordCandidates(result, result.records[0])[2].ruleId, null);
  assert.deepEqual(matchingRecords(result, "count", "forklifts"), [0]);
  assert.deepEqual(matchingRecords(result, "stationary", "forklifts"), []);
  assert.deepEqual(matchingRecords(result, "all", "parked"), [0]);
});

test("distinguishes completed and interrupted count runs", () => {
  const start = '{"type":"run_started","development_only":true}';
  const candidate = '{"type":"zone_count_candidate","frame_index":3}';
  assert.equal(parseReviewJsonl(`${start}\n${candidate}`).complete, false);
  assert.equal(parseReviewJsonl(`${start}\n${candidate}\n{"type":"run_completed","frames":4,"events":1}`).complete, true);
  assert.throws(() => parseReviewJsonl(`${start}\n${candidate}\n{"type":"run_completed","frames":4,"events":0}`));
});

test("rejects malformed and unsupported files", () => {
  assert.throws(() => parseReviewJsonl(""));
  assert.throws(() => parseReviewJsonl("not json"));
  assert.throws(() => parseReviewJsonl('{"type":"metadata","schema_version":2}'));
  assert.throws(() => parseReviewJsonl('{"type":"metadata","schema_version":1}\n{"type":"frame"}'));
  assert.throws(() => parseReviewJsonl('{"type":"run_started","development_only":false}'));
});

test("parses combined frames and validates completion totals", () => {
  const start = '{"type":"run_started","schema_version":1,"development_only":true,"count_configuration":{},"spatial_configuration":{}}';
  const frame = '{"type":"frame","frame_index":0,"timestamp_s":0,"count_candidates":[{}],"proximity_observations":[{}],"proximity_candidates":[{},{}]}';
  const completed = '{"type":"run_completed","frames":1,"count_candidates":1,"proximity_candidates":2}';
  assert.equal(parseReviewJsonl(`${start}\n${frame}`).complete, false);
  const result = parseReviewJsonl(`${start}\n${frame}\n${completed}`);
  assert.equal(result.kind, "combined");
  assert.equal(result.complete, true);
  assert.equal(result.records.length, 1);
  assert.throws(() => parseReviewJsonl(`${start}\n${frame}\n{"type":"run_completed","frames":1,"count_candidates":0,"proximity_candidates":2}`));
  assert.throws(() => parseReviewJsonl(`${start}\n{"type":"frame","frame_index":0,"timestamp_s":0}`));
});

test("preserves valid records when an interrupted final line is truncated", () => {
  const start = '{"type":"run_started","schema_version":1,"development_only":true,"count_configuration":{},"spatial_configuration":{}}';
  const frame = '{"type":"frame","frame_index":0,"timestamp_s":0,"count_candidates":[],"proximity_observations":[],"proximity_candidates":[]}';
  const partial = parseReviewJsonl(`${start}\n${frame}\n{"type":"frame"`);
  assert.equal(partial.complete, false);
  assert.equal(partial.truncated, true);
  assert.equal(partial.records.length, 1);
  assert.throws(() => parseReviewJsonl(`${start}\nnot json\n${frame}`));
  assert.throws(() => parseReviewJsonl(`${start}\nnot json\n`));
});

test("validates optional stationary and line-crossing candidate totals", () => {
  const start = '{"type":"run_started","schema_version":1,"development_only":true,"count_configuration":{},"spatial_configuration":{}}';
  const frame = '{"type":"frame","frame_index":0,"timestamp_s":0,"count_candidates":[],"proximity_observations":[],"proximity_candidates":[],"stationary_candidates":[{}],"line_crossing_candidates":[{},{}]}';
  const completion = '{"type":"run_completed","frames":1,"count_candidates":0,"proximity_candidates":0,"stationary_candidates":1,"line_crossing_candidates":2}';
  assert.equal(parseReviewJsonl(`${start}\n${frame}\n${completion}`).complete, true);
  assert.equal(parseReviewJsonl(`${start}\n${frame}`).complete, false);
  assert.throws(() => parseReviewJsonl(`${start}\n${frame}\n${completion.replace('"stationary_candidates":1', '"stationary_candidates":0')}`));
  assert.throws(() => parseReviewJsonl(`${start}\n${frame.replace('"line_crossing_candidates":[{},{}]', '"line_crossing_candidates":2')}`));
  assert.throws(() => parseReviewJsonl(`${start}\n${frame}\n{"type":"frame","frame_index":1,"timestamp_s":1,"count_candidates":[],"proximity_observations":[],"proximity_candidates":[]}`));
});

test("walkway candidates appear in totals, rule IDs and filters", () => {
  const start = {type:"run_started", schema_version:1, development_only:true, count_configuration:{}, spatial_configuration:{}};
  const frame = {type:"frame", frame_index:0, timestamp_s:0, count_candidates:[], proximity_observations:[], proximity_candidates:[],
    walkway_traffic_candidates:[{rule_id:"walkway-1", person_track_id:3}]};
  const end = {type:"run_completed",frames:1,count_candidates:0,proximity_candidates:0,walkway_traffic_candidates:1};
  const output = [start, frame, end].map((item) => JSON.stringify(item)).join("\n");
  const review = parseReviewJsonl(output);
  assert.equal(summarizeCandidates(review).walkway, 1);
  assert.deepEqual(ruleIds(review), ["walkway-1"]);
  assert.deepEqual(matchingRecords(review, "walkway", "walkway-1"), [0]);
  assert.equal(recordCandidates(review, review.records[0])[0].kind, "walkway");
  assert.throws(() => parseReviewJsonl([start, frame, {...end, walkway_traffic_candidates:0}].map((item) => JSON.stringify(item)).join("\n")));
  assert.throws(() => parseReviewJsonl([start, {...frame, walkway_traffic_candidates:"invalid"}].map((item) => JSON.stringify(item)).join("\n")));
  const empty = parseReviewJsonl([start, {...end, frames:0, walkway_traffic_candidates:0}].map((item) => JSON.stringify(item)).join("\n"));
  assert.equal(summarizeCandidates(empty).walkway, 0);
  assert.equal(summarizeCandidates(empty).line, null);
});

test("enabled walkway requires frame fields and a completion total", () => {
  const start = {type:"run_started", schema_version:1, development_only:true, count_configuration:{}, spatial_configuration:{}, walkway_traffic_configuration:{rule_id:"walkway-1"}};
  const frame = {type:"frame", frame_index:0, timestamp_s:0, count_candidates:[], proximity_observations:[], proximity_candidates:[]};
  const end = {type:"run_completed",frames:1,count_candidates:0,proximity_candidates:0};
  const file = (...records) => records.map((record) => JSON.stringify(record)).join("\n");
  assert.throws(() => parseReviewJsonl(file(start, frame)));
  assert.throws(() => parseReviewJsonl(file(start, {...frame, walkway_traffic_candidates:[]}, end)));
  assert.throws(() => parseReviewJsonl(file(start, {...end, frames:0})));
  assert.equal(parseReviewJsonl(file(start, {...end, frames:0, walkway_traffic_candidates:0})).complete, true);
  assert.equal(parseReviewJsonl(file(start, {...frame, walkway_traffic_candidates:[]})).complete, false);
  assert.equal(parseReviewJsonl(file({...start, walkway_traffic_configuration:null}, frame, end)).complete, true);
  assert.equal(parseReviewJsonl(file({...start, walkway_traffic_configuration:undefined}, frame, end)).complete, true);
});

test("distinguishes disabled, empty and invalid PPE associations", () => {
  const base = {type: "run_started", schema_version: 1, development_only: true,
    count_configuration: {}, spatial_configuration: {}};
  const frame = {type: "frame", frame_index: 0, timestamp_s: 0, count_candidates: [],
    proximity_observations: [], proximity_candidates: []};
  const run = (config, ppe) => [JSON.stringify({...base, ppe_association_configuration: config}),
    JSON.stringify({...frame, visible_ppe_associations: ppe})].join("\n");
  assert.equal(parseReviewJsonl(run(null, null)).records[0].visible_ppe_associations, null);
  assert.deepEqual(parseReviewJsonl(run({labels: ["hard-hat"]}, [])).records[0].visible_ppe_associations, []);
  assert.throws(() => parseReviewJsonl(run({labels: ["hard-hat"]}, null)));
  assert.throws(() => parseReviewJsonl(run(null, [])));
  assert.throws(() => parseReviewJsonl(run({labels: ["hard-hat"]}, "invalid")));
});

test("summarizes and filters candidates without treating missing fields as zero", () => {
  const start = {type: "run_started", schema_version: 1, development_only: true,
    count_configuration: {}, spatial_configuration: {}};
  const frame = (index, count, proximity) => ({type: "frame", frame_index: index, timestamp_s: index,
    count_candidates: count, proximity_observations: [], proximity_candidates: proximity});
  const result = parseReviewJsonl([start, frame(0, [], []), frame(1, [{}], [{}, {}]), frame(2, [], [{}])]
    .map(JSON.stringify).join("\n"));
  assert.deepEqual(summarizeCandidates(result), {count: 1, proximity: 3, stationary: null, line: null, walkway: null});
  assert.deepEqual(matchingRecords(result, "all"), [0, 1, 2]);
  assert.deepEqual(matchingRecords(result, "count"), [1]);
  assert.deepEqual(matchingRecords(result, "proximity"), [1, 2]);
  assert.deepEqual(matchingRecords(result, "stationary"), []);
  const count = parseReviewJsonl('{"type":"run_started","development_only":true}\n{"type":"zone_count_candidate","frame_index":3}');
  assert.equal(summarizeCandidates(count).count, 1);
  assert.deepEqual(matchingRecords(count, "count"), [0]);
});
