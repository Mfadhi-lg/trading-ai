"""Synthetic inline peer capture, strict spans and genuine-fetch provenance."""
from contextlib import closing
from dataclasses import replace
from decimal import Decimal
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock
import hashlib
import json
import sqlite3
import tempfile
import unittest

from scrapper.core.http import FetchResponse
from scrapper.db.database import init_db
from scrapper.db.repo import store_parsed_peer_table
from scrapper.sources.screener.models import Metric, ParsedCompany, Quote
from scrapper.sources.screener.peers import METRICS_BY_TOOLTIP, parse_peer_table
from scrapper.validation.screener import validate_peer_parse
from scrapper.workflows.screener.ingest import (
    ingest_screener_response, reprocess_screener_blobs,
    scrape_screener_company, scrape_screener_company_path,
)

URL='https://www.screener.in/company/SYNTH/'
NOW='2026-12-04T00:00:00+00:00'


def peer_html(*, custom=False, grouped=False, metadata=False, inline=True, subject_link=False):
    headers=['<th></th>','<th>Name</th>']
    if custom:headers += [f'<th data-tooltip="Custom {n}">Custom {n}</th>' for n in range(5)]
    headers += [f'<th data-tooltip="{name}">{name}</th>' for name in METRICS_BY_TOOLTIP]
    if metadata:headers += ['<th data-tooltip="Last result date">YYYYMM Qtr Date</th>']
    rows=[]
    for n in (1,2):
        name=f'<a href="{URL}">Synthetic</a>' if n==1 and subject_link else ('Synthetic' if n==1 else '<a href="/company/OTHER/">Other</a>')
        cells=['<td>1</td>',f'<td>{name}</td>']
        if custom:
            cells += ['<td class="row-group-label" colspan="5">Source group label</td>'] if grouped and n==2 else ['<td>2</td>']*5
        cells += ['<td>10.25</td>']*len(METRICS_BY_TOOLTIP)
        if metadata:cells += ['<td>202609</td>']
        rows.append(f'<tr data-row-company-id="{n}">'+''.join(cells)+'</tr>')
    body='<div data-page-results><table><tbody><tr>'+''.join(headers)+'</tr>'+''.join(rows)+'</tbody></table></div>'
    if inline:
        body=f'<link rel="canonical" href="{URL}"><div id="company-info" data-company-id="1" data-warehouse-id="2" data-consolidated="false"></div><section id="peers">'+body+'</section>'
    return body.encode()


def response(content):
    return FetchResponse(URL,URL,200,content,'text/html','utf-8',None,None,'synthetic','ok')


def parsed_company():
    return ParsedCompany('Synthetic','SYNTH','','standalone','1','2',URL,
        Quote('10','10','INR','synthetic',None,'Asia/Kolkata','unparsed'),
        metrics=[Metric(0,'Market Cap','market_cap','1000','1000',None,'INR_CRORE','10000000',None)])


def sqlite_connection(path):
    c=sqlite3.connect(path);c.row_factory=sqlite3.Row;c.execute('PRAGMA foreign_keys=ON');return c


def main_validation_fixture(conn,parse_id,*args,**kwargs):
    # Full-company validation is unrelated to this synthetic peer/provenance contract.
    conn.execute("UPDATE parse_artifacts SET validation_status='passed' WHERE parse_id=?",(parse_id,));conn.commit()


