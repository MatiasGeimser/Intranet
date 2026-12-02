"""Generación de las tareas diarias (rutinas) del día.

En Vercel no hay un proceso en segundo plano, así que la generación se hace
"a demanda" cada vez que alguien consulta sus tareas; en un servidor normal
también la llama el scheduler cada minuto. Es idempotente: cada rutina se
genera como máximo una vez por día (hora de Chile).
"""
import logging
from datetime import datetime
from zoneinfo import ZoneInfo

from sqlalchemy.orm import Session

from app.models.task import DailyTaskConfig, Task
from app.models.user import User

logger = logging.getLogger(__name__)

CHILE_TZ = ZoneInfo("America/Santiago")


def chile_now() -> datetime:
    """Hora local de Chile sin zona (así se guarda last_triggered_date)."""
    return datetime.now(CHILE_TZ).replace(tzinfo=None)


def _scheduled_minutes(value: str):
    try:
        hour, minute = map(int, (value or "").split(":"))
    except ValueError:
        return None
    return hour * 60 + minute


def generate_due_daily_tasks(db: Session) -> list[dict]:
    """Crea las tareas de las rutinas cuya hora ya llegó hoy.

    Devuelve los avisos por correo pendientes de enviar (para mandarlos fuera
    de la petición). Las rutinas se bloquean con SKIP LOCKED para que dos
    peticiones simultáneas no generen la misma tarea dos veces.
    """
    now = chile_now()
    current_minutes = now.hour * 60 + now.minute
    query = db.query(DailyTaskConfig).filter(DailyTaskConfig.is_active.is_(True))
    if db.bind is not None and db.bind.dialect.name == "postgresql":
        query = query.with_for_update(skip_locked=True)

    notifications = []
    try:
        for config in query.all():
            if config.last_triggered_date and config.last_triggered_date.date() >= now.date():
                continue
            scheduled = _scheduled_minutes(config.schedule_time)
            if scheduled is None or current_minutes < scheduled:
                continue

            config.last_triggered_date = now
            pending = db.query(Task.id).filter(
                Task.daily_task_config_id == config.id,
                Task.status.notin_(("done", "completed")),
            ).first()
            if pending:
                # La de un día anterior sigue abierta: no se duplica.
                continue

            db.add(Task(
                title=config.title,
                description=config.description,
                status="todo",
                created_by_id=config.created_by_id,
                assigned_to_user_id=config.assigned_to_user_id,
                daily_task_config_id=config.id,
            ))
            recipient = db.query(User).filter(User.id == config.assigned_to_user_id).first()
            creator = db.query(User).filter(User.id == config.created_by_id).first()
            if recipient and recipient.email:
                notifications.append({
                    "recipient_email": recipient.email,
                    "recipient_name": recipient.full_name,
                    "task_title": f"[Diaria] {config.title}",
                    "assigner_name": creator.full_name if creator else "Sistema (Automático)",
                    "note_title": "Rutina Diaria",
                })
        db.commit()
    except Exception:
        db.rollback()
        logger.exception("Error generando tareas diarias")
        return []
    return notifications


def send_daily_task_emails(notifications: list[dict]) -> None:
    from app.services.email_service import EmailService

    for payload in notifications:
        try:
            EmailService.send_task_assigned_email(**payload)
        except Exception as exc:
            logger.error("Error al enviar correo de tarea diaria a %s: %s", payload.get("recipient_email"), exc)
