import json
import os
import sys
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from app import net, wiki  # noqa: E402

CDN = "https://static.wikia.nocookie.net/escapefromtarkov_gamepedia/images/"


def answers(*payloads):
    return mock.patch.object(net, "get", side_effect=[(json.dumps(p).encode(), {}) for p in payloads])


class Titles(unittest.TestCase):
    def test_only_the_tarkov_wiki_is_accepted(self):
        self.assertEqual(wiki.title_from_link("https://escapefromtarkov.fandom.com/wiki/Search_Mission"), "Search_Mission")
        self.assertEqual(wiki.title_from_link("https://escapefromtarkov.fandom.com/wiki/Hot_Wheels_-_Let%27s_Try_Again"),
                         "Hot_Wheels_-_Let's_Try_Again")
        for bad in (None, "", "http://escapefromtarkov.fandom.com/wiki/X", "https://evil.example/wiki/X",
                    "https://escapefromtarkov.fandom.com.evil.example/wiki/X", "https://escapefromtarkov.fandom.com/other/X"):
            self.assertIsNone(wiki.title_from_link(bad), bad)


class Images(unittest.TestCase):
    def setUp(self):
        wiki._cache.clear()

    def test_guide_images_are_listed_without_banners_and_icons(self):
        listing = {"parse": {"images": ["Quest_Map.png", "Quest_Banner.png", "Item_icon.png", "Quest_Spot_1.jpg", "diagram.svg"]}}
        info = {"query": {"pages": {
            "1": {"title": "File:Quest Map.png", "imageinfo": [{"thumburl": CDN + "t/map.png", "url": CDN + "map.png"}]},
            "2": {"title": "File:Quest Spot 1.jpg", "imageinfo": [{"url": CDN + "spot1.jpg"}]}}}}
        with answers(listing, info) as call:
            result = wiki.images("Quest")
        self.assertEqual([(i["label"], i["url"], i["full"]) for i in result],
                         [("Quest Map", CDN + "t/map.png", CDN + "map.png"), ("Quest Spot 1", CDN + "spot1.jpg", CDN + "spot1.jpg")])
        self.assertEqual(call.call_count, 2)
        self.assertNotIn("Banner", call.call_args[0][0])  # skipped files are not even requested

    def test_result_is_cached(self):
        listing, info = {"parse": {"images": ["A.png"]}}, {"query": {"pages": {"1": {"title": "File:A.png", "imageinfo": [{"url": CDN + "a.png"}]}}}}
        with answers(listing, info) as call:
            wiki.images("Q")
            wiki.images("Q")
        self.assertEqual(call.call_count, 2)

    def test_files_from_other_hosts_are_dropped(self):
        listing = {"parse": {"images": ["A.png"]}}
        info = {"query": {"pages": {"1": {"title": "File:A.png", "imageinfo": [{"url": "https://evil.example/a.png"}]}}}}
        with answers(listing, info):
            self.assertEqual(wiki.images("Q"), [])

    def test_page_without_images_makes_one_request(self):
        with answers({"parse": {"images": []}}) as call:
            self.assertEqual(wiki.images("Q"), [])
        self.assertEqual(call.call_count, 1)

    def test_missing_page_and_network_problems_are_readable(self):
        with answers({"error": {"code": "missingtitle"}}):
            with self.assertRaises(wiki.WikiError) as caught:
                wiki.images("Nope")
        self.assertIn("no page", str(caught.exception))
        with mock.patch.object(net, "get", side_effect=net.DownloadError("fandom.com answered HTTP 503")):
            with self.assertRaises(wiki.WikiError):
                wiki.images("Other")


if __name__ == "__main__":
    unittest.main()
