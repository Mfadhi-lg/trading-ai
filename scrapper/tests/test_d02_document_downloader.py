from __future__ import annotations

import hashlib
import io
import json
import tempfile
import unittest
from unittest.mock import patch
import zipfile
from pathlib import Path
from typing import Any

import requests

from scrapper.core.access_policy import BlockedTermsError
from scrapper.db.database import connect, init_db
from scrapper.db.document_artifact_repo import persist_discovery_plan
from scrapper.documents.downloader import (
    PDF,
    PPT,
    PPTX,
    DownloadPolicy,
    cleanup_recording_temporary_files,
    detect_media_type,
    download_recording_to_store,
    download_url,
)
from scrapper.pipeline.fetch_documents import fetch_documents
from scrapper.sources.documents.discovery import build_discovery_plan


ROOT = Path(__file__).resolve().parent
FIXTURES = ROOT / "fixtures" / "documents"
DISCOVERY_MANIFEST = FIXTURES / "d01_discovery_manifest.json"
GOLDEN = ROOT / "golden" / "d02_download_expected.json"
PDF_BYTES = (FIXTURES / "d02_sample.pdf").read_bytes()
HTML_BYTES = (FIXTURES / "d02_html_error.pdf").read_bytes()
MP3_BYTES = (FIXTURES / "d02_sample.mp3").read_bytes()
OBSERVED = "2026-08-05T10:00:00+00:00"


class FakeResponse:
    def __init__(
        self,
        body: bytes,
        *,
        url: str,
        status_code: int = 200,
        content_type: str = "application/pdf",
        content_length: int | None = None,
        location: str | None = None,
        chunks: tuple[bytes, ...] | None = None,
    ) -> None:
        self.body = body
        self.url = url
        self.status_code = status_code
        self.headers = {"Content-Type": content_type}
        if content_length is not None:
            self.headers["Content-Length"] = str(content_length)
        if location is not None:
            self.headers["Location"] = location
        self.history: tuple[Any, ...] = ()
        self.chunks = chunks
        self.iterated = False
        self.closed = False

    def iter_content(self, chunk_size: int) -> Any:
        self.iterated = True
        for chunk in self.chunks if self.chunks is not None else (self.body,):
            yield chunk

    def close(self) -> None:
        self.closed = True


class FakeSession:
    def __init__(self, responses: dict[str, list[FakeResponse] | FakeResponse]) -> None:
        self.responses = {
            key: value if isinstance(value, list) else [value]
            for key, value in responses.items()
        }
        self.calls: list[str] = []
        self.request_kwargs: list[dict[str, Any]] = []
        self.closed = False
        self.max_redirects = 30

    def get(self, url: str, **kwargs: Any) -> FakeResponse:
        self.calls.append(url)
        self.request_kwargs.append(kwargs)
        queue = self.responses[url]
        if not queue:
            raise AssertionError(f"Unexpected repeated request: {url}")
        return queue.pop(0)

    def close(self) -> None:
        self.closed = True


def _pptx_bytes() -> bytes:
    output = io.BytesIO()
    with zipfile.ZipFile(output, "w") as archive:
        archive.writestr("[Content_Types].xml", "<Types/>")
        archive.writestr("ppt/presentation.xml", "<p:presentation/>")
    return output.getvalue()


