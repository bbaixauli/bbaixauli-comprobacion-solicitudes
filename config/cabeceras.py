CSP = "; ".join(
    [
        "default-src 'none'", "script-src 'self'", "style-src 'self'", "img-src 'self'",
        "connect-src 'self'", "form-action 'self'", "base-uri 'none'", "frame-ancestors 'none'",
    ]
)  # fmt: skip


class CabecerasMiddleware:
    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        r = self.get_response(request)
        r.headers.setdefault("Content-Security-Policy", CSP)
        r.headers.setdefault("Permissions-Policy", "camera=(), geolocation=(), microphone=()")
        # Ninguna página con datos debe quedar en la caché del navegador o de un proxy.
        if getattr(request, "user", None) is not None and request.user.is_authenticated:
            r.headers.setdefault("Cache-Control", "private, no-store")
        return r
