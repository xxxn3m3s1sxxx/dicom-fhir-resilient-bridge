import json
from pathlib import Path

import pydicom
from pydicom.dataset import Dataset, FileDataset
from pydicom.uid import ExplicitVRLittleEndian, generate_uid

from src.pipeline import HealthcareDICOMPipeline


def _write_valid_dicom(path: Path) -> Path:
    file_meta = Dataset()
    file_meta.MediaStorageSOPClassUID = '1.2.840.10008.5.1.4.1.1.4'
    file_meta.MediaStorageSOPInstanceUID = generate_uid()
    file_meta.TransferSyntaxUID = ExplicitVRLittleEndian
    ds = FileDataset(str(path), {}, file_meta=file_meta, preamble=b"\0" * 128)
    ds.PatientName = 'TEST^FAKE'
    ds.PatientID = 'TEST000001'
    ds.PatientBirthDate = '19800101'
    ds.StudyInstanceUID = generate_uid()
    ds.SeriesInstanceUID = generate_uid()
    ds.SOPInstanceUID = file_meta.MediaStorageSOPInstanceUID
    ds.SOPClassUID = file_meta.MediaStorageSOPClassUID
    ds.Modality = 'MR'
    ds.StudyDate = '20260101'
    ds.StudyTime = '120000'
    ds.PixelData = b'\x00' * 128
    ds.save_as(str(path), enforce_file_format=True)
    return path


def test_oversized_dicom_is_rejected_before_parse(tmp_path):
    f = _write_valid_dicom(tmp_path / "big.dcm")
    # Make file appear over configured limit without creating huge fixture.
    p = HealthcareDICOMPipeline(tmp_path / "dlq", fhir_output_dir=tmp_path / "fhir",
                                ai_failure_rate=0.0, fhir_failure_rate=0.0,
                                max_file_size_bytes=10)
    p.process(f, max_retries=1)
    dlq_files = list((tmp_path / "dlq").glob("*.json"))
    assert len(dlq_files) == 1
    data = json.loads(dlq_files[0].read_text(encoding="utf-8"))
    assert "too large" in data["reason"].lower()
    # No FHIR output should be produced for rejected input.
    assert list((tmp_path / "fhir").glob("*.json")) == []


def test_fhir_output_path_stays_inside_output_dir(tmp_path):
    # Filename crafted to collapse to empty safe stem should not escape output dir.
    f = _write_valid_dicom(tmp_path / "....dcm")
    p = HealthcareDICOMPipeline(tmp_path / "dlq", fhir_output_dir=tmp_path / "fhir",
                                ai_failure_rate=0.0, fhir_failure_rate=0.0)
    p.process(f, max_retries=1)
    out = list((tmp_path / "fhir").glob("*.json"))
    assert len(out) == 1
    out_root = (tmp_path / "fhir").resolve()
    assert out[0].resolve().is_relative_to(out_root)
