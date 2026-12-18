from __future__ import annotations

import hashlib
import json
import os
import tempfile
import threading
import unittest
from pathlib import Path
from unittest.mock import patch

from archive_scout.cdx.client import HttpClient, TransientRequestError
from archive_scout.cdx.indexer import index_archive, _adopt_compatible_index_state
from archive_scout.cdx.parameters import cdx_query_signature, cdx_query_signatures
from archive_scout.config import ProjectConfig, NetworkConfig, load_project_config, save_project_config
from archive_scout.database.connection import open_database
from archive_scout.database.repositories import get_or_create_target, upsert_capture
from archive_scout.downloads.downloader import capture_path
from archive_scout.downloads.rate_limit import FixedRateLimiter
from archive_scout.events import Stopped
from archive_scout.network.transports import TransportResponse
from archive_scout.scanning.hitlist import search_with_hitlist
from archive_scout.ui.dashboard import read_dashboard_counts

HEADER = ['timestamp', 'original', 'mimetype', 'statuscode', 'digest', 'length']


def capture(database, root, target, number, body=None, kind='text'):
    url=f'http://example.org/{number}'
    timestamp='20010101000000'
    upsert_capture(database, dict(zip(HEADER,[timestamp,url,'text/html','200',str(number),'100'])),target,'fixture')
    row=database.execute('SELECT id FROM captures WHERE original_url=?',(url,)).fetchone()
    capture_id=int(row[0])
    path=capture_path(root,capture_id,timestamp,url)
    if body is not None:
        path.parent.mkdir(parents=True,exist_ok=True)
        path.write_bytes(body)
        database.execute("UPDATE captures SET state='downloaded_unscanned' WHERE id=?",(capture_id,))
    database.execute("INSERT INTO capture_routing(capture_id,resource_class,evidence,confident,routing,updated_at) VALUES(?,?, 'fixture',1,'downloaded_awaiting_scan','fixture')",(capture_id,kind))
    database.commit()
    return capture_id,path


class HitlistRestorationTests(unittest.TestCase):
    def test_imported_source_is_copied_to_portable_project_storage(self):
        from archive_scout.projects.importers import import_text_folder
        with tempfile.TemporaryDirectory() as temp:
            root=Path(temp)/'project'; source=Path(temp)/'source'
            root.mkdir(); source.mkdir()
            path=source/'saved.html'; body=b'<html><body>imported needle</body></html>'
            path.write_bytes(body)
            database=open_database(root)
            try:
                import_text_folder(root,source,database,threading.Event())
                result=search_with_hitlist(root,database,['imported needle'],threading.Event())
                self.assertEqual(result['matches'],1)
                self.assertEqual(result['local_checked'],1)
                self.assertEqual(path.read_bytes(),body)
                stored_path = database.execute('SELECT path FROM documents').fetchone()[0]
                self.assertTrue(Path(stored_path).is_relative_to(root))
                self.assertFalse(os.path.samefile(stored_path, path))
                path.unlink()  # Archive remains usable after source folder is removed.
                self.assertEqual(Path(stored_path).read_bytes(), body)
                self.assertEqual(search_with_hitlist(root,database,['imported needle'],threading.Event())['matches'],1)
            finally:
                database.close()

    def test_full_saved_unscanned_body_and_html_visible_text_are_searchable(self):
        with tempfile.TemporaryDirectory() as temp:
            root=Path(temp); database=open_database(root)
            try:
                target=get_or_create_target(database,'example.org/*')
                body=b'<html><body>'+b'a '*300000+b'late <b>needle</b> &amp; evidence</body></html>'
                _,path=capture(database,root,target,1,body)
                before=hashlib.sha256(path.read_bytes()).hexdigest()
                result=search_with_hitlist(root,database,['late needle','& evidence'],threading.Event())
                self.assertEqual((result['indexed_checked'],result['local_checked'],result['matches']),(1,1,1))
                hits=database.execute('SELECT keyword,fields FROM quick_search_hits ORDER BY keyword').fetchall()
                self.assertEqual(len(hits),2)
                self.assertIn('rendered',str([tuple(row) for row in hits]))
                self.assertEqual(hashlib.sha256(path.read_bytes()).hexdigest(),before)
                self.assertEqual(database.execute('SELECT COUNT(*) FROM documents').fetchone()[0],0)
            finally:
                database.close()

    def test_resume_verifies_bytes_and_freezes_inventory_boundary(self):
        with tempfile.TemporaryDirectory() as temp:
            root=Path(temp); database=open_database(root)
            try:
                target=get_or_create_target(database,'example.org/*')
                first,path=capture(database,root,target,1,b'needle one')
                capture(database,root,target,2,b'needle two')
                stop=threading.Event()
                def pause(event):
                    if event.stage=='hitlist' and event.current==1:
                        stop.set()
                with self.assertRaises(Stopped):
                    search_with_hitlist(root,database,['needle'],stop,pause,batch_size=1)
                stat=path.stat(); path.write_bytes(b'absent one'); os.utime(path,ns=(stat.st_atime_ns,stat.st_mtime_ns))
                capture(database,root,target,3,b'needle new')
                result=search_with_hitlist(root,database,['needle'],threading.Event(),batch_size=1)
                self.assertEqual((result['indexed_checked'],result['matches']),(2,1))
                self.assertEqual(database.execute('SELECT COUNT(*) FROM quick_search_hits WHERE capture_id=? AND run_id=?',(first,result['run_id'])).fetchone()[0],0)
                fresh=search_with_hitlist(root,database,['needle'],threading.Event(),batch_size=1)
                self.assertEqual((fresh['indexed_checked'],fresh['matches']),(3,2))
            finally:
                database.close()

    def test_url_matches_include_missing_bodies_but_binary_bodies_are_excluded(self):
        with tempfile.TemporaryDirectory() as temp:
            root=Path(temp); database=open_database(root)
            try:
                target=get_or_create_target(database,'example.org/*')
                capture(database,root,target,'needle-missing')
                capture(database,root,target,'image',b'needle in binary',kind='image')
                before=[tuple(row) for row in database.execute('SELECT * FROM capture_routing ORDER BY capture_id')]
                result=search_with_hitlist(root,database,['needle'],threading.Event())
                self.assertEqual((result['matches'],result['non_text'],result['missing']),(1,1,1))
                self.assertEqual([tuple(row) for row in database.execute('SELECT * FROM capture_routing ORDER BY capture_id')],before)
                self.assertEqual(database.execute('SELECT fields FROM quick_search_hits').fetchone()[0],'url')
            finally:
                database.close()

    def test_operation_and_cli_mode_have_no_network_or_scan_jobs(self):
        from archive_scout.operations import run_project
        with tempfile.TemporaryDirectory() as temp:
            root=Path(temp); database=open_database(root)
            try:
                target=get_or_create_target(database,'example.org/*')
                capture(database,root,target,1,b'needle')
            finally:
                database.close()
            config=ProjectConfig(root,hitlist_keywords=['needle'],targets=[],keywords=[])
            with patch.object(HttpClient,'get',side_effect=AssertionError('Hitlist used the network')):
                result=run_project(config,'hitlist')
            self.assertTrue(result['hitlist_csv'].exists())
            database=open_database(root)
            try:
                self.assertEqual(database.execute('SELECT COUNT(*) FROM scan_runs').fetchone()[0],0)
                self.assertEqual(database.execute('SELECT status FROM operation_runs').fetchone()[0],'complete')
            finally:
                database.close()


