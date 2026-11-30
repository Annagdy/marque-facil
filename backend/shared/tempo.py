from datetime import datetime
from zoneinfo import ZoneInfo

from shared.config import TZ_CLINICA


def agora() -> datetime:
    return datetime.now(ZoneInfo(TZ_CLINICA)).replace(tzinfo=None)
