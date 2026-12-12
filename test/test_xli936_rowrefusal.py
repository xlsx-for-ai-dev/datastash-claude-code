#!/usr/bin/env python3
"""XLI-936 d2 (coordinator note N1, pins Q1): a per-row refusal. A POST that answers 200 with a row_results entry of outcome
"refused" and code "row_limit" (not an ApiError) must write the stop mark, and the next gate must return None. d1 implements it;
this test passes at base and keeps it from being lost. Run: python3 -I test/test_xli936_rowrefusal.py"""
import json
import os
import sys
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import test_xli932_push as P  # noqa: E402

ds, WB = P.ds, P.WB


class RefusingServer(P.Server):
    """The same fake, but every row it is sent comes back refused with the row_limit code."""

    def _post(self, body):
        got = super()._post(body)
        out = json.loads(got[2])
        out["row_results"] = [{"index": r["index"], "outcome": "refused", "key": r["key"], "code": "row_limit"}
                              for r in out["row_results"]]
        out["row_ids"] = []
        return got[0], got[1], json.dumps(out)


class RowRefusal(P.PushBase):
    def test_a_refused_row_with_row_limit_writes_the_stop_mark_and_closes_the_next_gate(self):
        self.srv = RefusingServer()
        ds.http = self.srv.http
        d = self.cache({"src/app.py": P.entry(0, 1)})
        self.assertIsNotNone(ds.filemap_sync_gate(d), "the gate is open before the refusal")
        self.push(d)
        self.assertEqual(d["paths"]["src/app.py"][:2], [0, 1], "a refused row keeps its unsent")
        with open(self.stop_file()) as f:
            mark = json.load(f)
        self.assertEqual((mark.get("stopped"), mark.get("version")), ("row_limit", ds.PLUGIN_VERSION))
        self.srv.calls.clear()
        self.assertIsNone(ds.filemap_sync_gate(d), "the stop mark closes the next gate")
        self.assertEqual(self.srv.posted(), [])


if __name__ == "__main__":
    unittest.main()
