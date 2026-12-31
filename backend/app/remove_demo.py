"""Remove everything simulated cameras recorded, and the simulated cameras themselves.

    python -m app.remove_demo --yes

Real cameras, their records, manual entries, users, offices and bookings are kept.
"""
import argparse
from pathlib import Path

from sqlalchemy.orm import Session

from .config import settings
from .database import SessionLocal
from .models import (Alert, Camera, EntryTransaction, ExitTransaction, ParkingCapacity, ParkingRow, ParkingSession,
                     RowPresence, VehicleDetection)


def remove_simulated(db: Session) -> dict:
    """Delete simulated rows (children first). Returns how many of each were removed."""
    sessions = db.query(ParkingSession.id).filter(ParkingSession.is_simulated.is_(True))
    detections = db.query(VehicleDetection.id).filter(VehicleDetection.is_simulated.is_(True))
    cameras = db.query(Camera.id).filter(Camera.is_simulated.is_(True))
    images = [p for row in db.query(VehicleDetection.vehicle_image_path, VehicleDetection.plate_image_path)
              .filter(VehicleDetection.is_simulated.is_(True)) for p in row if p]
    out = {}

    def drop(name, query):
        out[name] = query.delete(synchronize_session=False)

    drop("alerts", db.query(Alert).filter(Alert.is_simulated.is_(True)))
    drop("row records", db.query(RowPresence).filter(RowPresence.is_simulated.is_(True)))
    drop("exits", db.query(ExitTransaction).filter(
        ExitTransaction.source.in_(["SIMULATED"]) | ExitTransaction.session_id.in_(sessions)))
    drop("entries", db.query(EntryTransaction).filter(
        EntryTransaction.source.in_(["SIMULATED"]) | EntryTransaction.session_id.in_(sessions)))
    drop("parking sessions", db.query(ParkingSession).filter(ParkingSession.is_simulated.is_(True)))
    drop("detections", db.query(VehicleDetection).filter(VehicleDetection.id.in_(detections)))
    drop("cameras", db.query(Camera).filter(Camera.id.in_(cameras)))
    db.query(ParkingCapacity).update({"alert_state": "NORMAL"})
    db.query(ParkingRow).update({"alert_state": "NORMAL"})
    db.commit()
    for p in images:
        (Path(settings.MEDIA_DIR) / p).unlink(missing_ok=True)
    return out


def main():
    ap = argparse.ArgumentParser(description="Remove simulated cameras and everything they recorded")
    ap.add_argument("--yes", action="store_true", help="really delete")
    if not ap.parse_args().yes:
        ap.error("nothing deleted: add --yes to confirm")
    with SessionLocal() as db:
        for name, n in remove_simulated(db).items():
            print(f"  removed {n} {name}")
    print("Done. Restart the app if simulated cameras were running.")


if __name__ == "__main__":
    main()
