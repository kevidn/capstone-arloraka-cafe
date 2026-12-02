from fastapi import APIRouter

from app.api.v1.auth import router as auth_router
from app.api.v1.dashboard import router as dashboard_router
from app.api.v1.products import router as products_router
from app.api.v1.reports import router as reports_router
from app.api.v1.targets import router as targets_router

api_router = APIRouter(prefix="/v1")

api_router.include_router(auth_router)
api_router.include_router(products_router)
api_router.include_router(reports_router)
api_router.include_router(dashboard_router)
api_router.include_router(targets_router)
