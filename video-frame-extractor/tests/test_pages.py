import pytest

from src.download import DownloadError
from src.pages import site


def test_site():
    assert site('https://www.tiktok.com/@a/video/1') == site('https://vm.tiktok.com/x/') == 'tiktok'
    assert site('https://fb.watch/x/') == 'facebook'
    assert site('https://example.com/tiktok.com.mp4') is None and site('https://nottiktok.com/a') is None
    for u in ('https://youtu.be/x', 'https://www.instagram.com/reel/x/', 'https://x.com/a/status/1'):
        with pytest.raises(DownloadError):
            site(u)


def test_broken_link_fails_alone():   # ValueError here used to stop the whole run
    with pytest.raises(DownloadError):
        site('http://[bad')
