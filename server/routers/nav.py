"""Read-only route geometry for the presentation and glasses maps."""

from fastapi import APIRouter, Response

from server.core.flow import nav_route_view

router = APIRouter()


@router.get("/api/nav/route")
async def nav_route(response: Response) -> dict:
    response.headers["Cache-Control"] = "no-store"
    return nav_route_view()
