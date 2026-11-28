"""Version 1 API router."""

from fastapi import APIRouter

from app.api.v1 import (
    ai,
    auth,
    businesses,
    catalog,
    intelligence,
    prices,
    projects,
    social,
)

api_router = APIRouter(prefix="/api/v1")
api_router.include_router(auth.router)
api_router.include_router(ai.router)
api_router.include_router(catalog.router)
api_router.include_router(businesses.router)
api_router.include_router(intelligence.router)
api_router.include_router(prices.router)
api_router.include_router(projects.router)
api_router.include_router(projects.competitors_router)
api_router.include_router(social.router)

__all__ = ["api_router"]
