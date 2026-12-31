/** Auto-open only once; retry remains an explicit operation, and concurrent opens coalesce. */
export function createLauncher(request, open, onState) {
  let pending = null;
  let opened = false;
  function launch() {
    if (pending) return pending;
    onState("opening");
    pending = Promise.resolve().then(async () => {
      try {
        const { serviceId, relativePath } = await request();
        await open(serviceId, relativePath);
        opened = true;
        onState("opened");
      } catch {
        onState("failed");
      } finally {
        pending = null;
      }
    });
    return pending;
  }
  return { launch, autoOpen: () => (opened ? Promise.resolve() : launch()) };
}
