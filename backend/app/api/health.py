from fastapi import APIRouter, HTTPException, Request

router = APIRouter(tags=["health"])


@router.get("/health/live")
def liveness() -> dict[str, str]:
    return {"status": "alive"}


@router.get("/health")
@router.get("/health/ready")
def readiness(request: Request) -> dict[str, str]:
    try:
        with request.app.state.database.engine.begin() as connection:
            connection.exec_driver_sql("SELECT 1").scalar_one()
    except Exception:
        raise HTTPException(503, detail={"code": "UNAVAILABLE"}) from None
    return {"status": "ok"}
