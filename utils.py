import asyncio
from datetime import datetime
import config as C


def now():
    return datetime.now(C.TZ)


async def sleep_until(dt):
    d = (dt - now()).total_seconds()
    if d > 0:
        await asyncio.sleep(d)
