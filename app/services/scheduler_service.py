import logging
from apscheduler.schedulers.background import BackgroundScheduler
from apscheduler.triggers.interval import IntervalTrigger
from sqlalchemy.orm import Session
from app.core.database import SessionLocal

logger = logging.getLogger(__name__)

class SchedulerService:
    def __init__(self):
        self.scheduler = BackgroundScheduler()

    def start(self):
        # Programar la verificación de tareas diarias para que corra cada minuto
        self.scheduler.add_job(
            self.check_daily_tasks,
            IntervalTrigger(minutes=1),
            id='check_daily_tasks_job',
            replace_existing=True
        )
        self.scheduler.start()
        logger.info("====== SCHEDULER INICIADO: Verificando tareas diarias cada minuto ======")

    def stop(self):
        self.scheduler.shutdown()
        logger.info("====== SCHEDULER DETENIDO ======")

    def check_daily_tasks(self):
        """Genera las rutinas cuya hora ya llegó (misma lógica que en Vercel)."""
        from app.services.daily_tasks import generate_due_daily_tasks, send_daily_task_emails

        db: Session = SessionLocal()
        try:
            notifications = generate_due_daily_tasks(db)
        finally:
            db.close()
        send_daily_task_emails(notifications)

# Instancia global (singleton)
scheduler_service = SchedulerService()
