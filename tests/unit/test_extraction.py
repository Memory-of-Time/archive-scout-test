from __future__ import annotations

import unittest

from archive_scout.parsing.embeds import extract_embed_candidates


class ExtractionTests(unittest.TestCase):
    def test_legacy_embed_recovery_detects_players_and_script_urls(self):
        raw = """
        <object classid="clsid:6BF52A52"><param name="URL" value="movie.wmv"></object>
        <embed src="player.swf" type="application/x-shockwave-flash">
        <script>var file = 'https://cdn.example.net/video.flv';</script>
        """
        items = extract_embed_candidates(raw, "http://example.com/thread/")
        urls = {item.url for item in items}
        self.assertIn("http://example.com/thread/movie.wmv", urls)
        self.assertIn("http://example.com/thread/player.swf", urls)
        self.assertIn("https://cdn.example.net/video.flv", urls)
        self.assertTrue(any(item.player == "Windows Media Player" for item in items))
        self.assertTrue(any(item.player == "Adobe Flash" for item in items))


if __name__ == "__main__":
    unittest.main()
