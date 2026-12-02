from jose import JWTError, jwt
from fastapi import Request
from fastapi.responses import JSONResponse, RedirectResponse
from starlette.middleware.base import BaseHTTPMiddleware

from app.core.roles import can_use_chat
from app.api.deps import get_token_from_request
from app.core.config import settings
from app.core.database import SessionLocal
from app.models.user import User
from app.models.role import Role
from app.services.natura_access import is_natura_manager
from app.services.it_access import is_it_area_user, is_it_assets_only_user, is_it_assets_path
from sqlalchemy.orm import joinedload, selectinload


_ALLOW = object()


class RoleAccessMiddleware(BaseHTTPMiddleware):
    """Limita a usuarios no administradores a los tres modulos autorizados."""

    public_paths = {"/", "/login", "/favicon.ico", "/sw.js", "/manifest.webmanifest"}
    member_pages = {"/passwords", "/vault", "/directory", "/profile"}
    chat_roles = {"Administrador", "Supervisor"}
    # Rutas permitidas mientras el usuario mantiene una contraseña temporal.
    password_change_paths = {
        "/change-password",
        "/api/auth/change-password",
        "/api/auth/logout",
        "/api/auth/refresh",
    }

    @staticmethod
    def _is_natura_user(user: User) -> bool:
        return bool(user.is_natura_user or (user.email and user.email.lower().endswith("@natura.cl")))

    @staticmethod
    def _has_full_scrum_access(user: User) -> bool:
        return bool(
            user.role
            and user.role.name in {"Administrador", "Supervisor"}
            and user.area
            and user.area.name in {"Administración", "Administracion", "Ventas"}
        )

    async def dispatch(self, request: Request, call_next):
        path = request.url.path

        if path in self.public_paths or path.startswith("/static"):
            return await call_next(request)

        token = get_token_from_request(request)
        if not token:
            return await call_next(request)

        try:
            payload = jwt.decode(token, settings.SECRET_KEY, algorithms=[settings.ALGORITHM])
            user_id = int(payload.get("sub"))
            if payload.get("type") != "access":
                raise ValueError("Invalid token type")
        except (JWTError, TypeError, ValueError):
            return await call_next(request)

        # La decisión se toma con la sesión de BD ya cerrada: así la conexión no queda tomada
        # ("idle in transaction") mientras corre el endpoint, lo que saturaba el pooler de Supabase.
        decision = self._decide(request, path, user_id)
        if decision is _ALLOW:
            return await call_next(request)
        return decision

    def _decide(self, request: Request, path: str, user_id: int):
        db = SessionLocal()
        try:
            user = (
                db.query(User)
                .options(joinedload(User.role).selectinload(Role.permissions), joinedload(User.area), selectinload(User.folder_permissions))
                .filter(User.id == user_id, User.is_active.is_(True))
                .first()
            )
            if not user:
                return _ALLOW

            # Contraseña temporal: nada más está disponible hasta que el usuario la cambie.
            if user.must_change_password:
                if path in self.password_change_paths:
                    return _ALLOW
                if path.startswith("/api/"):
                    return JSONResponse(
                        status_code=403,
                        content={"detail": "Debe cambiar su contraseña temporal antes de continuar."},
                    )
                return RedirectResponse(url="/change-password", status_code=303)

            if is_it_assets_only_user(user):
                if is_it_assets_path(path) or path in {"/api/auth/refresh", "/api/auth/logout"}:
                    return _ALLOW
                if path.startswith("/api/"):
                    return JSONResponse(
                        status_code=403,
                        content={"detail": "Esta cuenta sólo tiene acceso a Gestión Activos IT."},
                    )
                return RedirectResponse(url="/network", status_code=303)

            if user.role.name == "Administrador":
                return _ALLOW

            # Gestión Activos IT: todo el área Tecnología, con cualquier rol.
            # (Los endpoints validan el área de nuevo, también para Administradores.)
            if is_it_area_user(user) and is_it_assets_path(path):
                return _ALLOW

            if self._has_full_scrum_access(user) and self._is_allowed_full_scrum_request(request):
                return _ALLOW

            if is_natura_manager(db, user):
                if self._is_allowed_natura_manager_request(request):
                    return _ALLOW
                if path.startswith("/api/"):
                    return JSONResponse(
                        status_code=403,
                        content={"detail": "Los responsables Natura solo tienen acceso a Gestión Documental."},
                    )
                return RedirectResponse(url="/documents", status_code=303)

            if self._is_natura_user(user):
                if self._is_allowed_natura_request(request):
                    return _ALLOW
                if path.startswith("/api/"):
                    return JSONResponse(
                        status_code=403,
                        content={"detail": "Las cuentas Natura solo tienen acceso a Gestión Documental."},
                    )
                return RedirectResponse(url="/documents", status_code=303)
        finally:
            db.close()

        if self._is_allowed_member_request(request, user):
            return _ALLOW

        if path.startswith("/api/"):
            return JSONResponse(
                status_code=403,
                content={"detail": "Este recurso es exclusivo para administradores."},
            )

        return RedirectResponse(url="/passwords", status_code=303)

    @staticmethod
    def _is_allowed_natura_request(request: Request) -> bool:
        path = request.url.path
        method = request.method

        if path.startswith("/api/auth/"):
            return True
        return path == "/documents" or (path.startswith("/api/documents") and method == "GET")

    @staticmethod
    def _is_allowed_full_scrum_request(request: Request) -> bool:
        path = request.url.path
        method = request.method
        is_task_collection = path.rstrip("/") == "/api/tasks"
        is_task_comment = path.startswith("/api/tasks/") and path.endswith("/comments")
        return (
            path in {"/", "/dashboard", "/admin-chat"}
            or path.startswith("/api/tasks/daily")
            or path.startswith("/api/admin-chat")
            or (
                path.startswith("/api/notes")
                and method in {"GET", "POST", "PUT", "DELETE"}
            )
            or (path == "/api/users/list-minimal" and method == "GET")
            or (
                path.startswith("/api/tasks")
                and (
                    method in {"GET", "PUT", "DELETE"}
                    or (method == "POST" and (is_task_collection or is_task_comment))
                )
            )
        )

    @staticmethod
    def _is_allowed_natura_manager_request(request: Request) -> bool:
        path = request.url.path
        return (
            path.startswith("/api/auth/")
            or path in {"/documents", "/admin", "/admin-chat"}
            or path.startswith("/api/documents")
            or path.startswith("/api/users")
            or path.startswith("/api/areas")
            or path.startswith("/api/roles")
            or path.startswith("/api/admin-chat")
        )

    @staticmethod
    def _is_allowed_member_request(request: Request, user: User) -> bool:
        path = request.url.path
        method = request.method
        role_name = user.role.name

        if can_use_chat(role_name) and (
            path == "/admin-chat" or path.startswith("/api/admin-chat")
        ):
            return True
        if role_name == "Supervisor" and (path == "/admin" or path.startswith("/api/users") or path.startswith("/api/areas") or path.startswith("/api/roles")):
            return True
        if path in {"/", "/dashboard"}:
            return True
        if path == "/calendar" or (path.startswith("/api/events") and method == "GET"):
            return True
        if path.startswith("/api/notes") and method == "GET":
            return True
        # Tareas diarias: cualquiera puede crear y administrar sus propias rutinas.
        if path.startswith("/api/tasks/daily"):
            return True
        if path.startswith("/api/tasks") and (
            method in {"GET", "PUT"}
            or (method == "POST" and path.startswith("/api/tasks/") and path.endswith("/comments"))
        ):
            return True
        if path in RoleAccessMiddleware.member_pages:
            return True
        if path.startswith("/api/auth/"):
            return True
        if path.startswith("/api/collaborators") and method == "GET":
            return True
        if path == "/api/users/list-minimal" and method == "GET":
            return True
        if path == "/documents" or (
            path.startswith("/api/documents")
            and (method == "GET" or any(permission.can_write for permission in user.folder_permissions))
        ):
            return True
        if path.startswith("/api/credentials") and method in {"GET", "POST", "PUT", "DELETE"}:
            return True
        if path == "/api/users/me" and method in {"GET", "PUT"}:
            return True
        return False
