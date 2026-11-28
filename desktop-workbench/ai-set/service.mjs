let serviceBase = location.origin;

export function setServiceBase(base) {
  serviceBase = base || location.origin;
}

export function studioUrl(path) {
  const base = path.startsWith('/ai-set/public/') ? location.origin : serviceBase;
  return new URL(path, base).href;
}

export function studioFetch(path, options) {
  return fetch(studioUrl(path), options);
}
