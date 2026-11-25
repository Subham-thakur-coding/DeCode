"""Verify incident evidence against actual inspected file bytes."""

import hashlib
import io
import json

from django.contrib.auth import get_user_model
from django.test import RequestFactory, TransactionTestCase

from moderation.models import (
    ModerationReport,
    ModerationAuditLog,
    ModerationAction,
    AccountRestriction,
)
from notifications.models import Notification

from security.backends.base import (
    BaseScannerBackend,
    ScannerHealth,
    ScannerVerdict,
)
from security.incident_handlers import handle_upload_rejection
from security.incidents import UploadIncidentSource
from security.results import ScanStatus
from security.services import UploadScanningService


class ControlledEvidenceBackend(BaseScannerBackend):

    def __init__(self, status):
        super().__init__()
        self.status = status
        self.inspected = None

    @property
    def name(self):
        return "controlled-evidence-test"

    def healthcheck(self):
        return ScannerHealth(
            available=True,
            reason_code="SCANNER_READY",
        )

    def scan(self, stream):
        self.inspected = stream.read()

        if self.status is ScanStatus.INFECTED:
            return ScannerVerdict(
                status=self.status,
                reason_code="MALWARE_DETECTED",
                signature="Synthetic.Evidence.Test",
            )

        if self.status is ScanStatus.SUSPICIOUS:
            return ScannerVerdict(
                status=self.status,
                reason_code="SUSPICIOUS_CONTENT",
                signature="Synthetic.Suspicious.Test",
            )

        return ScannerVerdict(
            status=self.status,
            reason_code="SCAN_CLEAN",
        )


class IncidentEvidenceIntegrityTests(TransactionTestCase):

    def setUp(self):
        self.user = get_user_model().objects.create_user(
            email="evidence-integrity@example.com",
            password="Synthetic-Test-Password-123!",
        )

        self.payload = (
            b"DECODE_HARMLESS_EVIDENCE_TEST_V1\n"
            b"\x00\x01\x02\xff"
            b"\nEND_OF_TEST_PAYLOAD"
        )

    def inspect_payload(self, payload, status):
        backend = ControlledEvidenceBackend(status)

        service = UploadScanningService(backend)

        stream = io.BytesIO(payload)
        stream.seek(3)

        result = service.scan(stream)

        self.assertEqual(result.status, status)
        self.assertEqual(backend.inspected, payload)

        self.assertEqual(
            result.sha256,
            hashlib.sha256(payload).hexdigest(),
        )

        self.assertEqual(
            result.size_bytes,
            len(payload),
        )

        self.assertEqual(stream.tell(), 3)
        self.assertFalse(stream.closed)

        return result

    def record(self, result, source):
        request = RequestFactory().post("/")
        request.user = self.user

        return handle_upload_rejection(
            request=request,
            source=source,
            result=result,
        )

    def assert_evidence(self, report, payload, result, source):
        self.assertIsNotNone(report)

        report.refresh_from_db()

        metadata = json.loads(report.evidence_snapshot)

        self.assertEqual(
            metadata["sha256"],
            hashlib.sha256(payload).hexdigest(),
        )

        self.assertEqual(
            metadata["size_bytes"],
            len(payload),
        )

        self.assertEqual(
            metadata["scan_status"],
            result.status.value,
        )

        self.assertEqual(
            metadata["reason_code"],
            result.reason_code,
        )

        self.assertEqual(
            metadata["signature"],
            result.signature,
        )

        self.assertEqual(
            metadata["scanner_backend"],
            result.backend,
        )

        self.assertEqual(
            metadata["upload_source"],
            source.value,
        )

        self.assertEqual(
            metadata["reported_user_id"],
            self.user.pk,
        )

        self.assertEqual(
            metadata["upload_outcome"],
            "BLOCKED",
        )

        self.assertEqual(
            set(metadata),
            {
                "schema_version",
                "target_type",
                "target_id",
                "reported_user_id",
                "upload_source",
                "scan_status",
                "reason_code",
                "scanner_backend",
                "signature",
                "sha256",
                "size_bytes",
                "upload_outcome",
            },
        )

        self.assertNotIn(
            "DECODE_HARMLESS_EVIDENCE_TEST_V1",
            report.evidence_snapshot,
        )

        audit = ModerationAuditLog.objects.get(
            report=report,
            event_type="MALWARE_UPLOAD_BLOCKED",
        )

        self.assertEqual(audit.details, metadata)
        self.assertIsNone(audit.actor_id)

        notification = Notification.objects.get(
            event_key=f"security:upload-incident:{report.pk}",
        )

        self.assertEqual(
            notification.recipient_id,
            self.user.pk,
        )

        self.assertFalse(
            ModerationAction.objects.filter(
                report=report,
            ).exists()
        )

        self.assertFalse(
            AccountRestriction.objects.exists()
        )

    def verify_source(self, source, status):
        result = self.inspect_payload(
            self.payload,
            status,
        )

        report = self.record(result, source)

        self.assert_evidence(
            report,
            self.payload,
            result,
            source,
        )

    def test_profile_infected_evidence(self):
        self.verify_source(
            UploadIncidentSource.PROFILE_AVATAR,
            ScanStatus.INFECTED,
        )

    def test_admin_infected_evidence(self):
        self.verify_source(
            UploadIncidentSource.ADMIN_AVATAR,
            ScanStatus.INFECTED,
        )

    def test_workspace_infected_evidence(self):
        self.verify_source(
            UploadIncidentSource.WORKSPACE_RESOURCE,
            ScanStatus.INFECTED,
        )

    def test_support_infected_evidence(self):
        self.verify_source(
            UploadIncidentSource.SUPPORT_SCREENSHOT,
            ScanStatus.INFECTED,
        )

    def test_suspicious_evidence(self):
        self.verify_source(
            UploadIncidentSource.WORKSPACE_RESOURCE,
            ScanStatus.SUSPICIOUS,
        )

    def test_different_payloads_have_different_fingerprints(self):
        first = self.inspect_payload(
            self.payload,
            ScanStatus.INFECTED,
        )

        second = self.inspect_payload(
            self.payload + b"X",
            ScanStatus.INFECTED,
        )

        self.assertNotEqual(
            first.sha256,
            second.sha256,
        )

        self.assertNotEqual(
            first.size_bytes,
            second.size_bytes,
        )

        first_report = self.record(
            first,
            UploadIncidentSource.PROFILE_AVATAR,
        )

        second_report = self.record(
            second,
            UploadIncidentSource.PROFILE_AVATAR,
        )

        self.assertNotEqual(
            first_report.pk,
            second_report.pk,
        )

        self.assert_evidence(
            first_report,
            self.payload,
            first,
            UploadIncidentSource.PROFILE_AVATAR,
        )

        self.assert_evidence(
            second_report,
            self.payload + b"X",
            second,
            UploadIncidentSource.PROFILE_AVATAR,
        )

    def test_clean_file_creates_no_incident(self):
        result = self.inspect_payload(
            self.payload,
            ScanStatus.CLEAN,
        )

        self.assertIsNone(
            self.record(
                result,
                UploadIncidentSource.PROFILE_AVATAR,
            )
        )

        self.assertFalse(
            ModerationReport.objects.filter(
                origin=ModerationReport.Origin.SYSTEM,
            ).exists()
        )

        self.assertFalse(
            ModerationAuditLog.objects.filter(
                event_type="MALWARE_UPLOAD_BLOCKED",
            ).exists()
        )

        self.assertFalse(
            Notification.objects.filter(
                event_key__startswith="security:upload-incident:",
            ).exists()
        )
