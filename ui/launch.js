/** A mount auto-opens at most once, even on failure. Only the user's retry may try again. */
export function createLauncher(request, open, onState) {
  let pending = null;
  let active = false;
  let attempted = false;
  let epoch = 0;
  function launch() {
    if (!active) return Promise.resolve();
    if (pending) return pending;
    const current = epoch;
    const valid = () => active && current === epoch;
    onState("opening");
    const attempt = Promise.resolve().then(async () => {
      try {
        if (!valid()) return;
        const { serviceId, relativePath } = await request();
        if (!valid()) return;
        await open(serviceId, relativePath);
        if (valid()) onState("opened");
      } catch {
        if (valid()) onState("failed");
      } finally {
        if (pending === attempt) pending = null;
      }
    });
    pending = attempt;
    return attempt;
  }
  function setActive(value) {
    if (value !== active) {
      active = value;
      ++epoch;
      pending = null;
    }
    if (!active || attempted) return;
    attempted = true;
    return launch();
  }
  return { launch, setActive };
}
