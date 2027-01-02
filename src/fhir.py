import uuid
import json
import logging
from datetime import datetime, timezone
from typing import Any, Dict, Optional

import pydicom

try:
    from pydicom.uid import UID
except ImportError:
    UID = str

logger = logging.getLogger("SABES_System_Architect")
if not logger.handlers:
    logger.setLevel(logging.INFO)
    handler = logging.StreamHandler()
    handler.setFormatter(logging.Formatter('%(asctime)s - [%(levelname)s] - %(message)s'))
    logger.addHandler(handler)

IMAGING_STUDY_PROFILE = "http://hl7.org/fhir/StructureDefinition/ImagingStudy"


def _uid_or_fallback(ds: pydicom.FileDataset, tag: str, fallback: str = None) -> str:
    if tag in ds:
        try:
            val = ds.data_element(tag).value
        except Exception:
            val = None
        if val:
            return str(val)
        return fallback or f"urn:uuid:{uuid.uuid4()}"
    return fallback or f"urn:uuid:{uuid.uuid4()}"


def _modality_code(ds: pydicom.FileDataset) -> str:
    if 'Modality' in ds:
        try:
            val = ds.data_element('Modality').value
        except Exception:
            val = None
        s = str(val).strip() if val is not None else ""
        if s:
            return s
        if 'SeriesInstanceUID' in ds:
            return "GEN"
        return "OT"
    if 'SeriesInstanceUID' in ds:
        return "GEN"
    return "OT"


def _iso_timestamp(ds: pydicom.FileDataset) -> str:
    try:
        raw_date = ds.data_element('StudyDate').value if 'StudyDate' in ds else None
        raw_time = ds.data_element('StudyTime').value if 'StudyTime' in ds else None
    except Exception:
        raw_date = raw_time = None

    if raw_date is not None:
        try:
            if isinstance(raw_date, (bytes, bytearray)):
                raw_date = raw_date.decode("ascii", errors="replace")
            if raw_time is None:
                raw_time = "000000"
            if isinstance(raw_time, (bytes, bytearray)):
                raw_time = raw_time.decode("ascii", errors="replace")
            date_str = str(raw_date).strip().replace(" ", "0")
            time_str = str(raw_time).split(".")[0].strip().replace(" ", "0")
            if len(date_str) < 8 or not date_str.isdigit():
                raise ValueError("invalid date")
            if len(time_str) < 6:
                time_str = time_str.ljust(6, "0")
            if len(time_str) < 6 or not time_str[:6].isdigit():
                raise ValueError("invalid time")
            # Validate real calendar/time ranges (rejects e.g. month 99 / hour 99).
            datetime.strptime(f"{date_str[:8]}{time_str[:6]}", "%Y%m%d%H%M%S")
            return f"{date_str[:4]}-{date_str[4:6]}-{date_str[6:8]}T{time_str[:2]}:{time_str[2:4]}:{time_str[4:6]}Z"
        except Exception:
            pass
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def build_imaging_study(ds: pydicom.FileDataset) -> Dict[str, Any]:
    study_uid = _uid_or_fallback(ds, 'StudyInstanceUID')
    series_uid = _uid_or_fallback(ds, 'SeriesInstanceUID')
    instance_uid = _uid_or_fallback(ds, 'SOPInstanceUID')
    patient_id = "UNKNOWN"
    if 'PatientID' in ds:
        try:
            raw = ds.data_element('PatientID').value
        except Exception:
            raw = None
        val = str(raw).strip() if raw is not None else ""
        if val:
            patient_id = val
    modality = _modality_code(ds)
    started = _iso_timestamp(ds)

    resource = {
        "resourceType": "ImagingStudy",
        "id": f"imaging-study-{uuid.uuid4().hex[:12]}",
        "meta": {
            "profile": [IMAGING_STUDY_PROFILE]
        },
        "status": "available",
        "subject": {
            "reference": f"Patient/{patient_id}"
        },
        "started": started,
        "numberOfSeries": 1,
        "numberOfInstances": 1,
        "series": [
            {
                "uid": series_uid,
                "number": 1,
                "modality": {
                    "system": "http://dicom.nema.org/resources/ontology/DCM",
                    "code": modality
                },
                "instance": [
                    {
                        "uid": instance_uid,
                        "number": 1,
                        "sopClass": {
                            "system": "urn:ietf:rfc:3986",
                            "code": f"urn:oid:{_uid_or_fallback(ds, 'SOPClassUID', '1.2.840.10008.5.1.4.1.1.4')}"
                        }
                    }
                ]
            }
        ]
    }
    return resource


def serialize(resource: Dict[str, Any], indent: int = 2) -> str:
    return json.dumps(resource, indent=indent, default=str)

