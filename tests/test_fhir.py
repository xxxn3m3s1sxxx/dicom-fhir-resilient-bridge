import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).parent.parent))

import json
from src.fhir import build_imaging_study, serialize


def _make_dataset(**overrides) -> "pydicom.Dataset":
    import pydicom
    ds = pydicom.Dataset()
    ds.PatientID = overrides.get("PatientID", "TEST-001")
    ds.PatientName = overrides.get("PatientName", "Test")
    ds.StudyInstanceUID = overrides.get("StudyInstanceUID", "1.2.3.4.5")
    ds.SeriesInstanceUID = overrides.get("SeriesInstanceUID", "1.2.3.4.5.1")
    ds.SOPInstanceUID = overrides.get("SOPInstanceUID", "1.2.3.4.5.2")
    ds.Modality = overrides.get("Modality", "MR")
    ds.StudyDate = overrides.get("StudyDate", "20260706")
    ds.StudyTime = overrides.get("StudyTime", "123000")
    return ds


def test_resource_type_is_imaging_study():
    ds = _make_dataset()
    resource = build_imaging_study(ds)
    assert resource["resourceType"] == "ImagingStudy"


def test_has_fhir_profile_meta():
    ds = _make_dataset()
    resource = build_imaging_study(ds)
    assert "http://hl7.org/fhir/StructureDefinition/ImagingStudy" in resource["meta"]["profile"]


def test_subject_reference_uses_patient_id():
    ds = _make_dataset(PatientID="SABES-001")
    resource = build_imaging_study(ds)
    assert resource["subject"]["reference"] == "Patient/SABES-001"


def test_modality_code_from_dicom():
    ds = _make_dataset(Modality="CT")
    resource = build_imaging_study(ds)
    assert resource["series"][0]["modality"]["code"] == "CT"


def test_modality_fallback_without_series_uid():
    ds = _make_dataset()
    del ds.Modality
    del ds.SeriesInstanceUID
    resource = build_imaging_study(ds)
    assert resource["series"][0]["modality"]["code"] == "OT"


def test_series_instance_uid_mapped():
    ds = _make_dataset(SeriesInstanceUID="1.2.3.4.99")
    resource = build_imaging_study(ds)
    assert resource["series"][0]["uid"] == "1.2.3.4.99"


def test_iso_timestamp_from_study_date_time():
    ds = _make_dataset(StudyDate="20240115", StudyTime="103000")
    resource = build_imaging_study(ds)
    assert resource["started"] == "2024-01-15T10:30:00Z"


def test_serialize_returns_valid_json():
    ds = _make_dataset()
    resource = build_imaging_study(ds)
    text = serialize(resource)
    parsed = json.loads(text)
    assert parsed["resourceType"] == "ImagingStudy"


def test_number_of_series_and_instances():
    ds = _make_dataset()
    resource = build_imaging_study(ds)
    assert resource["numberOfSeries"] == 1
    assert resource["numberOfInstances"] == 1
    assert len(resource["series"]) == 1
    assert len(resource["series"][0]["instance"]) == 1


def test_status_is_available():
    ds = _make_dataset()
    resource = build_imaging_study(ds)
    assert resource["status"] == "available"

def test_invalid_study_datetime_falls_back():
    from datetime import datetime
    import warnings

    with warnings.catch_warnings():
        warnings.simplefilter("ignore", UserWarning)
        ds = _make_dataset(StudyDate="20249999", StudyTime="990000")
    resource = build_imaging_study(ds)
    assert resource["started"] != "2024-99-99T99:00:00Z"
    datetime.strptime(resource["started"], "%Y-%m-%dT%H:%M:%SZ")

def test_empty_patient_id_falls_back_to_unknown():
    ds = _make_dataset(PatientID="")
    resource = build_imaging_study(ds)
    assert resource["subject"]["reference"] == "Patient/UNKNOWN"

def test_modality_whitespace_and_missing_fallbacks():
    import warnings

    # empty / whitespace-only / invalid whitespace -> fallback hierarchy (GEN when SeriesInstanceUID present)
    assert build_imaging_study(_make_dataset(Modality=""))["series"][0]["modality"]["code"] == "GEN"
    with warnings.catch_warnings():
        warnings.simplefilter("ignore", UserWarning)
        ds_space = _make_dataset(Modality="   ")
        ds_tabnl = _make_dataset(Modality="\t\n")
    assert build_imaging_study(ds_space)["series"][0]["modality"]["code"] == "GEN"
    assert build_imaging_study(ds_tabnl)["series"][0]["modality"]["code"] == "GEN"
    assert build_imaging_study(_make_dataset(Modality=None))["series"][0]["modality"]["code"] == "GEN"

    # missing tag -> fallback hierarchy
    ds_missing = _make_dataset()
    delattr(ds_missing, "Modality")
    assert build_imaging_study(ds_missing)["series"][0]["modality"]["code"] == "GEN"

    # padded value is normalized
    assert build_imaging_study(_make_dataset(Modality=" CT "))["series"][0]["modality"]["code"] == "CT"

def test_missing_study_time_uses_known_study_date():
    ds = _make_dataset(StudyDate="20240115")
    delattr(ds, "StudyTime")
    resource = build_imaging_study(ds)
    assert resource["started"] == "2024-01-15T00:00:00Z"
