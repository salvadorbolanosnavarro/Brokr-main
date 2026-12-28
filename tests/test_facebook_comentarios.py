"""Page comments (read/reply/hide) and single-ad management for Meta App Review."""
from __future__ import annotations

import json
import unittest
from unittest import mock

from fastapi import FastAPI
from fastapi.testclient import TestClient

from routers import facebook_ads_manage as ads
from routers import facebook_page_comments as pc


class _Resp:
    def __init__(self, status, payload):
        self.status_code = status
        self._payload = payload
        self.text = json.dumps(payload)

    def json(self):
        return self._payload


async def _user(_request):
    return "user-1"


def _client(router):
    app = FastAPI()
    app.include_router(router)
    return TestClient(app)


class PageCommentsTests(unittest.TestCase):
    def setUp(self):
        self.calls = []

        async def row(_uid):
            return {"page_token": "PAGE_TOKEN", "meta": {"page_id": "111", "user_token": "U"}}

        async def fake_request(_client, method, path, *, token="", params=None, data=None, json_body=None, **_):
            self.calls.append((method, path, token, params, data))
            if method == "GET":
                return _Resp(200, {"data": [
                    {"id": "111_1_9", "message": "¿Sigue disponible?", "from": {"id": "77", "name": "Ana"},
                     "created_time": "2026-12-14T10:00:00+0000", "can_hide": True, "can_comment": True,
                     "comments": {"data": [{"id": "111_1_10", "message": "Sí", "from": {"id": "111", "name": "Mi página"},
                                            "created_time": "2026-12-14T11:00:00+0000"}]}},
                ]})
            return _Resp(200, {"id": "111_1_11", "success": True})

        self.patches = [
            mock.patch.object(pc, "get_user_id_from_token", _user),
            mock.patch.object(pc, "get_facebook_meta_row", row),
            mock.patch.object(pc, "_fb_request", fake_request),
        ]
        for p in self.patches:
            p.start()
        self.client = _client(pc.router)

    def tearDown(self):
        for p in self.patches:
            p.stop()

    def test_lists_comments_with_page_replies(self):
        r = self.client.get("/facebook/page-comments", params={"post_id": "111_1"})
        self.assertEqual(r.status_code, 200)
        c = r.json()["comentarios"][0]
        self.assertEqual(c["autor"], "Ana")
        self.assertFalse(c["es_pagina"])
        self.assertTrue(c["respuestas"][0]["es_pagina"])
        self.assertEqual(self.calls[0][1], "111_1/comments")
        self.assertEqual(self.calls[0][2], "PAGE_TOKEN")

    def test_reply_posts_as_page(self):
        r = self.client.post("/facebook/page-comments/reply", json={"comment_id": "111_1_9", "message": " Hola "})
        self.assertEqual(r.status_code, 200)
        self.assertEqual(self.calls[-1][:3], ("POST", "111_1_9/comments", "PAGE_TOKEN"))
        self.assertEqual(self.calls[-1][4], {"message": "Hola"})

    def test_hide_and_rejects_bad_ids(self):
        r = self.client.post("/facebook/page-comments/hide", json={"comment_id": "111_1_9", "hidden": True})
        self.assertEqual(r.status_code, 200)
        self.assertEqual(self.calls[-1][4], {"is_hidden": "true"})
        bad = self.client.post("/facebook/page-comments/hide", json={"comment_id": "../me", "hidden": True})
        self.assertEqual(bad.status_code, 400)
        empty = self.client.post("/facebook/page-comments/reply", json={"comment_id": "1_2", "message": "  "})
        self.assertEqual(empty.status_code, 400)

    def test_missing_permission_is_explained(self):
        async def denied(*_a, **_k):
            return _Resp(403, {"error": {"code": 200, "message": "requires pages_manage_engagement permission"}})

        with mock.patch.object(pc, "_fb_request", denied):
            r = self.client.post("/facebook/page-comments/reply", json={"comment_id": "1_2", "message": "x"})
        self.assertEqual(r.status_code, 403)
        self.assertIn("Reconecta Facebook", r.json()["detail"])


class AdsManageTests(unittest.TestCase):
    def setUp(self):
        self.posts = []

        async def meta(_uid):
            return {"user_token": "U", "ad_account_id": "act_555"}

        async def get_json(_client, path, **_):
            return {"account_id": "555" if path != "999" else "123", "status": "PAUSED"}

        async def request(_client, method, path, *, json_body=None, **_):
            self.posts.append((method, path, json_body))
            return _Resp(200, {"success": True})

        self.patches = [
            mock.patch.object(ads, "get_user_id_from_token", _user),
            mock.patch.object(ads, "get_facebook_meta", meta),
            mock.patch.object(ads, "_fb_get_json", get_json),
            mock.patch.object(ads, "_fb_request", request),
        ]
        for p in self.patches:
            p.start()
        self.client = _client(ads.router)

    def tearDown(self):
        for p in self.patches:
            p.stop()

    def test_toggle_own_ad(self):
        r = self.client.post("/facebook/ad/toggle", json={"ad_id": "42", "status": "PAUSED"})
        self.assertEqual(r.status_code, 200)
        self.assertTrue(r.json()["ok"])
        self.assertEqual(self.posts, [("POST", "42", {"status": "PAUSED"})])

    def test_refuses_ad_of_other_account(self):
        r = self.client.post("/facebook/ad/toggle", json={"ad_id": "999", "status": "ACTIVE"})
        self.assertEqual(r.status_code, 403)
        self.assertEqual(self.posts, [])


if __name__ == "__main__":
    unittest.main()
