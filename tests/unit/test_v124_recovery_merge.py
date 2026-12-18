"""Persistent retry scheduling tests (project merging was retired in 1.4.0)."""
from __future__ import annotations

import tempfile
import time
import unittest
from pathlib import Path

from archive_scout.database.connection import open_database
from archive_scout.downloads.schedule import record_failure, clear_retry, next_due
from archive_scout.database.repositories import record_error, get_or_create_target, upsert_capture


class PersistentRetryAndMerge(unittest.TestCase):
    def test_retry_checkpoint_survives_reopen_and_clears_on_success(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            db = open_database(root)
            target = get_or_create_target(db, "example.com/*")
            upsert_capture(db, {"original":"http://example.com/p", "timestamp":"20050101000000",
                 "mimetype":"text/html","statuscode":"200","digest":"","length":"12"},target,"sig")
            cid=int(db.execute("SELECT id FROM captures").fetchone()[0]); db.execute("UPDATE captures SET state='error' WHERE id=?",(cid,))
            record_error(db,"download","connection","unavailable",capture_id=cid,retryable=True)
            record_failure(db,cid,"connection",None,True,0.25,30)
            first=next_due(db);self.assertIsNotNone(first);self.assertGreater(first,time.time())
            db.commit();db.close()
            reopened=open_database(root)
            self.assertAlmostEqual(next_due(reopened),first,delta=0.001)
            record_failure(reopened,cid,"timeout",None,True,0.25,30)
            self.assertEqual(reopened.execute("SELECT failure_count FROM text_retry_schedule").fetchone()[0],2)
            clear_retry(reopened,cid)
            self.assertIsNone(next_due(reopened))
            reopened.close()

if __name__=='__main__': unittest.main()
