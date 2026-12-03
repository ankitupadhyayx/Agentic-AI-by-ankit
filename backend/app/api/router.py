"""Central API v1 router aggregator."""

from fastapi import APIRouter

from app.api.routes import auth, evidence, gateway, health, reports, research, sources, system

api_router = APIRouter()
api_router.include_router(health.router)
api_router.include_router(auth.router)
api_router.include_router(gateway.router)
api_router.include_router(research.router)
api_router.include_router(research.history_router)
api_router.include_router(sources.router)
api_router.include_router(evidence.router)
api_router.include_router(reports.router)
api_router.include_router(system.router)
