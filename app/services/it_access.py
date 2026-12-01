"""Acceso al módulo Gestión Activos IT: exclusivo para el área Tecnología (Informática)."""

IT_ASSETS_ONLY_EMAIL = "rodrigo.torres@braincorp.cl"

IT_PAGE_PATHS = {"/network", "/phone-numbers", "/it-assets"}
IT_API_PREFIXES = ("/api/switches", "/api/vlans", "/api/phone-numbers", "/api/it-assets")


def is_it_area_user(user) -> bool:
    """Pertenece al área Tecnología / Informática / IT, con cualquier rol."""
    area = getattr(user, "area", None) if user else None
    name = (area.name if area else "").strip().casefold()
    return name.startswith("tecnolog") or name.startswith("inform") or name == "it"


def is_it_assets_only_user(user) -> bool:
    """Cuenta restringida exclusivamente a Gestión Activos IT."""
    return bool(user and user.email and user.email.strip().casefold() == IT_ASSETS_ONLY_EMAIL)


def is_it_assets_path(path: str) -> bool:
    return path in IT_PAGE_PATHS or path.startswith(IT_API_PREFIXES)
