"""临时维护接口：返回一次性「完成时间修正」的执行结果并支持确认提示。"""

from fastapi import APIRouter, Depends

from app.api.auth import get_current_user
from app.models.user import User
from app.services.complete_at_fix import acknowledge_fix, read_fix_status

router = APIRouter(prefix="/api/maintenance", tags=["maintenance"])


@router.get("/complete-at-fix")
def complete_at_fix_status(_: User = Depends(get_current_user)) -> dict:
    status = read_fix_status()
    if status is None:
        return {"executed": False}
    return {"executed": True, **status}


@router.post("/complete-at-fix/ack")
def complete_at_fix_ack(_: User = Depends(get_current_user)) -> dict:
    return {"ok": acknowledge_fix()}
