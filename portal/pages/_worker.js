// Cloudflare Pages front door for the deploy portal. The portal itself runs on the VM (it needs Jenkins and
// Kubernetes); this passes every request through to it over the Cloudflare tunnel.
const ORIGIN = "https://deploy-showcase.dailybudget.dpdns.org";

export default {
  async fetch(request, env) {
    const url = new URL(request.url);
    const headers = new Headers(request.headers);
    headers.delete("host");
    // the portal limits sign-in attempts per visitor; it trusts this address only with the shared key
    headers.set("X-Portal-Client", request.headers.get("CF-Connecting-IP") || "");
    headers.set("X-Portal-Key", env.PORTAL_PROXY_KEY || "");
    const init = { method: request.method, headers, redirect: "manual" };
    if (request.method !== "GET" && request.method !== "HEAD") init.body = request.body;
    try {
      return await fetch(ORIGIN + url.pathname + url.search, init);
    } catch (e) {
      return new Response("The deploy portal is not reachable right now.", { status: 502 });
    }
  },
};
