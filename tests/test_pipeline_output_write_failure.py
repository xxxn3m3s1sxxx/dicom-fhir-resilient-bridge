import json
import tempfile
from pathlib import Path

import pydicom

from src.pipeline import HealthcareDICOMPipeline


def _make_mock_dicom(path: Path) -> Path:
    ds = pydicom.Dataset()
    ds.PatientID = "OUT-FAIL-001"
    ds.PatientName = "Test Patient"
    ds.PatientBirthDate = "19900101"
    ds.StudyInstanceUID = "1.2.3.4.5.6.7.8"
    ds.SeriesInstanceUID = "1.2.3.4.5.6.7.8.1"
    ds.SOPInstanceUID = "1.2.3.4.5.6.7.8.2"
    ds.Modality = "CT"
    ds.StudyDate = "20260706"
    ds.StudyTime = "120000"
    ds.PixelData = b"\x00\x01"
    ds.BitsAllocated = 8
    ds.BitsStored = 8
    ds.HighBit = 7
    ds.PixelRepresentation = 0
    ds.Rows = 1
    ds.Columns = 1
    ds.SamplesPerPixel = 1
    ds.save_as(path, implicit_vr=True, little_endian=True)
    return path


class RecordingFhirClient:
    def __init__(self):
        self.sent = []

    def send(self, resource):
        self.sent.append(resource)
        return True


def test_pipeline_does_not_dlq_when_output_write_fails_after_successful_transmit():
    with tempfile.TemporaryDirectory() as tmp:
        tmpdir = Path(tmp)
        out = tmpdir / "fhir_out"
        out.mkdir()
        (out / "ok.fhir.json").mkdir()

        client = RecordingFhirClient()
        pipeline = HealthcareDICOMPipeline(
            tmpdir / "dlq",
            fhir_output_dir=out,
            fhir_client=client,
            ai_failure_rate=0.0,
        )
        dicom = _make_mock_dicom(tmpdir / "ok.dcm")

        pipeline.process(dicom)

        dlq_entries = list((tmpdir / "dlq").glob("*.json"))
        assert len(client.sent) == 1
        assert len(dlq_entries) == 0
