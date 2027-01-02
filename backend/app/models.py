"""Database models (PostgreSQL schema).

Tables: users, cameras, vehicles, vehicle_detections, parking_sessions,
entry_transactions, exit_transactions, parking_capacity, parking_rows,
row_presence, alerts, audit_logs, system_settings.
"""
from datetime import datetime, timezone

from sqlalchemy import (
    JSON,
    Boolean,
    DateTime,
    Float,
    ForeignKey,
    Index,
    Integer,
    String,
    Text,
    text,
    UniqueConstraint,
)
from sqlalchemy.types import TypeDecorator
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column, relationship

from .database import Base

JSONType = JSON().with_variant(JSONB(), "postgresql")


def utcnow() -> datetime:
    return datetime.now(timezone.utc)


class UTCDateTime(TypeDecorator):
    """Timestamp stored in UTC and always returned timezone-aware.
    PostgreSQL does this natively; SQLite returns naive values, which would be
    misread as server-local time when converted to the facility time zone."""

    impl = DateTime(timezone=True)
    cache_ok = True

    def process_bind_param(self, value, dialect):
        if value is not None and value.tzinfo is not None:
            value = value.astimezone(timezone.utc)
        return value

    def process_result_value(self, value, dialect):
        if value is not None and value.tzinfo is None:
            value = value.replace(tzinfo=timezone.utc)
        return value


# ---- Enumerations (stored as strings for portable, migration-friendly schema) ----
class Role:
    SUPER_ADMIN = "SUPER_ADMIN"
    PARKING_MANAGER = "PARKING_MANAGER"
    SECURITY_OPERATOR = "SECURITY_OPERATOR"
    REPORT_VIEWER = "REPORT_VIEWER"
    EMPLOYEE = "EMPLOYEE"  # books office parking for themselves / visitors; no console access
    STAFF = [SUPER_ADMIN, PARKING_MANAGER, SECURITY_OPERATOR, REPORT_VIEWER]
    ALL = [*STAFF, EMPLOYEE]


class Direction:
    ENTRY = "ENTRY"
    EXIT = "EXIT"


class CameraStatus:
    ONLINE = "ONLINE"
    OFFLINE = "OFFLINE"
    CONNECTING = "CONNECTING"
    DISABLED = "DISABLED"


class VehicleType:
    CAR = "CAR"
    TWO_WHEELER = "TWO_WHEELER"
    COMMERCIAL = "COMMERCIAL"  # bus / truck / heavy
    ALL = [CAR, TWO_WHEELER, COMMERCIAL]


class ParkingCategory:
    CAR = "CAR"
    TWO_WHEELER = "TWO_WHEELER"
    HEAVY = "HEAVY"
    RESERVED = "RESERVED"
    ALL = [CAR, TWO_WHEELER, HEAVY, RESERVED]
    LABELS = {
        CAR: "Car Parking",
        TWO_WHEELER: "Two-Wheeler Parking",
        HEAVY: "Heavy Vehicle Parking",
        RESERVED: "Reserved Parking",
    }


VEHICLE_TYPE_TO_CATEGORY = {
    VehicleType.CAR: ParkingCategory.CAR,
    VehicleType.TWO_WHEELER: ParkingCategory.TWO_WHEELER,
    VehicleType.COMMERCIAL: ParkingCategory.HEAVY,
}


class SessionStatus:
    ACTIVE = "ACTIVE"
    CLOSED = "CLOSED"
    CANCELLED = "CANCELLED"


class DetectionStatus:
    ENTRY_CREATED = "ENTRY_CREATED"
    EXIT_RECORDED = "EXIT_RECORDED"
    DUPLICATE = "DUPLICATE"
    COOLDOWN = "COOLDOWN"
    FAILED_OCR = "FAILED_OCR"
    REJECTED = "REJECTED"
    # row cameras (vehicle entering / leaving one parking row)
    ROW_ENTRY = "ROW_ENTRY"
    ROW_EXIT = "ROW_EXIT"
    WRONG_WAY = "WRONG_WAY"      # moved against a one-way gate camera: not counted
    ROW_IGNORED = "ROW_IGNORED"  # duplicate / cooldown / exit with nothing to close


class PresenceStatus:
    ACTIVE = "ACTIVE"
    CLOSED = "CLOSED"


class PresenceClose:
    ROW_EXIT = "ROW_EXIT"          # seen by the row's exit camera
    FUZZY = "FUZZY"                # row exit matched allowing an OCR error
    UNREAD = "UNREAD"              # row exit matched to an unread / oldest vehicle
    MOVED = "MOVED"                # seen entering another row
    GATE_EXIT = "GATE_EXIT"        # left the car park through a gate
    RESET = "RESET"                # row cleared by an operator


