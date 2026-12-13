function installFrontendGlobals(test, bindings) {
  const saved = new Map();
  for (const [name, value] of Object.entries(bindings)) {
    saved.set(name, Object.getOwnPropertyDescriptor(globalThis, name));
    Object.defineProperty(globalThis, name, { value, writable: true, configurable: true });
  }
  test.after(() => {
    for (const [name, descriptor] of saved) {
      if (descriptor) Object.defineProperty(globalThis, name, descriptor);
      else delete globalThis[name];
    }
  });
}

module.exports = { installFrontendGlobals };