class IndexRestorationTests(unittest.TestCase):
    def test_six_isolated_page_timeouts_recover_without_manual_resume_or_repeating_good_pages(self):
        with tempfile.TemporaryDirectory() as temp:
            root=Path(temp)
            config=ProjectConfig(root,['example.org/*'],[],max_attempts=8,from_date='20010101',to_date='20010101',cdx_delay=0,
                                 network=NetworkConfig(index_strategy='paged',page_blocks=2,cdx_workers=3)).normalized()
            database=open_database(root)
            calls={}
            def response(_client,_urls,params,**kwargs):
                values=dict(params)
                if values.get('showNumPages')=='true':
                    return 3
                page=int(values['page']); calls[page]=calls.get(page,0)+1
                if page==1 and calls[page]<=6:
                    raise TransientRequestError('temporary replay inventory read timeout',timed_out=True)
                return [HEADER,['20010101000000',f'http://example.org/{page}','text/html','200',str(page),'10']]
            try:
                with patch.object(HttpClient,'get_cdx_any',new=response):
                    index_archive(config,database,threading.Event())
                self.assertEqual(calls,{0:1,1:7,2:1})
                self.assertEqual(database.execute('SELECT COUNT(*) FROM captures').fetchone()[0],3)
                self.assertEqual(database.execute('SELECT COUNT(*) FROM index_pages WHERE status="complete"').fetchone()[0],3)
            finally:
                database.close()

    def test_new_range_query_is_one_request_across_years_and_complete_work_is_reused(self):
        with tempfile.TemporaryDirectory() as temp:
            root=Path(temp); database=open_database(root)
            try:
                config=ProjectConfig(root,keywords=[],targets=['example.org/*'],from_date='2001',to_date='2010',cdx_delay=0, network=NetworkConfig(index_strategy='resume')).normalized()
                with patch.object(HttpClient,'get_cdx_any',return_value=[]) as getter:
                    index_archive(config,database,threading.Event())
                    index_archive(config,database,threading.Event())
                self.assertEqual(getter.call_count,1)
                params=dict(getter.call_args.args[1])
                self.assertEqual((params['from'],params['to']),('20010101000000','20101231235959'))
                self.assertEqual(database.execute('SELECT complete FROM index_coverage').fetchone()[0],1)
                self.assertEqual(database.execute('SELECT COUNT(*) FROM index_state').fetchone()[0],0)
            finally:
                database.close()

    def test_unstarted_old_config_upgrades_range_and_roundtrips_settings(self):
        with tempfile.TemporaryDirectory() as temp:
            root=Path(temp); path=root/'project.json'
            path.write_text(json.dumps({'version':'1.2.2','output_dir':temp,'targets':['example.org/*'],'from_date':'2001','to_date':'2002','cdx_filters':['statuscode:200','mimetype:text/.*'],'cdx_collapses':['urlkey'],'network':{'backend':'urllib3','trust_environment':False}}))
            config=load_project_config(path)
            self.assertEqual(config.text_collapse_scope,'range')
            save_project_config(config)
            reloaded=load_project_config(path)
            self.assertEqual(reloaded.text_collapse_scope,'range')
            self.assertEqual((reloaded.cdx_filters,reloaded.cdx_collapses,reloaded.network.backend,reloaded.network.trust_environment),(config.cdx_filters,config.cdx_collapses,'urllib3',False))

    def test_signature_adoption_retains_colliding_capture_ids_and_routing(self):
        with tempfile.TemporaryDirectory() as temp:
            root=Path(temp); database=open_database(root)
            try:
                config=ProjectConfig(root,keywords=[],targets=['example.org/*'],from_date='2001',to_date='2001',text_collapse_scope='year').normalized()
                target=get_or_create_target(database,config.targets[0])
                signature=cdx_query_signature(config)
                old=next(value for value in cdx_query_signatures(config) if value!=signature)
                row=dict(zip(HEADER,['20010101000000','http://example.org/','text/html','200','hash','12']))
                upsert_capture(database,row,target,old); upsert_capture(database,row,target,signature)
                database.execute("INSERT INTO index_state(target_id,year,query_signature,complete,seen,updated_at) VALUES(?,2001,?,1,1,'fixture')",(target,old))
                before=[tuple(row) for row in database.execute('SELECT id,query_signature FROM captures ORDER BY id')]
                _adopt_compatible_index_state(database,target,2001,config,signature)
                self.assertEqual([tuple(row) for row in database.execute('SELECT id,query_signature FROM captures ORDER BY id')],before)
            finally:
                database.close()

    def test_numbered_json_failure_does_not_make_a_text_request(self):
        class Transport:
            calls=[]
            def request(self,url,headers,max_bytes,stop_event):
                self.calls.append(url)
                return TransportResponse(data=b'<html>service problem</html>',status=200,headers={'Content-Type':'text/html'},final_url=url,backend='fixture',elapsed=0)
            def close(self):
                pass
        transport=Transport()
        client=HttpClient(FixedRateLimiter(0),1,5,'fixture',threading.Event(),transport=transport)
        try:
            with self.assertRaises(TransientRequestError):
                client.get_cdx_json_rows_any(('https://web.archive.org/web/timemap/json',),[('output','json'),('page','1')])
            self.assertEqual(len(transport.calls),1)
            self.assertIn('output=json',transport.calls[0])
        finally:
            client.close()