class TxSource:
    ANPR = "ANPR"
    RFID = "RFID"
    SIMULATED = "SIMULATED"
    MANUAL = "MANUAL"
    SYSTEM = "SYSTEM"


class EntryStatus:
    VALID = "VALID"
    CANCELLED = "CANCELLED"


class ExitStatus:
    MATCHED = "MATCHED"            # exact plate match to an active session
    FUZZY_MATCHED = "FUZZY_MATCHED"  # matched allowing OCR confusion / 1 char edit
    UNREAD_MATCHED = "UNREAD_MATCHED"  # unreadable plate matched to oldest unread session
    MANUAL_MATCHED = "MANUAL_MATCHED"  # operator linked it to a session
    AUTO_CLOSED = "AUTO_CLOSED"    # missed exit closed by the system on re-entry
    UNMATCHED = "UNMATCHED"        # no session found: does NOT decrement occupancy
    CANCELLED = "CANCELLED"
    COUNTED = (MATCHED, FUZZY_MATCHED, UNREAD_MATCHED, MANUAL_MATCHED, AUTO_CLOSED)


class AlertType:
    CAMERA_OFFLINE = "CAMERA_OFFLINE"
    CAMERA_ONLINE = "CAMERA_ONLINE"
    CAPACITY_WARNING = "CAPACITY_WARNING"
    CAPACITY_FULL = "CAPACITY_FULL"
    OCR_FAILED = "OCR_FAILED"
    DUPLICATE_DETECTION = "DUPLICATE_DETECTION"
    UNMATCHED_EXIT = "UNMATCHED_EXIT"
    SUSPICIOUS_VEHICLE = "SUSPICIOUS_VEHICLE"
    COUNT_MISMATCH = "COUNT_MISMATCH"
    LONG_STAY = "LONG_STAY"  # vehicle parked longer than a reminder limit (24 h, 48 h)


class SlotStatus:
    ACTIVE = "ACTIVE"
    OUT_OF_SERVICE = "OUT_OF_SERVICE"


class CheckMethod:
    SECURITY = "SECURITY"
    ANPR = "ANPR"
    ANPR_SIM = "ANPR_SIM"


class BookingStatus:
    CONFIRMED = "CONFIRMED"      # reserved, not arrived yet
    CHECKED_IN = "CHECKED_IN"    # vehicle is in the slot
    COMPLETED = "COMPLETED"      # checked out
    CANCELLED = "CANCELLED"
    NO_SHOW = "NO_SHOW"          # not checked in in time: slot released
    HOLDING = (CONFIRMED, CHECKED_IN)  # statuses that occupy the slot


class WaitStatus:
    WAITING = "WAITING"
    BOOKED = "BOOKED"        # got a slot (booking_id)
    CANCELLED = "CANCELLED"
    EXPIRED = "EXPIRED"      # no slot became free in time


class Severity:
    INFO = "INFO"
    WARNING = "WARNING"
    CRITICAL = "CRITICAL"


