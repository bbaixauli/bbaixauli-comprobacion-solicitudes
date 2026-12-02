from functools import wraps

from django.core.exceptions import PermissionDenied


def solo_admin(vista):
    @wraps(vista)
    def envoltura(request, *args, **kwargs):
        if not request.user.is_authenticated or not request.user.es_admin:
            raise PermissionDenied
        return vista(request, *args, **kwargs)

    return envoltura


class RolMiddleware:
    """Toda vista exige el rol gestor o superior salvo las marcadas como públicas."""

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        return self.get_response(request)

    def process_view(self, request, vista, args, kwargs):
        # login_not_required marca la vista con login_required = False. Los anónimos los
        # redirige antes LoginRequiredMiddleware.
        if getattr(vista, "login_required", True) and not request.user.es_gestor:
            raise PermissionDenied
