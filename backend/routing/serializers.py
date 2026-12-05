from datetime import timedelta

from django.utils import timezone
from rest_framework import serializers

from .clients.weather import Storm

MAX_DEPARTURE_AHEAD = timedelta(days=3)
MAX_DEPARTURE_BEHIND = timedelta(hours=2)


class RouteRequestSerializer(serializers.Serializer):
    origin = serializers.CharField(max_length=200)
    destination = serializers.CharField(max_length=200)
    departure = serializers.DateTimeField(required=False)
    load_lb = serializers.FloatField(min_value=0, max_value=80_000)
    interval_mi = serializers.ChoiceField(choices=[10, 25, 50], default=25)
    hos = serializers.BooleanField(default=False)
    scenario = serializers.ChoiceField(choices=["live", "storm"], default="live")

    def validate_departure(self, value):
        now = timezone.now()
        if value < now - MAX_DEPARTURE_BEHIND:
            raise serializers.ValidationError("Departure is in the past.")
        if value > now + MAX_DEPARTURE_AHEAD:
            raise serializers.ValidationError("Departure must be within the next 3 days (forecast range).")
        return value

    def validate(self, attrs):
        attrs.setdefault("departure", timezone.now())
        if attrs["origin"].strip().lower() == attrs["destination"].strip().lower():
            raise serializers.ValidationError("Origin and destination are the same.")
        return attrs


class HeatmapRequestSerializer(serializers.Serializer):
    bbox = serializers.CharField()
    start = serializers.DateTimeField(required=False)
    hours = serializers.IntegerField(min_value=1, max_value=48, default=48)
    load_lb = serializers.FloatField(min_value=0, max_value=80_000, default=0)
    storm = serializers.CharField(required=False)

    def validate_storm(self, value):
        try:
            lat, lon, peak = (float(x) for x in value.split(","))
        except ValueError as exc:
            raise serializers.ValidationError("storm must be lat,lon,peak_unix_seconds") from exc
        return Storm(lat=lat, lon=lon, peak_ts=peak)

    def validate_bbox(self, value):
        try:
            west, south, east, north = (float(x) for x in value.split(","))
        except ValueError as exc:
            raise serializers.ValidationError("bbox must be west,south,east,north") from exc
        if not (-180 <= west < east <= 180 and -85 <= south < north <= 85):
            raise serializers.ValidationError("bbox is out of range or inverted")
        if (east - west) * (north - south) > 900:
            raise serializers.ValidationError("bbox is too large (max 900 square degrees)")
        return west, south, east, north

    def validate(self, attrs):
        attrs.setdefault("start", timezone.now())
        return attrs