class TimestampMixin:
    created_at: Mapped[datetime] = mapped_column(UTCDateTime(), default=utcnow, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(
        UTCDateTime(), default=utcnow, onupdate=utcnow, nullable=False
    )


# ------------------------------------------------------------------ users
class User(TimestampMixin, Base):
    __tablename__ = "users"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    username: Mapped[str] = mapped_column(String(64), unique=True, nullable=False, index=True)
    email: Mapped[str] = mapped_column(String(255), unique=True, nullable=False)
    full_name: Mapped[str] = mapped_column(String(128), default="", nullable=False)
    hashed_password: Mapped[str] = mapped_column(String(255), nullable=False)
    role: Mapped[str] = mapped_column(String(32), nullable=False, default=Role.REPORT_VIEWER)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    failed_login_attempts: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    locked_until: Mapped[datetime | None] = mapped_column(UTCDateTime())
    last_login_at: Mapped[datetime | None] = mapped_column(UTCDateTime())
    phone: Mapped[str] = mapped_column(String(32), default="", server_default="", nullable=False)
    department: Mapped[str] = mapped_column(String(64), default="", server_default="", nullable=False)
    # True for the initial admin with the default password, until it is changed
    must_change_password: Mapped[bool] = mapped_column(Boolean, default=False, server_default=text("false"), nullable=False)
    # tokens issued before this moment are rejected (set on password change / reset)
    tokens_valid_after: Mapped[datetime | None] = mapped_column(UTCDateTime())


# ---------------------------------------------------------------- cameras
class Camera(TimestampMixin, Base):
    __tablename__ = "cameras"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    camera_code: Mapped[str] = mapped_column(String(32), unique=True, nullable=False)
    name: Mapped[str] = mapped_column(String(128), nullable=False)
    ip_address: Mapped[str] = mapped_column(String(64), default="", nullable=False)
    port: Mapped[int] = mapped_column(Integer, default=554, nullable=False)
    onvif_port: Mapped[int] = mapped_column(Integer, default=80, nullable=False)
    rtsp_url: Mapped[str] = mapped_column(String(512), default="", nullable=False)
    username: Mapped[str] = mapped_column(String(128), default="", nullable=False)
    password: Mapped[str] = mapped_column(String(256), default="", nullable=False)
    location: Mapped[str] = mapped_column(String(255), default="", nullable=False)
    direction: Mapped[str] = mapped_column(String(8), nullable=False)
    is_simulated: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    is_enabled: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    # Detection zone: {"polygon": [[x,y],...normalised 0-1], "trigger_line": 0.6}
    detection_zone: Mapped[dict | None] = mapped_column(JSONType)
    cooldown_seconds: Mapped[int] = mapped_column(Integer, default=60, nullable=False)
    min_plate_confidence: Mapped[float] = mapped_column(Float, default=0.6, nullable=False)
    sim_vehicles_per_minute: Mapped[float] = mapped_column(Float, default=4.0, nullable=False)
    # None: main gate camera (counts the whole car park). Set: camera at the entrance of one row.
    row_id: Mapped[int | None] = mapped_column(ForeignKey("parking_rows.id", ondelete="SET NULL"), index=True)
    # Gate camera of an office: plates it reads check that office's bookings in (ENTRY) or out (EXIT)
    office_id: Mapped[int | None] = mapped_column(ForeignKey("offices.id", ondelete="SET NULL"), index=True)

    status: Mapped[str] = mapped_column(String(16), default=CameraStatus.OFFLINE, nullable=False)
    last_seen_at: Mapped[datetime | None] = mapped_column(UTCDateTime())
    last_detection_at: Mapped[datetime | None] = mapped_column(UTCDateTime())
    last_error: Mapped[str | None] = mapped_column(Text)


# --------------------------------------------------------------- vehicles
class Vehicle(TimestampMixin, Base):
    __tablename__ = "vehicles"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    plate_number: Mapped[str] = mapped_column(String(20), unique=True, nullable=False, index=True)
    vehicle_type: Mapped[str] = mapped_column(String(16), default=VehicleType.CAR, nullable=False)
    is_reserved: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    is_blacklisted: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    owner_name: Mapped[str] = mapped_column(String(128), default="", nullable=False)
    notes: Mapped[str] = mapped_column(Text, default="", nullable=False)
    first_seen_at: Mapped[datetime | None] = mapped_column(UTCDateTime())
    last_seen_at: Mapped[datetime | None] = mapped_column(UTCDateTime())
    total_visits: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    # employee who registered this vehicle (office parking); ANPR-only vehicles have none
    owner_user_id: Mapped[int | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"), index=True)
    rfid_tag: Mapped[str | None] = mapped_column(String(32), unique=True)  # RFID card / windscreen tag (upper-case hex)


# ----------------------------------------------------- vehicle_detections
class VehicleDetection(Base):
    __tablename__ = "vehicle_detections"
    __table_args__ = (
        Index("ix_detections_camera_time", "camera_id", "detected_at"),
        Index("ix_detections_plate_time", "plate_number", "detected_at"),
        Index("ix_detections_review", "needs_review"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    camera_id: Mapped[int | None] = mapped_column(ForeignKey("cameras.id", ondelete="SET NULL"))
    vehicle_id: Mapped[int | None] = mapped_column(ForeignKey("vehicles.id", ondelete="SET NULL"))
    direction: Mapped[str] = mapped_column(String(8), nullable=False)
    plate_number: Mapped[str | None] = mapped_column(String(20))
    raw_plate_text: Mapped[str | None] = mapped_column(String(64))
    plate_confidence: Mapped[float] = mapped_column(Float, default=0.0, nullable=False)
    vehicle_type: Mapped[str] = mapped_column(String(16), default=VehicleType.CAR, nullable=False)
    vehicle_confidence: Mapped[float] = mapped_column(Float, default=0.0, nullable=False)
    track_id: Mapped[str | None] = mapped_column(String(64))
    ocr_reads: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    vehicle_image_path: Mapped[str | None] = mapped_column(String(255))
    plate_image_path: Mapped[str | None] = mapped_column(String(255))
    bbox: Mapped[list | None] = mapped_column(JSONType)
    is_simulated: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    status: Mapped[str] = mapped_column(String(20), nullable=False)
    status_reason: Mapped[str | None] = mapped_column(String(255))
    needs_review: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    corrected_plate: Mapped[str | None] = mapped_column(String(20))
    reviewed_by_id: Mapped[int | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))
    reviewed_at: Mapped[datetime | None] = mapped_column(UTCDateTime())
    detected_at: Mapped[datetime] = mapped_column(UTCDateTime(), default=utcnow, nullable=False, index=True)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime(), default=utcnow, nullable=False)

    camera = relationship("Camera", lazy="selectin")


# ------------------------------------------------------- parking_sessions
class ParkingSession(TimestampMixin, Base):
    __tablename__ = "parking_sessions"
    __table_args__ = (
        # Hard guarantee: one ACTIVE session per plate (prevents duplicate entries
        # even if two entry cameras fire simultaneously).
        Index(
            "uq_active_session_per_plate",
            "plate_number",
            unique=True,
            postgresql_where=text("status = 'ACTIVE' AND plate_number IS NOT NULL"),
            sqlite_where=text("status = 'ACTIVE' AND plate_number IS NOT NULL"),
        ),
        Index("ix_sessions_status_category", "status", "category"),
        Index("ix_sessions_entry_time", "entry_time"),
        Index("ix_sessions_exit_time", "exit_time"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    vehicle_id: Mapped[int | None] = mapped_column(ForeignKey("vehicles.id", ondelete="SET NULL"), index=True)
    plate_number: Mapped[str | None] = mapped_column(String(20))
    vehicle_type: Mapped[str] = mapped_column(String(16), nullable=False)
    category: Mapped[str] = mapped_column(String(16), nullable=False)
    status: Mapped[str] = mapped_column(String(12), default=SessionStatus.ACTIVE, nullable=False)
    entry_time: Mapped[datetime] = mapped_column(UTCDateTime(), nullable=False)
    exit_time: Mapped[datetime | None] = mapped_column(UTCDateTime())
    duration_seconds: Mapped[int | None] = mapped_column(Integer)
    entry_camera_id: Mapped[int | None] = mapped_column(ForeignKey("cameras.id", ondelete="SET NULL"))
    exit_camera_id: Mapped[int | None] = mapped_column(ForeignKey("cameras.id", ondelete="SET NULL"))
    entry_confidence: Mapped[float] = mapped_column(Float, default=0.0, nullable=False)
    exit_confidence: Mapped[float | None] = mapped_column(Float)
    entry_vehicle_image: Mapped[str | None] = mapped_column(String(255))
    ticket_token: Mapped[str | None] = mapped_column(String(32), unique=True)  # digital parking ticket link /ticket/<token>
    entry_plate_image: Mapped[str | None] = mapped_column(String(255))
    exit_vehicle_image: Mapped[str | None] = mapped_column(String(255))
    exit_plate_image: Mapped[str | None] = mapped_column(String(255))
    needs_review: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    is_simulated: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    notes: Mapped[str] = mapped_column(Text, default="", nullable=False)

    entry_camera = relationship("Camera", foreign_keys=[entry_camera_id], lazy="selectin")
    exit_camera = relationship("Camera", foreign_keys=[exit_camera_id], lazy="selectin")


# ----------------------------------------------------- entry_transactions
class EntryTransaction(Base):
    __tablename__ = "entry_transactions"
    __table_args__ = (Index("ix_entry_tx_time_status", "timestamp", "status"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    session_id: Mapped[int] = mapped_column(ForeignKey("parking_sessions.id", ondelete="CASCADE"), nullable=False, index=True)
    camera_id: Mapped[int | None] = mapped_column(ForeignKey("cameras.id", ondelete="SET NULL"), index=True)
    detection_id: Mapped[int | None] = mapped_column(ForeignKey("vehicle_detections.id", ondelete="SET NULL"))
    plate_number: Mapped[str | None] = mapped_column(String(20), index=True)
    vehicle_type: Mapped[str] = mapped_column(String(16), nullable=False)
    category: Mapped[str] = mapped_column(String(16), nullable=False)
    confidence: Mapped[float] = mapped_column(Float, default=0.0, nullable=False)
    timestamp: Mapped[datetime] = mapped_column(UTCDateTime(), nullable=False)
    source: Mapped[str] = mapped_column(String(12), nullable=False)
    status: Mapped[str] = mapped_column(String(12), default=EntryStatus.VALID, nullable=False)
    created_by_id: Mapped[int | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))
    notes: Mapped[str] = mapped_column(Text, default="", nullable=False)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime(), default=utcnow, nullable=False)

    camera = relationship("Camera", lazy="selectin")


# ------------------------------------------------------ exit_transactions
class ExitTransaction(Base):
    __tablename__ = "exit_transactions"
    __table_args__ = (Index("ix_exit_tx_time_status", "timestamp", "status"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    session_id: Mapped[int | None] = mapped_column(ForeignKey("parking_sessions.id", ondelete="SET NULL"), index=True)
    camera_id: Mapped[int | None] = mapped_column(ForeignKey("cameras.id", ondelete="SET NULL"), index=True)
    detection_id: Mapped[int | None] = mapped_column(ForeignKey("vehicle_detections.id", ondelete="SET NULL"))
    plate_number: Mapped[str | None] = mapped_column(String(20), index=True)
    vehicle_type: Mapped[str] = mapped_column(String(16), nullable=False)
    confidence: Mapped[float] = mapped_column(Float, default=0.0, nullable=False)
    timestamp: Mapped[datetime] = mapped_column(UTCDateTime(), nullable=False)
    source: Mapped[str] = mapped_column(String(12), nullable=False)
    status: Mapped[str] = mapped_column(String(16), nullable=False)
    created_by_id: Mapped[int | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))
    notes: Mapped[str] = mapped_column(Text, default="", nullable=False)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime(), default=utcnow, nullable=False)

    camera = relationship("Camera", lazy="selectin")


# ------------------------------------------------------- parking_capacity
class ParkingCapacity(TimestampMixin, Base):
    __tablename__ = "parking_capacity"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    category: Mapped[str] = mapped_column(String(16), unique=True, nullable=False)
    label: Mapped[str] = mapped_column(String(64), nullable=False)
    total_capacity: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    alert_threshold_pct: Mapped[int] = mapped_column(Integer, default=90, nullable=False)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    # NORMAL / WARNING / FULL: last alert level raised, prevents alert spam
    alert_state: Mapped[str] = mapped_column(String(10), default="NORMAL", nullable=False)


# ----------------------------------------------------------- parking_rows
class ParkingRow(TimestampMixin, Base):
    __tablename__ = "parking_rows"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    name: Mapped[str] = mapped_column(String(64), unique=True, nullable=False)
    capacity: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    sort_order: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    alert_state: Mapped[str] = mapped_column(String(10), default="NORMAL", nullable=False)


# ----------------------------------------------------------- row_presence
class RowPresence(Base):
    """One vehicle parked in one row. Row occupancy == ACTIVE presences."""
    __tablename__ = "row_presence"
    __table_args__ = (
        # a plate can be in at most one row at a time
        Index(
            "uq_active_presence_per_plate",
            "plate_number",
            unique=True,
            postgresql_where=text("status = 'ACTIVE' AND plate_number IS NOT NULL"),
            sqlite_where=text("status = 'ACTIVE' AND plate_number IS NOT NULL"),
        ),
        Index("ix_presence_row_status", "row_id", "status"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    row_id: Mapped[int] = mapped_column(ForeignKey("parking_rows.id", ondelete="CASCADE"), nullable=False)
    plate_number: Mapped[str | None] = mapped_column(String(20))
    vehicle_type: Mapped[str] = mapped_column(String(16), default=VehicleType.CAR, nullable=False)
    session_id: Mapped[int | None] = mapped_column(ForeignKey("parking_sessions.id", ondelete="SET NULL"), index=True)
    status: Mapped[str] = mapped_column(String(8), default=PresenceStatus.ACTIVE, nullable=False)
    entered_at: Mapped[datetime] = mapped_column(UTCDateTime(), nullable=False)
    exited_at: Mapped[datetime | None] = mapped_column(UTCDateTime())
    close_reason: Mapped[str | None] = mapped_column(String(12))
    entry_camera_id: Mapped[int | None] = mapped_column(ForeignKey("cameras.id", ondelete="SET NULL"))
    exit_camera_id: Mapped[int | None] = mapped_column(ForeignKey("cameras.id", ondelete="SET NULL"))
    entry_detection_id: Mapped[int | None] = mapped_column(ForeignKey("vehicle_detections.id", ondelete="SET NULL"))
    is_simulated: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)


# ------------------------------------------------- office parking: places
class Office(TimestampMixin, Base):
    """An office building / campus with its own parking."""
    __tablename__ = "offices"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    name: Mapped[str] = mapped_column(String(128), unique=True, nullable=False)
    city: Mapped[str] = mapped_column(String(64), default="", nullable=False)
    address: Mapped[str] = mapped_column(String(255), default="", nullable=False)
    latitude: Mapped[float | None] = mapped_column(Float)
    longitude: Mapped[float | None] = mapped_column(Float)
    is_24h: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    is_covered: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)  # covered / basement vs open air
    facilities: Mapped[list | None] = mapped_column(JSONType)  # e.g. ["CCTV", "Security guard", "Lift"]
    open_time: Mapped[str] = mapped_column(String(5), default="07:00", nullable=False)   # HH:MM, office time zone
    close_time: Mapped[str] = mapped_column(String(5), default="22:00", nullable=False)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    notes: Mapped[str] = mapped_column(Text, default="", nullable=False)

    floors = relationship("OfficeFloor", back_populates="office", cascade="all, delete-orphan", lazy="selectin",
                          order_by="OfficeFloor.level")


class OfficeFloor(Base):
    __tablename__ = "office_floors"
    __table_args__ = (UniqueConstraint("office_id", "name", name="uq_floor_name"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    office_id: Mapped[int] = mapped_column(ForeignKey("offices.id", ondelete="CASCADE"), nullable=False, index=True)
    name: Mapped[str] = mapped_column(String(64), nullable=False)
    level: Mapped[int] = mapped_column(Integer, default=0, nullable=False)

    office = relationship("Office", back_populates="floors")
    zones = relationship("OfficeZone", back_populates="floor", cascade="all, delete-orphan", lazy="selectin",
                         order_by="OfficeZone.name")


class OfficeZone(Base):
    __tablename__ = "office_zones"
    __table_args__ = (UniqueConstraint("floor_id", "name", name="uq_zone_name"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    floor_id: Mapped[int] = mapped_column(ForeignKey("office_floors.id", ondelete="CASCADE"), nullable=False, index=True)
    name: Mapped[str] = mapped_column(String(64), nullable=False)

    floor = relationship("OfficeFloor", back_populates="zones")


class ParkingSlot(TimestampMixin, Base):
    __tablename__ = "parking_slots"
    __table_args__ = (UniqueConstraint("office_id", "code", name="uq_slot_code"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    office_id: Mapped[int] = mapped_column(ForeignKey("offices.id", ondelete="CASCADE"), nullable=False, index=True)
    zone_id: Mapped[int] = mapped_column(ForeignKey("office_zones.id", ondelete="CASCADE"), nullable=False, index=True)
    code: Mapped[str] = mapped_column(String(32), nullable=False)
    vehicle_type: Mapped[str] = mapped_column(String(16), default=VehicleType.CAR, nullable=False)
    is_ev: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)           # EV charger at the slot
    is_accessible: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)   # wheelchair-accessible
    is_visitor: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)      # only for visitor bookings
    # permanently assigned to one employee: nobody else can book it
    assigned_user_id: Mapped[int | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"), index=True)
    status: Mapped[str] = mapped_column(String(16), default=SlotStatus.ACTIVE, nullable=False)

    zone = relationship("OfficeZone", lazy="selectin")
    assigned_user = relationship("User", lazy="selectin")


# --------------------------------------------- office parking: reservations
class SlotBooking(TimestampMixin, Base):
    """A reservation of one slot for a time window (an employee, or a visitor booked by an employee).
    PostgreSQL additionally enforces "no two holding bookings overlap on a slot" with an
    exclusion constraint (migration 0004)."""
    __tablename__ = "slot_bookings"
    __table_args__ = (
        Index("ix_booking_slot_time", "slot_id", "start_at", "end_at"),
        Index("ix_booking_user_time", "user_id", "start_at"),
        Index("ix_booking_office_time", "office_id", "start_at"),
        Index("ix_booking_status", "status"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    code: Mapped[str] = mapped_column(String(12), unique=True, nullable=False)
    qr_token: Mapped[str] = mapped_column(String(64), nullable=False)  # secret part of the QR code
    user_id: Mapped[int | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))
    office_id: Mapped[int] = mapped_column(ForeignKey("offices.id", ondelete="CASCADE"), nullable=False)
    slot_id: Mapped[int | None] = mapped_column(ForeignKey("parking_slots.id", ondelete="SET NULL"))
    slot_code: Mapped[str] = mapped_column(String(32), nullable=False)  # kept if the slot is deleted later
    vehicle_id: Mapped[int | None] = mapped_column(ForeignKey("vehicles.id", ondelete="SET NULL"))
    plate_number: Mapped[str | None] = mapped_column(String(20), index=True)
    vehicle_type: Mapped[str] = mapped_column(String(16), default=VehicleType.CAR, nullable=False)
    visitor_name: Mapped[str | None] = mapped_column(String(128))
    visitor_phone: Mapped[str | None] = mapped_column(String(32))
    start_at: Mapped[datetime] = mapped_column(UTCDateTime(), nullable=False)
    end_at: Mapped[datetime] = mapped_column(UTCDateTime(), nullable=False)
    status: Mapped[str] = mapped_column(String(12), default=BookingStatus.CONFIRMED, nullable=False)
    checked_in_at: Mapped[datetime | None] = mapped_column(UTCDateTime())
    checked_out_at: Mapped[datetime | None] = mapped_column(UTCDateTime())
    handled_by_id: Mapped[int | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))  # guard at check-in/out
    # how the check-in / check-out happened: SECURITY (desk), ANPR (plate camera), ANPR_SIM (simulated camera)
    checkin_method: Mapped[str | None] = mapped_column(String(12))
    checkout_method: Mapped[str | None] = mapped_column(String(12))
    checkin_camera_id: Mapped[int | None] = mapped_column(ForeignKey("cameras.id", ondelete="SET NULL"))
    checkout_camera_id: Mapped[int | None] = mapped_column(ForeignKey("cameras.id", ondelete="SET NULL"))
    cancelled_at: Mapped[datetime | None] = mapped_column(UTCDateTime())
    cancel_reason: Mapped[str] = mapped_column(String(255), default="", nullable=False)
    notes: Mapped[str] = mapped_column(String(500), default="", nullable=False)

    user = relationship("User", foreign_keys=[user_id], lazy="selectin")
    office = relationship("Office", lazy="selectin")
    slot = relationship("ParkingSlot", lazy="selectin")


class WaitlistEntry(TimestampMixin, Base):
    """Someone waiting for a slot of a full office. First come, first served (id order)."""
    __tablename__ = "booking_waitlist"
    __table_args__ = (Index("ix_waitlist_status_office", "status", "office_id"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True)
    office_id: Mapped[int] = mapped_column(ForeignKey("offices.id", ondelete="CASCADE"), nullable=False)
    vehicle_id: Mapped[int | None] = mapped_column(ForeignKey("vehicles.id", ondelete="SET NULL"))
    plate_number: Mapped[str] = mapped_column(String(20), nullable=False)
    vehicle_type: Mapped[str] = mapped_column(String(16), default=VehicleType.CAR, nullable=False)
    visitor_name: Mapped[str | None] = mapped_column(String(128))
    visitor_phone: Mapped[str | None] = mapped_column(String(32))
    start_at: Mapped[datetime] = mapped_column(UTCDateTime(), nullable=False)
    end_at: Mapped[datetime] = mapped_column(UTCDateTime(), nullable=False)
    prefer_ev: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    prefer_accessible: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    notes: Mapped[str] = mapped_column(String(500), default="", nullable=False)
    status: Mapped[str] = mapped_column(String(12), default=WaitStatus.WAITING, nullable=False)
    booking_id: Mapped[int | None] = mapped_column(ForeignKey("slot_bookings.id", ondelete="SET NULL"))

    user = relationship("User", lazy="selectin")
    office = relationship("Office", lazy="selectin")


# ------------------------------------------------------------ gate_devices
class GateOpenPolicy:
    REGISTERED = "REGISTERED"  # employee / reserved vehicles (and RFID cards) only
    ANY = "ANY"                # every vehicle the camera counts (not blacklisted): typical for exits
    MANUAL = "MANUAL"          # only the Open button


class GateDevice(TimestampMixin, Base):
    """A barrier (boom gate) driven by a small controller (ESP32 with a relay / servo, optional RFID reader).
    The controller polls /api/gate/<token>/poll about every second and opens when told to; it posts card
    reads to /api/gate/<token>/rfid. The token is the controller's only secret."""
    __tablename__ = "gate_devices"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    name: Mapped[str] = mapped_column(String(64), unique=True, nullable=False)
    token: Mapped[str] = mapped_column(String(64), unique=True, nullable=False)
    direction: Mapped[str] = mapped_column(String(8), default="ENTRY", nullable=False)
    camera_id: Mapped[int | None] = mapped_column(ForeignKey("cameras.id", ondelete="SET NULL"), index=True)
    open_policy: Mapped[str] = mapped_column(String(12), default=GateOpenPolicy.REGISTERED, nullable=False)
    rfid_enabled: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    pulse_ms: Mapped[int] = mapped_column(Integer, default=5000, nullable=False)  # how long the barrier stays up
    is_active: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    pending_open_at: Mapped[datetime | None] = mapped_column(UTCDateTime())  # an open command waiting for the poll
    pending_reason: Mapped[str] = mapped_column(String(160), default="", nullable=False)
    last_open_at: Mapped[datetime | None] = mapped_column(UTCDateTime())
    last_open_reason: Mapped[str] = mapped_column(String(160), default="", nullable=False)
    last_seen_at: Mapped[datetime | None] = mapped_column(UTCDateTime())
    last_seen_ip: Mapped[str | None] = mapped_column(String(64))

    camera = relationship("Camera", lazy="selectin")


# ---------------------------------------------------------- display_signs
class DisplaySign(TimestampMixin, Base):
    """An LED board (or TV) outside the car park showing free spaces. Its controller reads a
    public feed at /api/display/<token>.txt | .json or the page /display/<token>; the token
    is the only secret, and the feed shows only counts."""
    __tablename__ = "display_signs"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    name: Mapped[str] = mapped_column(String(64), unique=True, nullable=False)
    token: Mapped[str] = mapped_column(String(64), unique=True, nullable=False)
    title: Mapped[str] = mapped_column(String(32), default="PARKING", nullable=False)  # first line on the board
    show_total: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    show_rows: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    show_offices: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    row_ids: Mapped[list | None] = mapped_column(JSONType)      # empty / null = all rows
    office_ids: Mapped[list | None] = mapped_column(JSONType)   # empty / null = all offices
    full_text: Mapped[str] = mapped_column(String(16), default="FULL", nullable=False)
    line_width: Mapped[int] = mapped_column(Integer, default=16, nullable=False)  # characters per line on the board
    is_active: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    last_seen_at: Mapped[datetime | None] = mapped_column(UTCDateTime())
    last_seen_ip: Mapped[str | None] = mapped_column(String(64))


# ----------------------------------------------------------------- alerts
class Alert(Base):
    __tablename__ = "alerts"
    __table_args__ = (
        Index("ix_alerts_created", "created_at"),
        Index("ix_alerts_type_resolved", "alert_type", "is_resolved"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    alert_type: Mapped[str] = mapped_column(String(32), nullable=False)
    severity: Mapped[str] = mapped_column(String(10), default=Severity.INFO, nullable=False)
    title: Mapped[str] = mapped_column(String(255), nullable=False)
    message: Mapped[str] = mapped_column(Text, default="", nullable=False)
    camera_id: Mapped[int | None] = mapped_column(ForeignKey("cameras.id", ondelete="SET NULL"))
    session_id: Mapped[int | None] = mapped_column(ForeignKey("parking_sessions.id", ondelete="SET NULL"))
    detection_id: Mapped[int | None] = mapped_column(ForeignKey("vehicle_detections.id", ondelete="SET NULL"))
    plate_number: Mapped[str | None] = mapped_column(String(20))
    data: Mapped[dict | None] = mapped_column(JSONType)
    is_simulated: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    is_read: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    is_resolved: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    resolved_by_id: Mapped[int | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))
    resolved_at: Mapped[datetime | None] = mapped_column(UTCDateTime())
    created_at: Mapped[datetime] = mapped_column(UTCDateTime(), default=utcnow, nullable=False)


# ------------------------------------------------------------- audit_logs
class AuditLog(Base):
    __tablename__ = "audit_logs"
    __table_args__ = (
        Index("ix_audit_created", "created_at"),
        Index("ix_audit_entity", "entity_type", "entity_id"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    user_id: Mapped[int | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"), index=True)
    username: Mapped[str] = mapped_column(String(64), default="system", nullable=False)
    action: Mapped[str] = mapped_column(String(64), nullable=False)
    entity_type: Mapped[str] = mapped_column(String(32), default="", nullable=False)
    entity_id: Mapped[str | None] = mapped_column(String(64))
    details: Mapped[dict | None] = mapped_column(JSONType)
    ip_address: Mapped[str | None] = mapped_column(String(64))
    created_at: Mapped[datetime] = mapped_column(UTCDateTime(), default=utcnow, nullable=False)


# -------------------------------------------------------- system_settings
class SystemSetting(Base):
    __tablename__ = "system_settings"

    key: Mapped[str] = mapped_column(String(64), primary_key=True)
    value: Mapped[dict | list | str | int | float | bool | None] = mapped_column(JSONType)
    updated_at: Mapped[datetime] = mapped_column(UTCDateTime(), default=utcnow, onupdate=utcnow, nullable=False)


# PostgreSQL: databases created from the models (tests, AUTO_MIGRATE on an empty SQLite is separate)
# get the same "no overlapping bookings per slot" rule as migration 0004.
from sqlalchemy import DDL, event  # noqa: E402

event.listen(
    SlotBooking.__table__, "after_create",
    DDL("CREATE EXTENSION IF NOT EXISTS btree_gist; "
        "ALTER TABLE slot_bookings ADD CONSTRAINT ex_booking_no_overlap EXCLUDE USING gist "
        "(slot_id WITH =, tstzrange(start_at, end_at, '[)') WITH &&) "
        "WHERE (status IN ('CONFIRMED', 'CHECKED_IN') AND slot_id IS NOT NULL)").execute_if(dialect="postgresql"),
)