class ParserTests(unittest.TestCase):
    def test_retained_simca_without_ordinal_preserves_identity_and_alignment(self):
        body = (Path(__file__).parent / 'fixtures/screener/simca_93607/93607.html').read_bytes()
        parsed = parse_peer_table(body, '1285975')
        cells = {(c.row, c.column): c for c in parsed.cells}
        self.assertEqual((len(cells), len(parsed.observations)), (140, 107))
        self.assertEqual(cells[3, 0].role, 'row_header')
        self.assertIn('Simca Advertis.', cells[3, 0].display_text)
        group = cells[7, 1]
        self.assertEqual((group.role, group.colspan, group.display_text),
                         ('row_group_label', 5, 'Other similar company'))
        self.assertEqual(cells[7, 15].role, 'source_metadata')
        subject = [o for o in parsed.observations if o.is_subject_company]
        self.assertTrue(subject)
        self.assertEqual({o.peer_source_url for o in subject}, {'https://www.screener.in/company/SIMCA/'})
        trailing = [o for o in parsed.observations if o.row == 7]
        self.assertEqual([(o.column, o.metric_code, o.value_decimal) for o in trailing[:2]],
                         [(6, 'current_price', '28'), (7, 'price_to_earnings', '5.4')])
        self.assertEqual({o.column for o in trailing}, set(range(6, 15)))
        with self.assertRaisesRegex(ValueError, 'recognized metrics or is unmarked'):
            parse_peer_table(body.replace(b' row-group-label', b' unmarked-group'), '1285975')
        with self.assertRaisesRegex(ValueError, 'identity columns overlap'):
            parse_peer_table(body.replace(b'<th class="text" scope="colgroup">', b'<th scope="colgroup">'), '1285975')

    def test_retained_nbfc_custom_groups_keep_core_columns_aligned(self):
        folder = Path(__file__).parent / 'fixtures/screener/inline_comparables'
        fivestar, goldiam = json.loads((folder / 'provenance.json').read_text())
        body = (folder / f"{fivestar['fetch_id']}.html").read_bytes()
        self.assertEqual(hashlib.sha256(body).hexdigest(), fivestar['fixture_sha256'])
        parsed = parse_peer_table(body, fivestar['source_company_id'])
        grouped = next(cell for cell in parsed.cells if cell.role == 'row_group_label')
        self.assertEqual((grouped.row, grouped.column, grouped.rowspan, grouped.colspan,
                          grouped.display_text), (5, 2, 3, 5, 'Other similar companies'))
        self.assertEqual({item.column for item in parsed.observations if item.row in (5, 6, 7)},
                         set(range(7, 16)))
        known = [item for item in parsed.observations if item.metric_code]
        self.assertTrue(all(item.value_decimal is not None or item.missing_kind for item in known))
        aum = [item for item in parsed.observations if 'Assets under management' in item.metric_label_raw]
        self.assertTrue(aum)
        self.assertTrue(all(item.metric_code is None and item.value_decimal is None for item in aum))
        with self.assertRaisesRegex(ValueError, 'unsupported spans or width'):
            parse_peer_table(body.replace(b'rowspan="3"', b'rowspan="4"'), fivestar['source_company_id'])
        body = (folder / f"{goldiam['fetch_id']}.html").read_bytes()
        self.assertEqual(hashlib.sha256(body).hexdigest(), goldiam['fixture_sha256'])
        with self.assertRaisesRegex(ValueError, 'primary identity or canonical differs'):
            parse_peer_table(body, goldiam['source_company_id'])

    def test_retained_simca_preserves_custom_cells_without_typing_them(self):
        source = Path(__file__).parent / 'fixtures/screener/simca_93589'
        fixture = json.loads((source / 'provenance.json').read_text())
        parsed = parse_peer_table((source / '93589.html').read_bytes(), '1285975')
        cells = {(c.row, c.column): c for c in parsed.cells}
        observations = {(o.row, o.column): o for o in parsed.observations}
        self.assertEqual(len(cells), 149)
        self.assertEqual(len(fixture['untyped_observations']), 20)
        for evidence in fixture['untyped_observations']:
            coord = evidence['row'], evidence['column']
            cell, observation = cells[coord], observations[coord]
            with self.subTest(coord=coord):
                self.assertEqual(cell.raw_text, evidence['raw_text'])
                self.assertEqual(cells[0, coord[1]].raw_text, evidence['label_raw'])
                self.assertEqual(observation.metric_label_raw, evidence['label'])
                self.assertEqual(observation.display_value, evidence['display'])
                self.assertEqual(observation.missing_kind, evidence['missing_kind'])
                self.assertEqual((observation.metric_code, observation.value_decimal,
                                  observation.unit_code, observation.scale_multiplier), (None,) * 4)
        self.assertEqual((observations[1, 9].display_value, observations[1, 9].value_decimal),
                         ('1,118', '1118'))
        self.assertEqual(observations[1, 10].value_decimal, '0.24')
        self.assertEqual(observations[1, 3].missing_kind, 'dash')
        self.assertEqual((cells[1, 16].role, cells[1, 16].raw_text), ('source_metadata', 'Sep-26'))
        self.assertNotIn((1, 16), observations)

    def test_recognized_numbers_require_valid_grouping_and_entire_cell(self):
        body = peer_html()
        for display, expected in (
            ('1,234.50', '1234.50'), ('−1,23,456.00', '-123456.00'),
            ('1,2,345', None), ('value 12', None), ('0.5%', None),
            ('1.0.3', None), ('1e3', None), ('9 999', None),
        ):
            with self.subTest(display=display):
                changed = body.replace(b'<td>10.25</td>', f'<td>{display}</td>'.encode(), 1)
                self.assertEqual(parse_peer_table(changed, '1').observations[0].value_decimal, expected)

    def test_marked_custom_span_preserves_raw_cell_and_core_column_alignment(self):
        parsed=parse_peer_table(peer_html(custom=True,grouped=True,metadata=True),'1')
        label=next(c for c in parsed.cells if c.role=='row_group_label')
        self.assertEqual((label.row,label.column,label.colspan,label.raw_text),(2,2,5,'Source group label'))
        self.assertFalse(any(o.row==2 and 2<=o.column<7 for o in parsed.observations))
        core=[o for o in parsed.observations if o.row==2]
        self.assertEqual([o.column for o in core],list(range(7,16)))
        self.assertEqual(core[0].metric_code,'current_price');self.assertEqual(core[0].value_decimal,'10.25')
        self.assertFalse(any(o.column==16 for o in parsed.observations))
        self.assertEqual(len([c for c in parsed.cells if c.role=='source_metadata']),2)
        self.assertTrue(any(o.metric_code is None for o in parsed.observations if o.row==1))

    def test_unmarked_core_or_bad_width_spans_fail_closed(self):
        body=peer_html(custom=True,grouped=True)
        variants=(body.replace(b'class="row-group-label"',b'class="other"'),
            body.replace(b'colspan="5"',b'colspan="6"'),
            body.replace(b'colspan="5"',b'colspan="4"'),
            body.replace(b'<td>10.25</td>',b'<td rowspan="2">10.25</td>',1),
            peer_html().replace(b'<td>10.25</td>',b'<td class="row-group-label" colspan="2">10.25</td>',1))
        for changed in variants:
            with self.subTest(changed=changed[-40:]),self.assertRaises(ValueError):parse_peer_table(changed,'1')

    def test_metadata_requires_both_explicit_tooltip_and_yyyymm_unit(self):
        body=peer_html(metadata=True)
        self.assertFalse(any(o.display_value=='202609' for o in parse_peer_table(body,'1').observations))
        for changed in (body.replace(b'Last result date',b'Unknown date'),body.replace(b'YYYYMM Qtr Date',b'Unspecified date')):
            self.assertTrue(any(o.metric_code is None and o.display_value=='202609' for o in parse_peer_table(changed,'1').observations))

    def test_inline_subject_url_uses_canonical_without_fabricating_cell_link(self):
        parsed=parse_peer_table(peer_html(),'1')
        subject=[o for o in parsed.observations if o.is_subject_company]
        self.assertTrue(subject);self.assertTrue(all(o.peer_source_url==URL for o in subject))
        self.assertIsNone(next(c for c in parsed.cells if c.row==1 and c.column==1).link_url)
        legacy=parse_peer_table(peer_html(inline=False),'1')
        self.assertTrue(all(o.peer_source_url is None for o in legacy.observations if o.is_subject_company))

    def test_inline_conflicting_identity_or_canonical_is_rejected(self):
        body=peer_html()
        variants=(body.replace(b'data-company-id="1"',b'data-company-id="9"'),
            body.replace(URL.encode(),b'https://evil.invalid/company/SYNTH/'),
            body.replace(URL.encode(),b'https://www.screener.in:443/company/SYNTH/'),
            body.replace(URL.encode(),b'https://user@www.screener.in/company/SYNTH/'),
            body.replace(URL.encode(),URL.encode()+b'?x=1'),
            body.replace(URL.encode(),URL.encode()+b'#fragment'),
            body+b'<link rel="canonical" href="https://www.screener.in/company/SYNTH/">',
            body+b'<div id="company-info" data-company-id="1"></div>',
            body.replace(b'data-consolidated="false"',b'data-consolidated="true"'),
            body.replace(b'<link rel="canonical"',b'<link rel="other"'))
        for changed in variants:
            with self.subTest(changed=changed[:120]),self.assertRaises(ValueError):parse_peer_table(changed,'1')

    def test_full_page_scopes_peer_section_and_does_not_accept_unrelated_table(self):
        body=peer_html()
        unrelated=peer_html(inline=False,subject_link=True).replace(b'data-row-company-id="1"',b'data-row-company-id="99"')
        parsed=parse_peer_table(unrelated+body,'1')
        self.assertTrue(any(o.is_subject_company for o in parsed.observations))
        with self.assertRaises(ValueError):parse_peer_table(unrelated+b'<section id="peers"><p>Loading peers table</p></section>','1')