class DocumentDownloaderD02Tests(unittest.TestCase):
    def setUp(self) -> None:
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)
        self.db_path = self.root / "scraper.db"
        self.snapshots = self.root / "snapshots"
        self.output = self.root / "download-report.json"
        self.conn = connect(self.db_path)
        init_db(self.conn, apply_migrations=True)
        # Exercise explicit restricted-policy behavior, independently of defaults.
        restricted_hosts = frozenset({'crisil.com', 'crisilratings.com', 'icra.in'})
        self.policy_patches = []
        for target in ('scrapper.core.access_policy.BLOCKED_TERMS_HOSTS',
                       'scrapper.db.documents.recovery.targets.BLOCKED_TERMS_HOSTS',
                       'scrapper.db.document_recovery_repo.BLOCKED_TERMS_HOSTS'):
            policy_patch = patch(target, restricted_hosts)
            policy_patch.start()
            self.policy_patches.append(policy_patch)
            self.addCleanup(policy_patch.stop)
        with self.conn:
            self.conn.execute("UPDATE credit_rating_host_policy SET automation_status='BLOCKED_TERMS', max_concurrency=0 WHERE host IN ('crisil.com','www.crisil.com','crisilratings.com','www.crisilratings.com','icra.in','www.icra.in')")
        plan = build_discovery_plan(
            DISCOVERY_MANIFEST, requested_symbol="LAURUSLABS"
        )
        persist_discovery_plan(
            self.conn,
            plan,
            observed_at_utc=OBSERVED,
            snapshot_root=self.root / "discovery",
        )
        self.conn.close()

    def tearDown(self) -> None:
        for policy_patch in getattr(self, "policy_patches", ()):
            policy_patch.stop()
        self.temp.cleanup()

    def test_byte_signatures_cover_each_d02_container_family(self) -> None:
        legacy_ppt = (
            b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1"
            + b"\x00" * 32
            + "PowerPoint Document".encode("utf-16le")
            + b"\x00" * 16
            + "Current User".encode("utf-16le")
        )
        wav = b"RIFF" + (16).to_bytes(4, "little") + b"WAVEfmt " + b"\x00" * 8
        mp4 = b"\x00\x00\x00\x18ftypisom" + b"\x00" * 12
        self.assertEqual(detect_media_type(PDF_BYTES), PDF)
        self.assertEqual(detect_media_type(legacy_ppt), PPT)
        self.assertEqual(detect_media_type(_pptx_bytes()), PPTX)
        self.assertEqual(detect_media_type(MP3_BYTES), "audio/mpeg")
        self.assertEqual(detect_media_type(wav), "audio/wav")
        self.assertEqual(detect_media_type(mp4), "video/mp4")
        self.assertEqual(detect_media_type(b"OggSfixture"), "audio/ogg")
        self.assertEqual(detect_media_type(b"fLaCfixture"), "audio/flac")
        self.assertEqual(detect_media_type(HTML_BYTES), "text/html")
        self.assertIsNone(detect_media_type(b"not a known container"))

    def test_html_error_with_pdf_filename_is_diagnostic_not_content(self) -> None:
        url = "https://www.careratings.com/uploads/newsfiles/202607/laurus-labs-rating-rationale.pdf"
        session = FakeSession(
            {url: FakeResponse(HTML_BYTES, url=url, content_type="text/html")}
        )
        times = iter(
            [
                "2026-08-05T11:00:00+00:00",
                "2026-08-05T11:00:01+00:00",
            ]
        )
        report = fetch_documents(
            symbol="LAURUSLABS",
            artifact_types=("credit_rating",),
            db_path=self.db_path,
            output=self.output,
            snapshot_root=self.snapshots,
            session_factory=lambda: session,
            now_utc=lambda: next(times),
            throttle_seconds=0,
            throttle_jitter=0,
        )
        self.assertEqual(report["summary"]["status_counts"], {"rejected_unexpected_html": 1})
        conn = connect(self.db_path)
        try:
            attempt = conn.execute(
                "SELECT * FROM artifact_download_attempts"
            ).fetchone()
            self.assertEqual(attempt["result_status"], "rejected_unexpected_html")
            self.assertEqual(attempt["detected_media_type"], "text/html")
            self.assertIsNotNone(attempt["blob_id"])
            self.assertIsNone(attempt["content_id"])
            self.assertEqual(
                conn.execute(
                    """SELECT COUNT(*) FROM artifact_contents AS content
                       JOIN document_artifacts AS artifact USING (artifact_id)
                       WHERE artifact.artifact_type='credit_rating'"""
                ).fetchone()[0],
                0,
            )
            path = Path(
                conn.execute(
                    "SELECT local_path FROM response_blobs WHERE blob_id=?",
                    (attempt["blob_id"],),
                ).fetchone()[0]
            )
            self.assertEqual(path.suffix, ".html")
            self.assertEqual(path.read_bytes(), HTML_BYTES)
            self.assertEqual(
                conn.execute(
                    """SELECT acquisition_status FROM document_artifacts
                       WHERE artifact_type='credit_rating'"""
                ).fetchone()[0],
                "inaccessible",
            )
        finally:
            conn.close()

    def test_declared_type_and_logical_artifact_type_both_fail_closed(self) -> None:
        wrong_header = download_url(
            "https://example.test/report.pdf",
            artifact_type="transcript",
            session=FakeSession(
                {
                    "https://example.test/report.pdf": FakeResponse(
                        PDF_BYTES,
                        url="https://example.test/report.pdf",
                        content_type="text/html",
                    )
                }
            ),
        )
        self.assertEqual(wrong_header.result_status, "rejected_declared_media_type")

        wrong_artifact = download_url(
            "https://example.test/call.pdf",
            artifact_type="recording",
            session=FakeSession(
                {
                    "https://example.test/call.pdf": FakeResponse(
                        PDF_BYTES,
                        url="https://example.test/call.pdf",
                        content_type="application/pdf",
                    )
                }
            ),
        )
        self.assertEqual(wrong_artifact.result_status, "rejected_artifact_type")

    def test_crisil_is_refused_at_http_boundary_with_zero_calls(self) -> None:
        url = "https://www.crisil.com/en/home/ratings/report.pdf"
        session = FakeSession({})

        with self.assertRaises(BlockedTermsError):
            download_url(url, artifact_type="credit_rating", session=session)

        self.assertEqual(session.calls, [])

    def test_icra_is_refused_at_http_boundary_with_zero_calls(self) -> None:
        url = "https://www.icra.in/Rationale/ShowRationaleReport?id=42"
        session = FakeSession({})

        with self.assertRaises(BlockedTermsError):
            download_url(url, artifact_type="credit_rating", session=session)

        self.assertEqual(session.calls, [])

    def test_crisilratings_is_refused_at_http_boundary_with_zero_calls(self) -> None:
        url = "https://www.crisilratings.com/en/home/ratings/report.pdf"
        session = FakeSession({})

        with self.assertRaises(BlockedTermsError):
            download_url(url, artifact_type="credit_rating", session=session)

        self.assertEqual(session.calls, [])

    def test_redirect_to_blocked_host_is_refused_before_second_http_call(self) -> None:
        initial = "https://example.test/report"
        blocked = "https://media.crisilratings.com/ratings/report.pdf"
        first = FakeResponse(
            b"",
            url=initial,
            status_code=302,
            content_type="text/html",
            location=blocked,
        )
        session = FakeSession({initial: first})

        with self.assertRaises(BlockedTermsError):
            download_url(initial, artifact_type="credit_rating", session=session)

        self.assertEqual(session.calls, [initial])
        self.assertFalse(session.request_kwargs[0]["allow_redirects"])
        self.assertTrue(first.closed)

    def test_unsafe_redirect_shape_is_refused_before_second_http_call(self) -> None:
        initial = "https://example.test/report"
        first = FakeResponse(
            b"",
            url=initial,
            status_code=302,
            content_type="text/html",
            location="https://user:secret@example.test/report.pdf",
        )
        session = FakeSession({initial: first})

        result = download_url(
            initial, artifact_type="credit_rating", session=session
        )

        self.assertEqual(session.calls, [initial])
        self.assertTrue(first.closed)
        self.assertEqual(result.result_status, "network_error")
        self.assertEqual(result.error_code, "unsafe_redirect")

    def test_retained_bse_redirect_requires_one_exact_validated_hop(self):
        evidence = json.loads((FIXTURES / 'bse_149468_redirect.json').read_text())
        source = evidence['url']
        destination = evidence['headers']['location']

        def redirect(location=destination):
            return FakeResponse(b'', url=source, status_code=evidence['status'],
                                location=location, content_type=evidence['headers']['content-type'],
                                content_length=int(evidence['headers']['content-length']))

        pdf = (FIXTURES / 'd03_text.pdf').read_bytes()
        first = redirect()
        session = FakeSession({source: first, destination: FakeResponse(pdf, url=destination)})
        result = download_url(source, artifact_type='presentation', session=session,
                              policy=DownloadPolicy(max_redirects=1, max_bytes=len(pdf)))
        self.assertTrue(result.is_validated)
        self.assertEqual(result.body, pdf)
        self.assertEqual(result.final_url, destination)
        self.assertEqual(session.calls, [source, destination])
        self.assertTrue(all(not call['allow_redirects'] for call in session.request_kwargs))
        self.assertFalse(first.iterated)
        self.assertEqual(result.redirects[0].status_code, 302)

        from contextlib import closing
        from scrapper.db.documents.download import persist_download_result
        from scrapper.documents.recovery.finite_downloads import validate_campaign

        with closing(connect(self.db_path)) as conn:
            row = conn.execute(
                "SELECT a.artifact_id, a.company_id, a.period_end, s.artifact_source_id "
                "FROM document_artifacts a JOIN artifact_sources s USING(artifact_id) "
                "WHERE a.artifact_type='presentation' ORDER BY s.artifact_source_id LIMIT 1"
            ).fetchone()
            with conn:
                conn.execute("UPDATE artifact_sources SET document_url=? WHERE artifact_source_id=?",
                             (source, row['artifact_source_id']))
                conn.execute("""INSERT INTO artifact_download_scopes
                    (scope_id, scope_kind, artifact_types_json, created_at_utc, updated_at_utc)
                    VALUES ('bse-fixture','custom','["presentation"]',?,?)""", (OBSERVED, OBSERVED))
                job_id = conn.execute("""INSERT INTO artifact_download_queue
                    (artifact_id, requested_url, target_host, scope_id, status, attempt_count,
                     next_attempt_at_utc, created_at_utc, updated_at_utc)
                    VALUES (?,?,'www.bseindia.com','bse-fixture','RETRYABLE_FAILURE',1,?,?,?)""",
                    (row['artifact_id'], source, OBSERVED, OBSERVED, OBSERVED)).lastrowid
            selected = dict(row)
            selected.update(download_job_id=job_id, requested_url=source, target_host='www.bseindia.com',
                            redirect_destination=destination, attempt_count=1, next_attempt_at_utc=OBSERVED)
            campaign = dict(version=2, campaign_id='bse-redirect-fixture', starts_at_utc='2026-08-05T09:55:00Z',
                            expires_at_utc='2026-08-05T10:05:00Z',
                            max_requests=2, max_redirects=1, max_response_bytes=10485760, jobs=[selected])
            self.assertEqual(validate_campaign(conn, campaign, now=OBSERVED), (job_id,))
            with self.assertRaisesRegex(ValueError, 'retry state or eligibility'):
                validate_campaign(conn, campaign, now='2026-08-05T09:59:59Z')
            with self.assertRaisesRegex(ValueError, 'transport|two HTTP hops'):
                validate_campaign(conn, {**campaign, 'max_requests': 1}, now=OBSERVED)
            persisted = persist_download_result(
                conn, artifact_id=row['artifact_id'], artifact_source_ids=[row['artifact_source_id']],
                result=result, policy=DownloadPolicy(max_redirects=1),
                started_at_utc=OBSERVED, fetched_at_utc=OBSERVED, snapshot_root=self.snapshots,
            )
            self.assertIsNotNone(persisted.content_id)
            saved = conn.execute('SELECT local_path,content_sha256 FROM response_blobs WHERE blob_id=?',
                                 (persisted.blob_id,)).fetchone()
            self.assertEqual(Path(saved['local_path']).read_bytes(), pdf)
            self.assertEqual(saved['content_sha256'], hashlib.sha256(pdf).hexdigest())
            self.assertIsNotNone(conn.execute('SELECT 1 FROM document_processing_inbox WHERE content_id=?',
                                              (persisted.content_id,)).fetchone())

        for location in (
            destination.replace('https:', 'http:'),
            destination.replace('www.bseindia.com', 'api.bseindia.com'),
            destination.replace('www.bseindia.com', 'user@www.bseindia.com'),
            destination.replace('www.bseindia.com', 'www.bseindia.com:443'),
            destination.replace('AttachHis', 'Login'),
            destination.replace('f6d975f7', 'e6d975f7'),
            destination + '?next=1', destination + '#page=1', source,
        ):
            with self.subTest(location=location):
                session = FakeSession({source: redirect(location)})
                result = download_url(source, artifact_type='presentation', session=session,
                                      policy=DownloadPolicy(max_redirects=1))
                self.assertEqual(result.error_code, 'unsafe_redirect')
                self.assertEqual(session.calls, [source])

        session = FakeSession({source: redirect()})
        result = download_url(source, artifact_type='presentation', session=session,
                              policy=DownloadPolicy(max_redirects=0))
        self.assertEqual((result.http_status, result.error_code), (302, 'redirect_limit_exceeded'))
        self.assertEqual(session.calls, [source])

        for last, max_bytes, expected in (
            (FakeResponse(b'', url=destination, status_code=302, location=source), len(pdf), 'redirect_limit_exceeded'),
            (FakeResponse(b'<html>Sign in</html>', url=destination), len(pdf), 'html_response'),
            (FakeResponse(b'%PDF-1.7\ninvalid\n%%EOF', url=destination), len(pdf), 'invalid_bse_pdf'),
            (FakeResponse(pdf, url=destination), len(pdf)-1, 'stream_size_exceeded'),
        ):
            with self.subTest(expected=expected):
                session = FakeSession({source: redirect(), destination: last})
                result = download_url(source, artifact_type='presentation', session=session,
                                      policy=DownloadPolicy(max_redirects=1, max_bytes=max_bytes))
                self.assertEqual(result.error_code, expected)
                self.assertEqual(session.calls, [source, destination])

    def test_redirect_budget_retains_http_evidence_without_host_outage(self):
        from scrapper.documents.downloader import DownloadPolicy
        from scrapper.documents.download.retry import _transport_host_failure
        first='https://example.test/report';second='https://example.test/file.pdf'
        session=FakeSession({first:FakeResponse(b'',url=first,status_code=302,location=second)})
        result=download_url(first,artifact_type='presentation',session=session,
            policy=DownloadPolicy(max_redirects=0))
        self.assertEqual(result.http_status,302)
        self.assertEqual(result.error_code,'redirect_limit_exceeded')
        self.assertEqual(len(result.redirects),1)
        self.assertEqual(session.calls,[first])
        self.assertFalse(_transport_host_failure(result))

    def test_single_redirect_never_issues_a_third_request(self):
        from scrapper.documents.downloader import DownloadPolicy
        first='https://example.test/report';second='https://example.test/file.pdf'
        session=FakeSession({first:FakeResponse(b'',url=first,status_code=302,location=second),
            second:FakeResponse(b'',url=second,status_code=302,location='/third.pdf')})
        result=download_url(first,artifact_type='presentation',session=session,
            policy=DownloadPolicy(max_redirects=1))
        self.assertEqual(result.http_status,302)
        self.assertEqual(len(result.redirects),2)
        self.assertEqual(session.calls,[first,second])

    def test_content_length_stream_size_and_total_time_are_bounded(self) -> None:
        url = "https://example.test/large.pdf"
        declared = FakeResponse(
            PDF_BYTES,
            url=url,
            content_length=10_000,
        )
        result = download_url(
            url,
            artifact_type="transcript",
            policy=DownloadPolicy(max_bytes=32),
            session=FakeSession({url: declared}),
        )
        self.assertEqual(result.result_status, "too_large")
        self.assertFalse(declared.iterated)
        self.assertIsNone(result.body)

        streamed = download_url(
            url,
            artifact_type="transcript",
            policy=DownloadPolicy(max_bytes=12, chunk_bytes=8),
            session=FakeSession(
                {url: FakeResponse(b"", url=url, chunks=(b"%PDF-1.", b"4overflow"))}
            ),
        )
        self.assertEqual(streamed.result_status, "too_large")
        self.assertEqual(len(streamed.body or b""), 12)

        ticks = iter((0.0, 0.6, 0.7))
        timed = download_url(
            url,
            artifact_type="transcript",
            policy=DownloadPolicy(total_timeout_seconds=0.5),
            session=FakeSession({url: FakeResponse(PDF_BYTES, url=url)}),
            monotonic=lambda: next(ticks),
        )
        self.assertEqual(timed.result_status, "timed_out")
        self.assertEqual(timed.body, PDF_BYTES)

    def test_large_recording_streams_to_atomic_content_addressed_path(self) -> None:
        url = "https://example.test/large-recording.mp3"
        body = MP3_BYTES * 4096
        result = download_recording_to_store(
            url,
            snapshot_root=self.snapshots,
            policy=DownloadPolicy(max_bytes=len(body) + 1, chunk_bytes=1024),
            session=FakeSession(
                {
                    url: FakeResponse(
                        b"",
                        url=url,
                        content_type="audio/mpeg",
                        chunks=tuple(
                            body[position : position + 1024]
                            for position in range(0, len(body), 1024)
                        ),
                    )
                }
            ),
        )
        self.assertTrue(result.is_validated)
        self.assertIsNone(result.body)
        self.assertEqual(result.byte_size, len(body))
        self.assertEqual(result.content_sha256, hashlib.sha256(body).hexdigest())
        path = Path(result.stored_path or "")
        self.assertTrue(path.is_file())
        self.assertEqual(path.read_bytes(), body)
        self.assertEqual(list(self.snapshots.rglob("*.tmp")), [])

    def test_recording_midstream_failure_and_byte_limit_leave_no_partial(self) -> None:
        url = "https://example.test/interrupted-recording.mp3"

        class InterruptedResponse(FakeResponse):
            def iter_content(self, chunk_size: int) -> Any:
                yield MP3_BYTES
                raise requests.ConnectionError("connection lost")

        failed = download_recording_to_store(
            url,
            snapshot_root=self.snapshots,
            session=FakeSession(
                {
                    url: InterruptedResponse(
                        b"", url=url, content_type="audio/mpeg"
                    )
                }
            ),
        )
        self.assertEqual(failed.result_status, "network_error")
        self.assertIsNone(failed.stored_path)
        self.assertEqual(list(self.snapshots.rglob("*.tmp")), [])

        limited = download_recording_to_store(
            url,
            snapshot_root=self.snapshots,
            policy=DownloadPolicy(max_bytes=len(MP3_BYTES) - 1),
            session=FakeSession(
                {
                    url: FakeResponse(
                        MP3_BYTES, url=url, content_type="audio/mpeg"
                    )
                }
            ),
        )
        self.assertEqual(limited.result_status, "too_large")
        self.assertIsNone(limited.stored_path)
        self.assertEqual(list(self.snapshots.rglob("*.tmp")), [])

    def test_recording_restart_cleanup_removes_only_stale_named_partials(self) -> None:
        temporary_root = self.snapshots / ".recording-tmp"
        temporary_root.mkdir(parents=True)
        stale = temporary_root / ".recording-stream-stale.tmp"
        unrelated = temporary_root / "operator-note.tmp"
        stale.write_bytes(b"partial")
        unrelated.write_bytes(b"preserve")
        removed = cleanup_recording_temporary_files(
            self.snapshots, older_than_seconds=0, now=lambda: stale.stat().st_mtime + 1
        )
        self.assertEqual(removed, 1)
        self.assertFalse(stale.exists())
        self.assertTrue(unrelated.exists())

    def test_multiple_urls_share_bytes_and_keep_all_source_provenance(self) -> None:
        bse_url = "https://www.bseindia.com/xml-data/corpfiling/AttachLive/q1-fy26-presentation.pdf"
        ir_url = "https://www.lauruslabs.com/investors/q1-fy26/earnings-presentation.pdf"
        cdn_url = "https://cdn.bseindia.com/q1-fy26-presentation.pdf"
        session = FakeSession(
            {
                bse_url: FakeResponse(
                    b"",
                    url=bse_url,
                    status_code=302,
                    content_type="text/html",
                    location=cdn_url,
                ),
                cdn_url: FakeResponse(
                    PDF_BYTES,
                    url=cdn_url,
                    content_length=len(PDF_BYTES),
                ),
                ir_url: FakeResponse(
                    PDF_BYTES,
                    url=ir_url,
                    content_length=len(PDF_BYTES),
                ),
            }
        )
        times = iter(
            [
                "2026-08-05T12:00:00+00:00",
                "2026-08-05T12:00:01+00:00",
                "2026-08-05T12:00:02+00:00",
                "2026-08-05T12:00:03+00:00",
            ]
        )
        report = fetch_documents(
            symbol="LAURUSLABS",
            artifact_types=("presentation",),
            db_path=self.db_path,
            output=self.output,
            snapshot_root=self.snapshots,
            session_factory=lambda: session,
            now_utc=lambda: next(times),
            throttle_seconds=0,
            throttle_jitter=0,
        )
        self.assertEqual(session.calls, [bse_url, cdn_url, ir_url])
        self.assertTrue(
            all(not request["allow_redirects"] for request in session.request_kwargs)
        )
        conn = connect(self.db_path)
        try:
            actual = {
                **report["summary"],
                "download_attempt_count": conn.execute(
                    "SELECT COUNT(*) FROM artifact_download_attempts"
                ).fetchone()[0],
                "download_source_path_count": conn.execute(
                    "SELECT COUNT(*) FROM artifact_download_attempt_sources"
                ).fetchone()[0],
                "artifact_content_count": conn.execute(
                    "SELECT COUNT(*) FROM artifact_contents"
                ).fetchone()[0],
                "distinct_download_blob_count": conn.execute(
                    """SELECT COUNT(DISTINCT blob_id)
                       FROM artifact_download_attempts WHERE result_status='validated'"""
                ).fetchone()[0],
                "redirect_count": sum(row["redirect_count"] for row in report["attempts"]),
                "detected_media_type": report["attempts"][0]["detected_media_type"],
                "content_sha256": report["attempts"][0]["content_sha256"],
            }
            golden = json.loads(GOLDEN.read_text(encoding="utf-8"))
            self.assertEqual(actual, golden)
            self.assertEqual(
                conn.execute(
                    "SELECT COUNT(DISTINCT document_url) FROM artifact_download_provenance"
                ).fetchone()[0],
                2,
            )
            self.assertEqual(
                conn.execute(
                    "SELECT COUNT(DISTINCT discovery_page_url) FROM artifact_download_provenance"
                ).fetchone()[0],
                3,
            )
            first_attempt = conn.execute(
                """SELECT started_at_utc, fetched_at_utc, redirect_chain_json,
                          response_headers_json, limits_json
                   FROM artifact_download_attempts ORDER BY download_attempt_id"""
            ).fetchone()
            self.assertEqual(first_attempt["started_at_utc"], "2026-08-05T12:00:00+00:00")
            self.assertEqual(first_attempt["fetched_at_utc"], "2026-08-05T12:00:01+00:00")
            self.assertEqual(
                json.loads(first_attempt["redirect_chain_json"]),
                [{"location": cdn_url, "status_code": 302, "url": bse_url}],
            )
            self.assertEqual(
                json.loads(first_attempt["response_headers_json"])["content-length"],
                str(len(PDF_BYTES)),
            )
            self.assertEqual(json.loads(first_attempt["limits_json"])["max_redirects"], 5)
            self.assertEqual(
                [row["discovered_from_source"] for row in report["attempts"][0]["source_provenance"]],
                ["bse", "screener"],
            )
            content = conn.execute("SELECT * FROM artifact_contents").fetchone()
            self.assertEqual(content["is_official"], 1)
            self.assertEqual(content["media_type"], PDF)
            self.assertEqual(Path(self.output).exists(), True)
            exported = json.loads(self.output.read_text(encoding="utf-8"))
            self.assertEqual(exported["schema_version"], "1.0.0")
            self.assertNotIn("output", exported)
        finally:
            conn.close()


if __name__ == "__main__":
    unittest.main()
