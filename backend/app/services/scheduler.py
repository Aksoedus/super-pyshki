import threading
import logging
from app.services.automation import claim, execute
from app.services.payments import reconcile


class Scheduler:
    def __init__(self, database, gigachat, yookassa):
        self.database, self.gigachat, self.yookassa = database, gigachat, yookassa
        self.stop_event = threading.Event()
        self.thread = threading.Thread(target=self.loop, name="mark1-scheduler", daemon=True)

    def start(self):
        self.thread.start()

    def loop(self):
        while not self.stop_event.wait(5):
            try:
                reconcile(self.database, self.yookassa)
                job = claim(self.database)
                if job:
                    execute(self.database, self.gigachat, job)
            except Exception:
                # The next tick retries. Provider data and credentials never enter logs.
                logging.getLogger("mark1").warning("scheduler_tick_failed")

    def close(self):
        self.stop_event.set()
        self.thread.join(timeout=90)