class WorkflowTests(unittest.TestCase):
    def test_both_acquisition_entrypoints_skip_peer_http_for_inline_capture(self):
        body=peer_html();value=response(body);ingest=Mock(return_value='saved');peer_fetch=Mock(side_effect=AssertionError('peer HTTP'))
        self.assertEqual(scrape_screener_company('SYNTH',fetch_screener=lambda _:value,
            parse_company_page=lambda *a:parsed_company(),scope_snapshot=lambda _:{'market_cap_crore':Decimal('1000')},
            fetch_screener_peers=peer_fetch,fetch_screener_quick_ratios=lambda *a:value,
            fetch_screener_commentary=lambda *a:value,ingest_screener_response=ingest),'saved')
        self.assertIsNone(ingest.call_args.args[3]);peer_fetch.assert_not_called()
        client=SimpleNamespace(fetch_company=lambda _:value,fetch_peers=peer_fetch,
            fetch_quick_ratios=lambda *a:value,fetch_commentary=lambda *a:value)
        self.assertEqual(scrape_screener_company_path('/company/SYNTH/','standalone',host_client=client,
            parse_company_page=lambda *a:parsed_company(),scope_snapshot=lambda _:{'market_cap_crore':Decimal('1000')},
            ingest_screener_response=ingest),'saved')
        self.assertIsNone(ingest.call_args.args[3]);peer_fetch.assert_not_called()

    def test_placeholder_retains_legacy_peer_http_fallback(self):
        value=response(b'<section id="peers"><p>Loading peers table</p></section>');peer_fetch=Mock(return_value=value)
        ingest=Mock(return_value='saved')
        scrape_screener_company('SYNTH',fetch_screener=lambda _:value,
            parse_company_page=lambda *a:parsed_company(),scope_snapshot=lambda _:{'market_cap_crore':Decimal('1000')},
            fetch_screener_peers=peer_fetch,fetch_screener_quick_ratios=lambda *a:value,
            fetch_screener_commentary=lambda *a:value,ingest_screener_response=ingest)
        peer_fetch.assert_called_once_with('https://www.screener.in/api/company/2/peers/',URL)
        self.assertIs(ingest.call_args.args[3],value)

    def test_missing_inline_saved_blob_closes_connection(self):
        cursor=SimpleNamespace(fetchone=lambda:{'local_path':'/nonexistent/isolated-inline-source.html'})
        conn=SimpleNamespace(execute=lambda *a:cursor,close=Mock())
        with self.assertRaises(FileNotFoundError):reprocess_screener_blobs('SYNTH','standalone',1,1,
            connect=lambda _:conn,init_db=lambda _:None)
        conn.close.assert_called_once()


class PersistenceTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory();self.addCleanup(self.temp.cleanup)
        self.root=Path(self.temp.name);self.db=self.root/'synthetic.db'
        with closing(sqlite_connection(self.db)) as c:init_db(c,apply_migrations=True)

    def kwargs(self):
        return dict(db_path=self.db,export_root=self.root/'exports',connect=sqlite_connection,
            parse_company_page=lambda *a:parsed_company(),validate_parse=main_validation_fixture)

    def ingest(self,body):
        return ingest_screener_response('SYNTH','standalone',response(body),
            snapshot_root=self.root/'snapshots',scope_snapshot=lambda _:{'market_cap_crore':Decimal('1000')},
            **self.kwargs())

    def seed_legacy_peer_capture(self, body, *, main_version=None):
        peer = replace(response(peer_html(inline=False, subject_link=True)),
            requested_url='https://www.screener.in/api/company/2/peers/',
            final_url='https://www.screener.in/api/company/2/peers/')
        options = self.kwargs()
        if main_version is not None:
            options['PARSER_VERSION'] = main_version
        result = ingest_screener_response('SYNTH','standalone',response(body),peer,
            snapshot_root=self.root/'snapshots',scope_snapshot=lambda _:{'market_cap_crore':Decimal('1000')},
            **options)
        return result

    def test_cached_main_rejects_failed_inline_peer_before_replacing_good_link(self):
        body = peer_html().replace(b'<td>10.25</td>',b'<td>not-a-number</td>',1)
        first = self.seed_legacy_peer_capture(body)
        with closing(sqlite_connection(self.db)) as c:
            accepted = [tuple(r) for r in c.execute('SELECT * FROM accepted_page_versions')]
        with self.assertRaisesRegex(ValueError,'Peer artifact failed validation'):
            self.ingest(body)
        with closing(sqlite_connection(self.db)) as c:
            self.assertEqual(c.execute('SELECT supplemental_parse_id FROM supplemental_parse_links WHERE parent_parse_id=?',(first.parse_id,)).fetchone()[0],first.peer_parse_id)
            self.assertEqual([tuple(r) for r in c.execute('SELECT * FROM accepted_page_versions')],accepted)
            self.assertEqual(c.execute("SELECT count(*) FROM parse_artifacts WHERE parser_name='screener-peer-table' AND validation_status='failed'").fetchone()[0],1)

    def test_reprocessing_rejects_new_and_cached_failed_inline_peer(self):
        body = peer_html().replace(b'<td>10.25</td>',b'<td>not-a-number</td>',1)
        first = self.seed_legacy_peer_capture(body)
        with closing(sqlite_connection(self.db)) as c:
            accepted = [tuple(r) for r in c.execute('SELECT * FROM accepted_page_versions')]
        for _ in range(2):
            with self.assertRaisesRegex(ValueError,'Peer artifact failed validation'):
                reprocess_screener_blobs('SYNTH','standalone',first.blob_id,first.blob_id,**self.kwargs())
            with closing(sqlite_connection(self.db)) as c:
                self.assertEqual(c.execute('SELECT supplemental_parse_id FROM supplemental_parse_links WHERE parent_parse_id=?',(first.parse_id,)).fetchone()[0],first.peer_parse_id)
                self.assertEqual([tuple(r) for r in c.execute('SELECT * FROM accepted_page_versions')],accepted)

    def test_new_main_version_preserves_old_accepted_peer_provenance(self):
        from scrapper.config import PARSER_VERSION
        self.assertEqual(PARSER_VERSION,'1.1.6')
        body = peer_html()
        old = self.seed_legacy_peer_capture(body,main_version='1.1.5')
        new = self.ingest(body)
        self.assertNotEqual(old.parse_id,new.parse_id)
        with closing(sqlite_connection(self.db)) as c:
            self.assertEqual(c.execute('SELECT supplemental_parse_id FROM supplemental_parse_links WHERE parent_parse_id=?',(old.parse_id,)).fetchone()[0],old.peer_parse_id)
            self.assertEqual(c.execute('SELECT supplemental_parse_id FROM supplemental_parse_links WHERE parent_parse_id=?',(new.parse_id,)).fetchone()[0],new.peer_parse_id)
            self.assertEqual(c.execute('SELECT parser_version FROM parse_artifacts WHERE parse_id=?',(old.parse_id,)).fetchone()[0],'1.1.5')

    def test_inline_ingest_and_reprocess_reuse_genuine_fetch_and_blob(self):
        body=peer_html(metadata=True);result=self.ingest(body)
        self.assertEqual(result.peer_fetch_id,result.fetch_id);self.assertEqual(result.peer_blob_id,result.blob_id)
        with closing(sqlite_connection(self.db)) as c:
            self.assertEqual(c.execute('SELECT count(*) FROM fetch_observations').fetchone()[0],1)
            original=c.execute('SELECT * FROM fetch_observations').fetchone()
            self.assertEqual((original['requested_url'],original['resource_kind']),(URL,'company_page'))
            blob=c.execute('SELECT * FROM response_blobs').fetchone()
            self.assertEqual(Path(blob['local_path']).read_bytes(),body)
            self.assertEqual(blob['content_sha256'],hashlib.sha256(body).hexdigest())
            self.assertEqual(c.execute('SELECT count(*) FROM parse_artifacts').fetchone()[0],2)
            self.assertEqual(c.execute('SELECT supplemental_parse_id FROM supplemental_parse_links').fetchone()[0],result.peer_parse_id)
        replay=reprocess_screener_blobs('SYNTH','standalone',result.blob_id,result.blob_id,**self.kwargs())
        self.assertEqual((replay.peer_fetch_id,replay.peer_blob_id,replay.peer_parse_id),
            (result.fetch_id,result.blob_id,result.peer_parse_id))
        with closing(sqlite_connection(self.db)) as c:
            self.assertEqual(c.execute('SELECT count(*) FROM fetch_observations').fetchone()[0],1)
            self.assertEqual(Path(c.execute('SELECT local_path FROM response_blobs').fetchone()[0]).read_bytes(),body)

    def test_unknown_custom_metrics_still_require_manual_review(self):
        body=peer_html(custom=True,grouped=True,metadata=True)
        with closing(sqlite_connection(self.db)) as c:
            c.execute("INSERT INTO response_blobs(blob_id,content_sha256,byte_size,local_path,first_observed_at_utc,created_at_utc) VALUES(1,?,?,'synthetic',?,?)",('a'*64,len(body),NOW,NOW))
            c.execute("INSERT INTO parse_artifacts(parse_id,blob_id,parser_name,parser_version,manifest_version,parsed_at_utc,parse_status,validation_status) VALUES(1,1,'synthetic','1','1',?,'pending','pending')",(NOW,))
            store_parsed_peer_table(c,1,parse_peer_table(body,'1'),'standalone',NOW)
            self.assertEqual(validate_peer_parse(c,1,'1','SYNTH'),'passed_with_warnings')
            row=c.execute("SELECT severity,status FROM validation_results WHERE rule_code='known_peer_metrics'").fetchone()
            self.assertEqual(tuple(row),('manual_review','failed'))
            self.assertEqual(c.execute("SELECT count(*) FROM peer_observations WHERE metric_code IS NULL AND display_value='202609'").fetchone()[0],0)

    def test_invalid_inline_table_is_retained_and_not_accepted(self):
        body=peer_html().replace(b'<td>10.25</td>',b'<td colspan="2">10.25</td>',1)
        with self.assertRaises(ValueError):self.ingest(body)
        with closing(sqlite_connection(self.db)) as c:
            self.assertEqual(c.execute('SELECT count(*) FROM accepted_page_versions').fetchone()[0],0)
            self.assertEqual(c.execute('SELECT count(*) FROM fetch_observations').fetchone()[0],1)
            self.assertEqual(Path(c.execute('SELECT local_path FROM response_blobs').fetchone()[0]).read_bytes(),body)


if __name__=='__main__':unittest.main()
