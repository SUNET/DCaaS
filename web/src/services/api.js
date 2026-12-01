/**
 * API client for the onboarding server.
 *
 * Authentication is handled via session cookies (set by the BFF auth flow).
 */

const BASE = "/api/v1";

async function request(method, path, body) {
  const opts = {
    method,
    headers: { "Content-Type": "application/json" },
  };
  if (body !== undefined) {
    opts.body = JSON.stringify(body);
  }
  const resp = await fetch(`${BASE}${path}`, opts);
  if (resp.status === 401) {
    window.location.href = "/auth/login";
    return;
  }
  if (!resp.ok) {
    const detail = await resp.json().catch(() => ({}));
    const msg = Array.isArray(detail.detail)
      ? detail.detail.map((e) => `${e.loc?.slice(1).join(".")}: ${e.msg}`).join("; ")
      : detail.detail?.message || detail.detail || resp.statusText;
    throw new Error(msg);
  }
  return resp.json();
}

// Registration
export function registerServer(payload) {
  return request("POST", "/servers/register", payload);
}

// Bulk import
export function importServers(servers) {
  return request("POST", "/servers/import", servers);
}

// Server list / status
export function listServers(tenant = "") {
  const q = tenant ? `?tenant=${encodeURIComponent(tenant)}` : "";
  return request("GET", `/servers${q}`);
}

export function getServerStatus(id) {
  return request("GET", `/servers/${id}/status`);
}

// Reference data
export function getSites(tenant = "") {
  const q = tenant ? `?tenant=${encodeURIComponent(tenant)}` : "";
  return request("GET", `/reference/sites${q}`);
}

export function getLocations(site, tenant = "") {
  const t = tenant ? `&tenant=${encodeURIComponent(tenant)}` : "";
  return request("GET", `/reference/locations?site=${encodeURIComponent(site)}${t}`);
}

export function getRacks(location, tenant = "") {
  const t = tenant ? `&tenant=${encodeURIComponent(tenant)}` : "";
  return request("GET", `/reference/racks?location=${encodeURIComponent(location)}${t}`);
}

export function getDeviceTypes() {
  return request("GET", "/reference/device-types");
}

export function getDeviceRoles() {
  return request("GET", "/reference/device-roles");
}

export function getPrefixes(tenant = "") {
  const q = tenant ? `?tenant=${encodeURIComponent(tenant)}` : "";
  return request("GET", `/reference/prefixes${q}`);
}

export function getTenants() {
  return request("GET", "/reference/tenants");
}
