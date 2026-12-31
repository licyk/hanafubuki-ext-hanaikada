import test from "node:test";
import assert from "node:assert/strict";
import { createLauncher } from "../ui/launch.js";

test("startup opens the exactly scoped native service once", async () => {
  const calls = [];
  const launcher = createLauncher(
    async () => ({ serviceId: "service", relativePath: "/?scope=one#/browse" }),
    async (...args) => { calls.push(args); },
    () => {},
  );
  await Promise.all([launcher.autoOpen(), launcher.autoOpen()]);
  await launcher.autoOpen();
  assert.deepEqual(calls, [["service", "/?scope=one#/browse"]]);
});

test("failed launch can be retried", async () => {
  const states = [];
  let attempt = 0;
  const launcher = createLauncher(
    async () => { if (!attempt++) throw new Error("offline"); return { serviceId: "service", relativePath: "/" }; },
    async () => {},
    (state) => states.push(state),
  );
  await launcher.autoOpen();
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
  await launcher.autoOpen();
  await launcher.launch();
  assert.deepEqual(states, ["opening", "failed", "opening", "opened"]);
});
