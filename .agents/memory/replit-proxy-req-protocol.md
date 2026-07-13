---
name: Replit proxy req.protocol quirk
description: Express req.protocol reports the wrong scheme behind Replit's proxy — affects any code building absolute URLs (object storage links, webhooks, etc.)
---

Replit's preview/dev proxy terminates TLS and forwards plain HTTP to the
container. An Express app's `req.protocol` therefore always reports
`"http"`, even when the externally reachable URL is `https://...`.

**Why:** Building an absolute URL with `req.protocol` (e.g.
`` `${req.protocol}://${req.get("host")}${path}` ``) silently produces an
`http://` URL that is unreachable from outside the container — external
services (or even `curl` from the shell) get a connection failure, not an
auth error, which makes it look like a CORS/network problem rather than a
scheme problem.

**How to apply:** When building an absolute URL from a request (e.g. for
object-storage public links, webhook callback URLs, uploaded-file URLs
returned to a third-party API), use the `x-forwarded-proto` header if
present and default to `"https"` — never trust `req.protocol` directly.
`app.set("trust proxy", true)` does not fix this on its own unless
`req.protocol` is actually consulted downstream from the header.
