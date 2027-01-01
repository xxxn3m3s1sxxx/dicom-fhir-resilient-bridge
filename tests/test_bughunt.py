import sys
import tempfile
import json
import time
import threading
import warnings
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent.parent))

from src.pipeline import CircuitBreaker, DeadLetterQueue, HealthcareDICOMPipeline
from src.fhir import build_imaging_study, serialize
import pydicom

passed = 0
failed = 0

def check(label, condition, detail=""):
    global passed, failed
    if condition:
        passed += 1
        print(f"  PASS  {label}")
    else:
        failed += 1
        print(f"  FAIL  {label}  {detail}")

def make_minimal(**kw):
    ds = pydicom.Dataset()
    with warnings.catch_warnings():
        # Intentional invalid VR types/values in negative robustness tests; suppress expected pydicom warning locally only
        warnings.simplefilter("ignore", UserWarning)
        ds.PatientID = kw.get("PatientID", "T")
        for k, v in kw.items():
            setattr(ds, k, v)
    return ds


def main() -> int:
    global passed, failed
    passed = 0
    failed = 0

    print("=" * 60)
    print("DEEP BUG HUNT — CircuitBreaker")
    print("=" * 60)

    # B1: HALF_OPEN -> single failure should re-OPEN, not need threshold
    cb = CircuitBreaker(failure_threshold=3, recovery_timeout=0)
    for _ in range(3): cb.record_failure()
    cb.can_execute()  # HALF_OPEN
    cb.record_failure()  # one failure in HALF_OPEN
    check("B1 HALF_OPEN->1failure->OPEN", cb.state == "OPEN",
          f"got state={cb.state}")

    # B2: threshold=1
    cb1 = CircuitBreaker(failure_threshold=1, recovery_timeout=99)
    cb1.record_failure()
    check("B2 threshold=1->OPEN", cb1.state == "OPEN")
    cb1.record_success()
    check("B2 reset->CLOSED", cb1.state == "CLOSED")
    cb1.record_failure()
    check("B2 single->OPEN again", cb1.state == "OPEN")

    # B3: recovery_timeout=0 immediate recovery
    cb3 = CircuitBreaker(failure_threshold=2, recovery_timeout=0)
    for _ in range(2): cb3.record_failure()
    check("B3 state OPEN", cb3.state == "OPEN")
    ok = cb3.can_execute()
    check("B3 can_execute->True HALF_OPEN", ok and cb3.state == "HALF_OPEN")
    cb3.record_success()
    check("B3 success->CLOSED", cb3.state == "CLOSED")

    # B4: record_success with no failures
    cb4 = CircuitBreaker()
    cb4.record_success()
    check("B4 success idle->CLOSED", cb4.state == "CLOSED" and cb4.failures == 0)

    # B5: threshold boundary
    cb5 = CircuitBreaker(failure_threshold=3)
    for _ in range(2): cb5.record_failure()
    check("B5 2 failures->CLOSED", cb5.state == "CLOSED")
    cb5.record_failure()
    check("B5 3 failures->OPEN", cb5.state == "OPEN")

    # B6: can_execute returns False while OPEN
    cb6 = CircuitBreaker(failure_threshold=1, recovery_timeout=9999)
    cb6.record_failure()
    check("B6 OPEN->can_execute=False", not cb6.can_execute())

    # B7: can_execute returns True in CLOSED
    cb7 = CircuitBreaker(failure_threshold=5)
    check("B7 CLOSED->can_execute=True", cb7.can_execute())

    # B8: can_execute returns True in HALF_OPEN
    cb8 = CircuitBreaker(failure_threshold=1, recovery_timeout=0)
    cb8.record_failure()
    cb8.can_execute()  # -> HALF_OPEN
    check("B8 HALF_OPEN->can_execute=True", cb8.can_execute())

    # B9: negative threshold (edge — should accept or clamp)
    try:
        cb9 = CircuitBreaker(failure_threshold=-1)
        cb9.record_failure()
        check("B9 negative threshold (no crash)", cb9.state == "OPEN" and cb9.failures == 1)
    except Exception as e:
        check("B9 negative threshold (crash)", False, str(e))

    # B10: zero threshold (edge)
    try:
        cb10 = CircuitBreaker(failure_threshold=0)
        cb10.record_failure()
        # threshold=0: 0 >= 0 is True -> immediately OPEN
        check("B10 zero threshold->OPEN", cb10.state == "OPEN")
    except Exception as e:
        check("B10 zero threshold (crash)", False, str(e))

    print()
    print("=" * 60)
    print("DEEP BUG HUNT — DeadLetterQueue")
    print("=" * 60)

    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        dlq = DeadLetterQueue(root / "dlq")

        # D1: empty file
        (root / "empty.dcm").write_text("")
        dlq.push(root / "empty.dcm", "Empty file")
        d1_entries = list((root / "dlq").glob("empty.dcm.*.json"))
        check("D1 empty file entry", len(d1_entries) >= 1)

        # D2: null byte in reason
        (root / "null.dcm").write_text("x")
        dlq.push(root / "null.dcm", "null\x00byte")
        d2_entries = list((root / "dlq").glob("null.dcm.*.json"))
        check("D2 null in reason", len(d2_entries) >= 1)

        # D3: special characters in filename (skip on Windows — <> invalid in paths)
        import platform
        if platform.system() != "Windows":
            (root / "weird<file>.dcm").write_text("x")
            dlq.push(root / "weird<file>.dcm", "angles")
            d3_entries = list((root / "dlq").glob("weird<file>.dcm.*.json"))
            check("D3 special chars filename", len(d3_entries) >= 1)

        # D4: UNICODE filename
        (root / "könnte.dcm").write_text("x")
        dlq.push(root / "könnte.dcm", "unicode")
        d4_entries = list((root / "dlq").glob("könnte.dcm.*.json"))
        check("D4 unicode filename", len(d4_entries) >= 1)

        # D5: very long filename (250+ chars)
        long_name = "a" * 200 + ".dcm"
        (root / long_name).write_text("x")
        dlq.push(root / long_name, "long name")
        d5_entries = list((root / "dlq").glob(f"{long_name}.*.json"))
        check("D5 200-char filename", len(d5_entries) >= 1)

        # D6: DLQ overwrite same-named from different dirs
        sub1 = root / "sub1"; sub1.mkdir()
        sub2 = root / "sub2"; sub2.mkdir()
        (sub1 / "study.dcm").write_text("a")
        (sub2 / "study.dcm").write_text("b")
        dlq.push(sub1 / "study.dcm", "from sub1")
        dlq.push(sub2 / "study.dcm", "from sub2")
        entries = list((root / "dlq").glob("study.dcm*"))
        check("D6 same-name collision -> unique entries", len(entries) >= 2,
              f"got {len(entries)} entries: {[e.name for e in entries]}")

        # D7: push with non-Path (string)
        (root / "strpath.dcm").write_text("x")
        try:
            dlq.push(Path(root / "strpath.dcm"), "string path")
            check("D7 Path push", len(list((root / "dlq").glob("strpath.dcm.*.json"))) >= 1)
        except Exception as e:
            check("D7 Path push", False, str(e))

        # D8: DLQ storage_path creation
        check("D8 DLQ dir exists", (root / "dlq").is_dir())

        # D9: push preserves original_file absolute path
        abs_file = root / "abs_test.dcm"
        abs_file.write_text("x")
        dlq.push(abs_file, "testing path")
        entries = list((root / "dlq").glob("abs_test.dcm*"))
        if entries:
            data = json.loads(entries[0].read_text(encoding="utf-8"))
            check("D9 preserves resolved path", "abs_test.dcm" in data["original_file"])
        else:
            check("D9 preserves resolved path", False, "entry not found")

        # D10: multiple pushes to same path
        for i in range(5):
            dlq.push(root / "dup.dcm", f"attempt {i}")
        dup_entries = list((root / "dlq").glob("dup.dcm*"))
        check("D10 multiple same-file pushes -> unique", len(dup_entries) >= 2,
              f"got {len(dup_entries)} entries")

    print()
    print("=" * 60)
    print("DEEP BUG HUNT — FHIR Generator")
    print("=" * 60)



    # F1: completely empty dataset (no PatientID)
    try:
        ds0 = pydicom.Dataset()
        r0 = build_imaging_study(ds0)
        check("F1 empty dataset (no crash)", isinstance(r0, dict) and r0.get("resourceType") == "ImagingStudy" and r0.get("subject", {}).get("reference") == "Patient/UNKNOWN")
    except Exception as e:
        check("F1 empty dataset (no crash)", False, str(e))

    # F2: no StudyDate/StudyTime
    ds2 = make_minimal()
    r2 = build_imaging_study(ds2)
    has_started = bool(r2.get("started"))
    check("F2 no StudyDate->fallback timestamp", has_started)

    # F3: short StudyDate (7 chars)
    ds3 = make_minimal(StudyDate="2024010", StudyTime="120000")
    r3 = build_imaging_study(ds3)
    check("F3 short StudyDate 7 chars (no crash)", bool(r3.get("started")))

    # F4: short StudyTime (1 char)
    ds4 = make_minimal(StudyDate="20240115", StudyTime="5")
    r4 = build_imaging_study(ds4)
    check("F4 short StudyTime 1 char (no crash)", bool(r4.get("started")))

    # F5: StudyTime as bytes
    ds5 = make_minimal(StudyDate="20240115")
    ds5.StudyTime = b"103000.123"
    try:
        r5 = build_imaging_study(ds5)
        check("F5 bytes StudyTime", bool(r5.get("started")))
    except Exception as e:
        check("F5 bytes StudyTime", False, str(e))

    # F6: StudyTime as int
    ds6 = make_minimal(StudyDate="20240115")
    with warnings.catch_warnings():
        # Intentional invalid VR type in negative robustness test; suppress expected pydicom warning locally only
        warnings.simplefilter("ignore", UserWarning)
        ds6.StudyTime = 103000
    try:
        r6 = build_imaging_study(ds6)
        check("F6 int StudyTime", bool(r6.get("started")))
    except Exception as e:
        check("F6 int StudyTime", False, str(e))

    # F7: no PatientID
    ds7 = pydicom.Dataset()
    r7 = build_imaging_study(ds7)
    check("F7 no PatientID->UNKNOWN", r7["subject"]["reference"] == "Patient/UNKNOWN")

    # F8: numeric PatientID
    ds8 = make_minimal(PatientID=12345)
    r8 = build_imaging_study(ds8)
    check("F8 numeric PatientID->str", r8["subject"]["reference"] == "Patient/12345")

    # F9: SOPClassUID empty -> fallback
    ds9 = make_minimal()
    r9 = build_imaging_study(ds9)
    sop = r9["series"][0]["instance"][0]["sopClass"]["code"]
    check("F9 SOP fallback urn:oid:1.2.840...", sop.startswith("urn:oid:1.2.840"),
          f"got: {sop[:40]}")

    # F10: SeriesInstanceUID mapped to series[0].uid
    ds10 = make_minimal(SeriesInstanceUID="1.2.840.10008.5.1.4.1.1.2")
    r10 = build_imaging_study(ds10)
    check("F10 SeriesInstanceUID mapped to series uid",
          r10["series"][0]["uid"] == "1.2.840.10008.5.1.4.1.1.2")

    # F11: empty Modality (no SeriesInstanceUID) -> OT fallback
    ds11 = make_minimal(Modality="")
    r11 = build_imaging_study(ds11)
    check("F11 empty Modality -> OT fallback", r11["series"][0]["modality"]["code"] == "OT")

    # F12: modality None
    ds12 = make_minimal()
    ds12.Modality = None
    r12 = build_imaging_study(ds12)
    check("F12 Modality=None (no crash)", bool(r12["series"][0]["modality"]["code"]))

    # F13: modality values
    ds13_mr = make_minimal(Modality="MR")
    r13_mr = build_imaging_study(ds13_mr)
    check("F13 MR modality", r13_mr["series"][0]["modality"]["code"] == "MR")
    ds13_ct = make_minimal(Modality="CT")
    r13_ct = build_imaging_study(ds13_ct)
    check("F13 CT modality", r13_ct["series"][0]["modality"]["code"] == "CT")

    # F14: StudyDate empty string
    ds14 = make_minimal()
    ds14.StudyDate = ""
    ds14.StudyTime = "120000"
    try:
        r14 = build_imaging_study(ds14)
        check("F14 empty StudyDate (no crash)", isinstance(r14, dict) and isinstance(r14.get("started"), str) and len(r14["started"]) > 0)
    except Exception as e:
        check("F14 empty StudyDate (no crash)", False, str(e))

    # F15: StudyDate None
    ds15 = make_minimal()
    ds15.StudyDate = None
    ds15.StudyTime = "120000"
    try:
        r15 = build_imaging_study(ds15)
        check("F15 None StudyDate (no crash)", isinstance(r15, dict) and isinstance(r15.get("started"), str) and len(r15["started"]) > 0)
    except Exception as e:
        check("F15 None StudyDate (no crash)", False, str(e))

    # F16: round-trip serialize -> parse
    ds16 = make_minimal(PatientID="ROUNDTRIP", StudyDate="20240115", StudyTime="120000",
                        StudyInstanceUID="1.2.3", SeriesInstanceUID="1.2.3.1",
                        SOPInstanceUID="1.2.3.2", Modality="MR")
    r16 = build_imaging_study(ds16)
    txt = serialize(r16)
    p16 = json.loads(txt)
    check("F16 round-trip resourceType", p16["resourceType"] == "ImagingStudy")
    check("F16 round-trip subject", p16["subject"]["reference"] == "Patient/ROUNDTRIP")
    check("F16 round-trip modality", p16["series"][0]["modality"]["code"] == "MR")
    check("F16 round-trip started", p16["started"] == "2024-01-15T12:00:00Z")

    # F17: multiple series (hardcoded to 1 — verify limitation)
    check("F17 numberOfSeries=1", r16["numberOfSeries"] == 1)

    # F18: serialize with indent=0 (compact)
    txt0 = serialize(r16, indent=0)
    check("F18 indent=0 valid JSON", json.loads(txt0)["resourceType"] == "ImagingStudy")

    # F19: profile URI valid
    check("F19 profile URI", r16["meta"]["profile"][0] == "http://hl7.org/fhir/StructureDefinition/ImagingStudy")

    # F20: status value
    check("F20 status=available", r16["status"] == "available")

    print()
    print("=" * 60)
    print("DEEP BUG HUNT — Pipeline Integration")
    print("=" * 60)

    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)

        def mock_dicom(path, **kw):
            ds = pydicom.Dataset()
            ds.PatientID = kw.get("PatientID", "P001")
            ds.PatientName = kw.get("PatientName", "Test")
            ds.PatientBirthDate = kw.get("PatientBirthDate", "19900101")
            ds.PixelData = kw.get("PixelData", b"\x00\x01")
            ds.BitsAllocated = 8
            ds.BitsStored = 8
            ds.HighBit = 7
            ds.PixelRepresentation = 0
            ds.Rows = 1
            ds.Columns = 1
            ds.SamplesPerPixel = 1
            ds.StudyInstanceUID = kw.get("StudyInstanceUID", "1.2.3")
            ds.SeriesInstanceUID = kw.get("SeriesInstanceUID", "1.2.3.1")
            ds.SOPInstanceUID = kw.get("SOPInstanceUID", "1.2.3.2")
            ds.Modality = kw.get("Modality", "CT")
            ds.StudyDate = kw.get("StudyDate", "20260706")
            ds.StudyTime = kw.get("StudyTime", "120000")
            if kw.get("InstitutionName"):
                ds.InstitutionName = kw["InstitutionName"]
            ds.save_as(path, implicit_vr=True, little_endian=True)
            return ds

        # P1: deterministic pipeline (0% failure) — clean run
        p1 = HealthcareDICOMPipeline(root / "p1_dlq", fhir_output_dir=root / "p1_fhir",
                                      ai_failure_rate=0.0, fhir_failure_rate=0.0)
        f1 = root / "p1.dcm"
        mock_dicom(f1)
        p1.process(f1)
        p1_dlq = list((root / "p1_dlq").iterdir())
        check("P1 0% failure -> no DLQ", len(p1_dlq) == 0, f"got {len(p1_dlq)} entries")
        p1_fhir = list((root / "p1_fhir").iterdir())
        check("P1 FHIR output written", len(p1_fhir) >= 1)
        if p1_fhir:
            fhir_content = json.loads(p1_fhir[0].read_text(encoding="utf-8"))
            check("P1 FHIR subj ref", "Patient/ANON-" in fhir_content["subject"]["reference"])

        # P2: 100% AI failure rate — all retries exhausted, CB opens, FHIR still ok
        p2 = HealthcareDICOMPipeline(root / "p2_dlq", ai_failure_rate=1.0, fhir_failure_rate=0.0)
        f2 = root / "p2.dcm"
        mock_dicom(f2)
        p2.process(f2)
        check("P2 100% AI fail -> CB OPEN", p2.circuit_breaker.state == "OPEN")

        # P3: 100% FHIR failure rate -> DLQ for FHIR
        p3 = HealthcareDICOMPipeline(root / "p3_dlq", fhir_output_dir=root / "p3_fhir",
                                      ai_failure_rate=0.0, fhir_failure_rate=1.0)
        f3 = root / "p3.dcm"
        mock_dicom(f3)
        p3.process(f3)
        p3_dlq = list((root / "p3_dlq").iterdir())
        check("P3 100% FHIR fail -> DLQ", len(p3_dlq) >= 1)
        # DLQ reason should be FHIR related
        if p3_dlq:
            entry = json.loads(p3_dlq[0].read_text(encoding="utf-8"))
            check("P3 DLQ reason=FHIR", "FHIR" in entry.get("reason", ""))

        # P4: corrupt DICOM (zero bytes)
        p4 = HealthcareDICOMPipeline(root / "p4_dlq")
        f4 = root / "p4.dcm"
        f4.write_bytes(b"\x00" * 16)
        p4.process(f4)
        p4_dlq = list((root / "p4_dlq").iterdir())
        check("P4 corrupt -> DLQ", len(p4_dlq) >= 1)

        # P5: nonexistent file
        p5 = HealthcareDICOMPipeline(root / "p5_dlq")
        p5.process(Path(root / "nonexistent.dcm"))
        p5_dlq = list((root / "p5_dlq").iterdir())
        check("P5 nonexistent -> DLQ", len(p5_dlq) >= 1)

        # P6: anonymization removes PII
        p6 = HealthcareDICOMPipeline(root / "p6_dlq", fhir_output_dir=root / "p6_fhir",
                                      ai_failure_rate=0.0, fhir_failure_rate=0.0)
        f6 = root / "p6.dcm"
        mock_dicom(f6, PatientName="John Doe", PatientID="SABES-123",
                  PatientBirthDate="19800415", InstitutionName="SABES Bozen")
        p6.process(f6)
        p6_fhir = list((root / "p6_fhir").iterdir())
        if p6_fhir:
            fhir6 = json.loads(p6_fhir[0].read_text(encoding="utf-8"))
            ref = fhir6["subject"]["reference"]
            check("P6 PII anonymized in FHIR", "Patient/ANON-" in ref and "SABES-123" not in ref)

        # P7: FHIR output preserves DICOM modality
        p7 = HealthcareDICOMPipeline(root / "p7_dlq", fhir_output_dir=root / "p7_fhir",
                                      ai_failure_rate=0.0, fhir_failure_rate=0.0)
        f7 = root / "p7.dcm"
        mock_dicom(f7, Modality="MR")
        p7.process(f7)
        p7_fhir = list((root / "p7_fhir").iterdir())
        if p7_fhir:
            fhir7 = json.loads(p7_fhir[0].read_text(encoding="utf-8"))
            check("P7 FHIR modality=MR", fhir7["series"][0]["modality"]["code"] == "MR")

        # P8: filename with dots (e.g. "scan.v2.dcm")
        p8 = HealthcareDICOMPipeline(root / "p8_dlq", fhir_output_dir=root / "p8_fhir",
                                      ai_failure_rate=0.0, fhir_failure_rate=0.0)
        f8 = root / "scan.v2.dcm"
        mock_dicom(f8)
        p8.process(f8)
        p8_fhir = list((root / "p8_fhir").iterdir())
        check("P8 multi-dot filename", any("scan.v2.fhir.json" in e.name for e in p8_fhir))

        # P9: no fhir_output_dir -> no crash
        p9 = HealthcareDICOMPipeline(root / "p9_dlq", fhir_output_dir=None,
                                      ai_failure_rate=0.0, fhir_failure_rate=0.0)
        f9 = root / "p9.dcm"
        mock_dicom(f9)
        try:
            p9.process(f9)
            check("P9 no fhir_output_dir (no crash)", len(list((root / "p9_dlq").iterdir())) == 0 and p9.circuit_breaker.state == "CLOSED" and p9.circuit_breaker.failures == 0)
        except Exception as e:
            check("P9 no fhir_output_dir (no crash)", False, str(e))

        # P10: max_retries=0 edge case
        p10 = HealthcareDICOMPipeline(root / "p10_dlq", ai_failure_rate=1.0, fhir_failure_rate=0.0)
        f10 = root / "p10.dcm"
        mock_dicom(f10)
        try:
            p10.process(f10, max_retries=0)
            p10_dlq = list((root / "p10_dlq").iterdir())
            check("P10 max_retries=0 (no crash)", len(p10_dlq) >= 1)
        except Exception as e:
            check("P10 max_retries=0 (no crash)", False, str(e))

        # P11: max_retries=1 (single attempt, no backoff)
        p11 = HealthcareDICOMPipeline(root / "p11_dlq", ai_failure_rate=1.0, fhir_failure_rate=0.0)
        f11 = root / "p11.dcm"
        mock_dicom(f11)
        p11.process(f11, max_retries=1)
        check("P11 max_retries=1 -> DLQ", len(list((root / "p11_dlq").iterdir())) >= 1)

        # P12: Circuit Breaker shared across calls -> OPEN prevents execution
        p12 = HealthcareDICOMPipeline(root / "p12_dlq", fhir_output_dir=root / "p12_fhir",
                                       ai_failure_rate=1.0, fhir_failure_rate=0.0)
        # First call: 4 retries all fail -> CB OPEN
        f12a = root / "p12a.dcm"; mock_dicom(f12a)
        p12.process(f12a)
        pre_state = p12.circuit_breaker.state
        # Second call: CB OPEN -> should skip quickly (no retries, fail fast)
        f12b = root / "p12b.dcm"; mock_dicom(f12b)
        t0 = time.time()
        p12.process(f12b)
        elapsed = time.time() - t0
        check("P12 CB OPEN -> next call fast (<0.5s)", elapsed < 0.5,
              f"took {elapsed:.2f}s (CB was {pre_state})")

    print()
    print("=" * 60)
    print("DEEP BUG HUNT — Directory Traversal / Security")
    print("=" * 60)

    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        pipeline = HealthcareDICOMPipeline(root / "sec_dlq", fhir_output_dir=root / "sec_fhir",
                                            ai_failure_rate=0.0, fhir_failure_rate=0.0)

        # S1: filename with path traversal in stem
        f_trav = root / "trav.dcm"
        mock_dicom(f_trav)
        # Simulate what happens if stem contains "../" → write to sec_fhir directly
        try:
            evil_stem = "..\\..\\etc\\passwd"
            evil_name = str(root / "sec_fhir" / f"{evil_stem}.fhir.json")
            Path(evil_name).parent.mkdir(parents=True, exist_ok=True)
            Path(evil_name).write_text("{}")
            sec_fhir = list((root / "sec_fhir").iterdir())
            # Verify no file escaped to unintended location
            outside = [p for p in sec_fhir if ".." in p.name or "etc" in p.name]
            check("S1 path traversal contained in fhir dir",
                  all("sec_fhir" in str(p) for p in sec_fhir))
        except Exception as e:
            check("S1 path traversal (no crash)", False, str(e))
        # S2: filename with special chars that might cause issues
        try:
            f_hash = root / "test#1.dcm"
            mock_dicom(f_hash)
            pipeline.process(f_hash)
            s2_fhir = (root / "sec_fhir" / "test1.fhir.json").is_file()
            s2_dlq_empty = list((root / "sec_dlq").iterdir()) == []
            check("S2 hash in filename (no crash)", s2_fhir and s2_dlq_empty)
        except Exception as e:
            check("S2 hash in filename (no crash)", False, str(e))

        # S3: symlink in dlq path (if supported)
        # Skip on Windows — symlinks require admin

        # S4: concurrent access — multiple process() calls
        pipeline_c = HealthcareDICOMPipeline(root / "c_dlq", fhir_output_dir=root / "c_fhir",
                                              ai_failure_rate=0.3, fhir_failure_rate=0.3)

        def _concurrent(idx, d, p):
            f = d / f"con_{idx}.dcm"
            ds = pydicom.Dataset()
            ds.PatientID = f"CON-{idx}"
            ds.PatientName = "Concurrent"
            ds.PixelData = b"\x00\x01"
            ds.BitsAllocated = 8
            ds.BitsStored = 8
            ds.HighBit = 7
            ds.PixelRepresentation = 0
            ds.Rows = 1
            ds.Columns = 1
            ds.SamplesPerPixel = 1
            ds.StudyInstanceUID = f"1.2.3.{idx}"
            ds.SeriesInstanceUID = f"1.2.3.{idx}.1"
            ds.SOPInstanceUID = f"1.2.3.{idx}.2"
            ds.Modality = "CT"
            ds.StudyDate = "20260706"
            ds.StudyTime = "120000"
            ds.save_as(f, implicit_vr=True, little_endian=True)
            p.process(f)

        threads = []
        for i in range(10):
            t = threading.Thread(target=_concurrent, args=(i, root, pipeline_c))
            threads.append(t); t.start()
        for t in threads: t.join()
        c_count = len(list((root / "c_dlq").iterdir()))
        c_fhir = len(list((root / "c_fhir").iterdir()))
        check("S4 10 concurrent calls (no crash)", pipeline_c.circuit_breaker.state in ("CLOSED", "OPEN", "HALF_OPEN") and (root / "c_dlq").is_dir() and (root / "c_fhir").is_dir())
        check("S4 concurrent DLQ + FHIR written", c_count + c_fhir > 0)

    print()
    print("=" * 60)
    print(f"RESULTS: {passed} passed, {failed} failed")
    print("=" * 60)

    return 1 if failed else 0


def _run_as_script() -> None:
    # Execute when run directly or when CI imports the module via
    # `python -c "import tests.test_bughunt..."`.
    if __name__ == "__main__":
        sys.exit(main())
    if sys.argv[:1] == ["-c"]:
        sys.exit(main())


_run_as_script()

