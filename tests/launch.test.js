import test from "node:test";
import assert from "node:assert/strict";
import { createLauncher } from "../ui/launch.js";

test("startup opens the exactly scoped native service once", async () => {
  const calls = [];
  const launcher = createLauncher(
    async () => ({ serviceId: "service", relativePath: "/?scope=one#/search" }),
    async (...args) => { calls.push(args); },
    () => {},
  );
  await Promise.all([launcher.setActive(true), launcher.setActive(true)]);
  await launcher.setActive(true);
  assert.deepEqual(calls, [["service", "/?scope=one#/search"]]);
});

test("failed launch can be retried", async () => {
  const states = [];
  let attempt = 0;
  const launcher = createLauncher(
    async () => { if (!attempt++) throw new Error("offline"); return { serviceId: "service", relativePath: "/" }; },
    async () => {},
    (state) => states.push(state),
  );
  await launcher.setActive(true);
  await launcher.launch();
  assert.deepEqual(states, ["opening", "failed", "opening", "opened"]);
});

test("an immediate bridge failure also releases the pending request", async () => {
  const states = [];
  let attempt = 0;
  const launcher = createLauncher(
    () => { if (!attempt++) throw new Error("not ready"); return { serviceId: "service", relativePath: "/" }; },
    async () => {},
    (state) => states.push(state),
  );
  await launcher.setActive(true);
  await launcher.launch();
  assert.deepEqual(states, ["opening", "failed", "opening", "opened"]);
});

test("repeated active state after failure never retries automatically", async () => {
  let attempts = 0;
  const states = [];
  const launcher = createLauncher(
    async () => { ++attempts; throw new Error("offline"); },
    async () => { assert.fail("must not open"); },
    (state) => states.push(state),
  );
  await launcher.setActive(true);
  await launcher.setActive(true);
  assert.equal(attempts, 1);
  assert.deepEqual(states, ["opening", "failed"]);
});

test("deactivation before a delayed response invalidates the opening intent", async () => {
  const calls = [];
  const states = [];
  let resolve;
  const response = new Promise((done) => { resolve = done; });
  const launcher = createLauncher(
    () => response,
    async (...args) => { calls.push(args); },
    (state) => states.push(state),
  );
  const pending = launcher.setActive(true);
  await Promise.resolve(); // the request is now in flight
  launcher.setActive(false);
  resolve({ serviceId: "old", relativePath: "/" });
  await pending;
  assert.deepEqual(calls, []);
  assert.deepEqual(states, ["opening"]);
});

test("revoked activation never sends an open request that has not started yet", async () => {
  const launcher = createLauncher(
    () => { assert.fail("request must not start"); },
    () => { assert.fail("must not open"); },
    () => {},
  );
  const pending = launcher.setActive(true);
  launcher.setActive(false);
  await pending;
});

test("manual retry after reactivation is not blocked by a revoked response", async () => {
  let resolve;
  let attempts = 0;
  const calls = [];
  const launcher = createLauncher(
    () => attempts++ === 0
      ? new Promise((done) => { resolve = done; })
      : Promise.resolve({ serviceId: "new", relativePath: "/?scope=B#/search" }),
    async (...args) => { calls.push(args); },
    () => {},
  );
  const stale = launcher.setActive(true);
  await Promise.resolve();
  launcher.setActive(false);
  launcher.setActive(true);
  await launcher.launch();
  resolve({ serviceId: "old", relativePath: "/?scope=A#/search" });
  await stale;
  assert.deepEqual(calls, [["new", "/?scope=B#/search"]]);
});
