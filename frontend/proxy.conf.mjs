/**
 * Development-server proxy configuration (Vite format, ESM module).
 *
 * Every backend API context is forwarded to FastAPI (port 8000). The
 * frontend route `/admin` collides with the backend `/admin/*` API
 * prefix (same for `/admin/contexto`, etc.), so each context declares a
 * `bypass`: browser document requests (`Accept: text/html` — deep links
 * and refreshes) are served by the SPA, while API calls
 * (`Accept: application/json`) keep being proxied.
 *
 * Note: `^`-prefixed context keys are treated as regular expressions by
 * Vite — that is how `/catalog` (API) is separated from `/catalogo`
 * (frontend route).
 */

const TARGET = "http://localhost:8000";

/** Do not proxy document requests; let the dev server serve the SPA. */
function bypass(req) {
  if (req.headers.accept?.includes("text/html")) {
    return "/";
  }
}

const apiContext = () => ({
  target: TARGET,
  secure: false,
  changeOrigin: true,
  bypass,
});

export default {
  "/auth": apiContext(),
  "/users": apiContext(),
  "/ideas": apiContext(),
  "/capture": apiContext(),
  "/validation": apiContext(),
  "^/catalog(?!o)": apiContext(),
  "/admin": apiContext(),
  "/notifications": apiContext(),
  "/assistant": apiContext(),
  "/health": apiContext(),
};
