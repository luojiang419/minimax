let serviceBase = location.origin;

export function setServiceBase(base) {
  serviceBase = base || location.origin;
}

export function studioFetch(path, options) {
  const base = path.startsWith('/ai-set/public/') ? location.origin : serviceBase;
  return fetch(new URL(path, base), options);
}
