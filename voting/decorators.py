"""Server-side role-based access control (Section 3.8, item 2)."""
from functools import wraps

from django.contrib.auth.views import redirect_to_login
from django.core.exceptions import PermissionDenied


def role_required(role):
    def decorator(view):
        @wraps(view)
        def wrapper(request, *args, **kwargs):
            if not request.user.is_authenticated:
                return redirect_to_login(request.get_full_path())
            if request.user.role != role or not request.user.is_active:
                raise PermissionDenied("You do not have permission to access this page.")
            return view(request, *args, **kwargs)
        return wrapper
    return decorator


admin_required = role_required("admin")
voter_required = role_required("voter")
