"""API pública versionada (``/api/v1``) según ME-ContratosAPI, edición 1.3."""

from fastapi import APIRouter

from vecindapp.api.v1 import access, context, events, notices

router = APIRouter()
for module in (access, context, events, notices):
    router.include_router(module.router)
