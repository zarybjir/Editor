// Calls of the local server. Every call carries the token written into the page by the server.

const TOKEN = document.querySelector('meta[name="mapa-token"]').content;

export class ApiError extends Error {}

async function call(method, route, payload) {
  let response;
  try {
    response = await fetch(`/api/${route}`, {
      method,
      headers: { "X-Mapa-Token": TOKEN, ...(payload ? { "Content-Type": "application/json" } : {}) },
      body: payload ? JSON.stringify(payload) : undefined,
    });
  } catch (error) {
    throw new ApiError("Aplikace neodpovídá. Okno s běžící aplikací je pravděpodobně zavřené – spusťte ji znovu.");
  }
  let data = null;
  try {
    data = await response.json();
  } catch (error) {
    data = null;
  }
  if (!response.ok) throw new ApiError((data && data.error) || `Požadavek selhal (${response.status}).`);
  return data;
}

export function get(route, params = {}) {
  const query = new URLSearchParams(params).toString();
  return call("GET", query ? `${route}?${query}` : route);
}

export function post(route, payload = {}) {
  return call("POST", route, payload);
}