class MigrationRestorationTests(unittest.TestCase):
    def test_schema8_upgrade_is_additive_and_keeps_payload_routing(self):
        with tempfile.TemporaryDirectory() as temp:
            root=Path(temp); database=open_database(root)
            target=get_or_create_target(database,'example.org/*')
            capture(database,root,target,1,b'needle')
            before=[tuple(row) for row in database.execute('SELECT * FROM capture_routing')]
            for name in ('quick_search_coverage','quick_search_hits','quick_search_runs','index_pages','index_coverage'):
                database.execute('DROP TABLE '+name)
            database.execute('UPDATE schema_info SET version=8'); database.commit(); database.close()
            database=open_database(root)
            try:
                self.assertEqual(database.execute('SELECT version FROM schema_info').fetchone()[0],13)
                self.assertEqual([tuple(row) for row in database.execute('SELECT * FROM capture_routing')],before)
                self.assertEqual(database.execute('SELECT COUNT(*) FROM captures').fetchone()[0],1)
                result=search_with_hitlist(root,database,['needle'],threading.Event())
                self.assertEqual(result['matches'],1)
                counts=read_dashboard_counts(root/'archive_scout.sqlite3')
                self.assertEqual(counts['downloaded_unscanned'],1)
                self.assertEqual(counts['documents'],1)
            finally:
                database.close()


if __name__=='__main__':
    unittest.main()
