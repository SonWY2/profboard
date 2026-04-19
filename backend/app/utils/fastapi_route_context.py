from __future__ import annotations

from contextvars import ContextVar

from fastapi import FastAPI, Request
from fastapi.routing import APIRoute
from starlette.responses import Response

from backend.app.utils.route_labels import normalize_route_label


current_profboard_route: ContextVar[str | None] = ContextVar("profboard_route", default=None)
current_profboard_method: ContextVar[str | None] = ContextVar("profboard_method", default=None)


class ProfBoardRoute(APIRoute):
    def get_route_handler(self):
        original_route_handler = super().get_route_handler()
        route_label = normalize_route_label(self.path) or self.path

        async def profboard_route_handler(request: Request) -> Response:
            method = request.method.upper()
            route_token = current_profboard_route.set(route_label)
            method_token = current_profboard_method.set(method)
            request.state.profboard_route = route_label
            request.state.profboard_method = method
            try:
                response = await original_route_handler(request)
            finally:
                current_profboard_method.reset(method_token)
                current_profboard_route.reset(route_token)

            response.headers.setdefault("X-ProfBoard-Route", route_label)
            response.headers.setdefault("X-ProfBoard-Method", method)
            return response

        return profboard_route_handler


def install_profboard_route_context(app: FastAPI) -> None:
    app.router.route_class = ProfBoardRoute
