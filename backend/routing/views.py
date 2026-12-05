import logging

from django.conf import settings
from django.http import FileResponse, Http404
from rest_framework import status
from rest_framework.decorators import api_view
from rest_framework.response import Response

from . import heatmap, planner
from .clients import geocode
from .clients.http import UpstreamError
from .serializers import HeatmapRequestSerializer, RouteRequestSerializer

log = logging.getLogger(__name__)


def _upstream_failed(exc: UpstreamError) -> Response:
    log.warning("upstream failure: %s", exc)
    return Response({"error": str(exc)}, status=status.HTTP_502_BAD_GATEWAY)


@api_view(["GET"])
def health(request):
    return Response({"ok": True})


@api_view(["GET"])
def geocode_search(request):
    q = request.query_params.get("q", "")
    if len(q.strip()) < 3:
        return Response({"results": []})
    try:
        places = geocode.search(q, limit=5)
    except UpstreamError as exc:
        return _upstream_failed(exc)
    return Response({"results": [p.as_dict() for p in places]})


@api_view(["POST"])
def routes(request):
    s = RouteRequestSerializer(data=request.data)
    if not s.is_valid():
        return Response({"error": "Invalid request", "fields": s.errors}, status=status.HTTP_400_BAD_REQUEST)
    try:
        result = planner.plan(planner.PlanRequest(**s.validated_data))
    except UpstreamError as exc:
        return _upstream_failed(exc)
    return Response(result)


@api_view(["GET"])
def heatmap_grid(request):
    s = HeatmapRequestSerializer(data=request.query_params)
    if not s.is_valid():
        return Response({"error": "Invalid request", "fields": s.errors}, status=status.HTTP_400_BAD_REQUEST)
    d = s.validated_data
    try:
        result = heatmap.build(d["bbox"], d["start"], d["hours"], d["load_lb"], d.get("storm"))
    except UpstreamError as exc:
        return _upstream_failed(exc)
    return Response(result)


def spa(request, path=""):
    """Serve the built React app for any non-API path."""
    index = settings.FRONTEND_DIST / "index.html"
    if not index.exists():
        raise Http404("Frontend not built. Run `npm run build` in frontend/.")
    return FileResponse(index.open("rb"), content_type="text/html")
