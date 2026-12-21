from functools import lru_cache

from cryptography.fernet import Fernet
from pydantic import Field, SecretStr, field_validator, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

from app.pilot_pois import load_pilot_pois
from app.road_routing import validate_provider_base
from app.service_area import PolygonServiceArea, parse_service_area


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=".env", extra="ignore", hide_input_in_errors=True
    )
    db_host: str = "localhost"
    db_port: int = Field(default=5432, ge=1, le=65535)
    db_name: str = "namma_ride"
    db_user: str = "namma"
    db_password: SecretStr = Field(min_length=16)
    admin_api_key: SecretStr = Field(min_length=32)
    jwt_secret: SecretStr = Field(min_length=32)
    otp_pepper: SecretStr = Field(min_length=32)
    pilot_otp_admin_api_key: SecretStr = Field(min_length=32)
    pilot_otp_encryption_key: SecretStr = Field(min_length=44, max_length=44)
    expose_test_otp: bool = False
    google_server_client_id: str = ""
    google_session_generation: str = "1"
    smtp_host: str = ""
    smtp_username: str = ""
    smtp_password: SecretStr = SecretStr("")
    otp_ttl_seconds: int = Field(default=300, ge=60, le=900)
    otp_request_limit: int = Field(default=5, ge=1, le=20)
    otp_request_window_seconds: int = Field(default=900, ge=60, le=3600)
    jwt_ttl_minutes: int = Field(default=720, ge=15, le=1440)
    pilot_service_area: str = ""
    pilot_pickup_only: bool = False
    pilot_return_pickup_area: str = ""
    route_osrm_base_url: str = ""
    place_photon_base_url: str = ""
    pilot_poi_catalog_json: str = ""
    matching_radius_km: float = Field(default=8.0, gt=0, le=25)
    location_max_age_seconds: int = Field(default=120, ge=30, le=600)
    location_max_accuracy_m: float = Field(default=100.0, gt=0, le=500)
    location_min_interval_seconds: int = Field(default=5, ge=1, le=60)
    dispatch_offer_seconds: int = Field(default=30, ge=10, le=120)
    fare_auto_base_paise: int = Field(default=5000, ge=1, le=100000)
    fare_auto_included_tenths_km: int = Field(default=18, ge=0, le=1000)
    fare_auto_per_km_paise: int = Field(default=2500, ge=0, le=100000)
    fare_car_base_paise: int = Field(default=9000, ge=1, le=100000)
    fare_car_included_tenths_km: int = Field(default=10, ge=0, le=1000)
    fare_car_per_km_paise: int = Field(default=3000, ge=0, le=100000)
    fare_bike_base_paise: int = Field(default=3000, ge=1, le=100000)
    fare_bike_included_tenths_km: int = Field(default=10, ge=0, le=1000)
    fare_bike_per_km_paise: int = Field(default=1000, ge=0, le=100000)
    cors_origins: list[str] = ["http://localhost:5173"]

    @field_validator("route_osrm_base_url")
    @classmethod
    def validate_route_provider(cls, value: str) -> str:
        return validate_provider_base(value, "osrm")

    @field_validator("place_photon_base_url")
    @classmethod
    def validate_place_provider(cls, value: str) -> str:
        return validate_provider_base(value, "photon")

    @field_validator("pilot_poi_catalog_json")
    @classmethod
    def validate_place_catalog(cls, value: str) -> str:
        load_pilot_pois(value)
        return value.strip()

    @field_validator("pilot_service_area", "pilot_return_pickup_area")
    @classmethod
    def validate_service_area(cls, value: str) -> str:
        parse_service_area(value)
        return value.strip()

    @field_validator(
        "db_password",
        "admin_api_key",
        "jwt_secret",
        "otp_pepper",
        "pilot_otp_admin_api_key",
        "pilot_otp_encryption_key",
    )
    @classmethod
    def reject_example_secrets(cls, value: SecretStr) -> SecretStr:
        if value.get_secret_value().startswith("replace-"):
            raise ValueError("Generate a random secret; do not use the example value")
        return value

    @field_validator("pilot_otp_encryption_key")
    @classmethod
    def validate_fernet_key(cls, value: SecretStr) -> SecretStr:
        try:
            Fernet(value.get_secret_value().encode())
        except (TypeError, ValueError):
            raise ValueError("PILOT_OTP_ENCRYPTION_KEY must be a Fernet key") from None
        return value

    @model_validator(mode="after")
    def require_distinct_admin_keys(self):
        if self.pilot_pickup_only and not (
            self.pilot_service_area and self.route_osrm_base_url
        ):
            raise ValueError(
                "PILOT_PICKUP_ONLY requires a pickup boundary and road routing"
            )
        if self.pilot_return_pickup_area and (
            not self.pilot_pickup_only
            or not isinstance(
                parse_service_area(self.pilot_return_pickup_area), PolygonServiceArea
            )
            or not isinstance(
                parse_service_area(self.pilot_service_area), PolygonServiceArea
            )
        ):
            raise ValueError(
                "Return pickup requires pickup-only mode and two approved polygons"
            )
        if secrets_equal(self.admin_api_key, self.pilot_otp_admin_api_key):
            raise ValueError("Pilot OTP and general administrator keys must differ")
        return self


def secrets_equal(left: SecretStr, right: SecretStr) -> bool:
    return left.get_secret_value() == right.get_secret_value()


@lru_cache
def get_settings() -> Settings:
    return Settings()
