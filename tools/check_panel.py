"""Exercise the real panel in Chromium against a disposable localhost preview.

Requires Playwright and a Chromium browser. Never connects to a physical device.
"""
import argparse
from contextlib import contextmanager
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import time

from playwright.sync_api import expect, sync_playwright


ROOT = Path(__file__).resolve().parents[1]


@contextmanager
def preview():
    with tempfile.TemporaryDirectory(prefix='clockpit-browser-') as tmp:
        env = dict(os.environ, TEMP=tmp, TMP=tmp, TMPDIR=tmp)
        proc = subprocess.Popen([sys.executable, str(ROOT / 'tools/panel_preview.py'), '--port', '0'],
                                stdout=subprocess.PIPE, text=True, env=env)
        try:
            url = proc.stdout.readline().strip().split(' ')[-1]
            assert url.startswith('http://127.0.0.1:')
            yield url
        finally:
            proc.terminate()
            proc.wait(timeout=10)


def check(page, url, images):
    errors = []
    requests = []
    page.on('pageerror', lambda e: errors.append(str(e)))
    page.on('dialog', lambda d: d.accept())
    page.on('request', lambda r: requests.append(r.url))
    find = page.locator

    def snap(name, full=True):
        if images:
            expect(find('#toast')).to_be_hidden()
            page.screenshot(path=str(images / (name + '.png')), full_page=full)

    def size(width, height):
        page.set_viewport_size({'width': width, 'height': height})
        page.wait_for_timeout(120)
        assert page.evaluate('document.documentElement.scrollWidth <= innerWidth'), width
        assert page.evaluate("""() => [...document.querySelectorAll('.studio .bar,.player,.gallery .bar,.showbar,.head')]
            .every(el => el.scrollWidth <= el.clientWidth + 1)"""), width

    def wait(expression, timeout=6000):
        # The device CSP disallows the page-side eval in wait_for_function.
        deadline = time.monotonic() + timeout / 1000
        while not page.evaluate(expression):
            assert time.monotonic() < deadline, (expression, errors)
            page.wait_for_timeout(40)

    def ready():
        wait('!busy && online && !reading')

    page.goto(url)
    find('#password').fill('incorrect')
    find('#loginButton').click()
    expect(find('#loginError')).not_to_be_empty()
    find('#password').fill('clockpit-preview')
    find('#loginButton').click()
    expect(find('#dashboard')).to_be_visible()
    expect(find('#capture')).to_be_enabled()
    expect(find('[data-module]')).to_have_count(16)
    for width in (320, 360, 375, 390, 412, 768, 801, 920, 1024, 1180, 1280, 1366, 1440):
        size(width, 800)
    find('[data-module="7"]').click()
    wait('state.module===7 && hasFrame')
    before = page.evaluate('sequence')
    wait('sequence > ' + str(before))
    find('[data-mode="2"]').click()
    wait('state.mode===2 && hasFrame')
    find('#brightness').fill('64')
    wait('state.brightness===64')
    expect(find('#brightnessRaw')).to_have_text('64 / 255')
    size(1440, 980)
    snap('controls')
    size(390, 844)
    snap('mobile')
    find('#favorite').click()
    find('#onlyStars').click()
    expect(find('[data-module]')).to_have_count(1)
    find('#onlyStars').click()
    find('#scenes').click()
    find('#sceneName').fill('Test <scene>')
    find('#sceneForm [type=submit]').click()
    expect(find('.scene')).to_have_count(1)
    find('#closeDialog').click()
    find('#next').click()
    wait('state.module===8')
    find('#brighter').click()
    wait('state.brightness===65')
    find('#scenes').click()
    find('.scene button').first.click()
    wait('state.module===7 && state.brightness===64')
    find('#pauseButton').click()
    wait('state.paused')
    frozen = page.evaluate("document.getElementById('matrix').toDataURL()")
    page.wait_for_timeout(2500)
    assert frozen == page.evaluate("document.getElementById('matrix').toDataURL()")
    find('#pauseButton').click()
    wait('!state.paused')
    with page.expect_download() as downloaded:
        find('#capture').click()
    assert downloaded.value.path().read_bytes().startswith(b'\x89PNG')
    find('#expand').click()
    wait('expanded')
    page.keyboard.press('Escape')
    wait('!expanded')
    for mode in ('eco', 'off', 'on'):
        find('#toggleFeed').click()
        find('[data-feed="%s"]' % mode).click()
        if mode == 'off':
            expect(find('#capture')).to_be_disabled()
        else:
            expect(find('#capture')).to_be_enabled()
        ready()
    find('#theme').click()
    expect(find('html')).to_have_class('light')
    find('#theme').click()
    find('#language').click()
    expect(find('html')).to_have_attribute('lang', 'en')
    expect(find('#modeStat')).to_have_text('Animation + clock')
    page.reload()
    expect(find('#dashboard')).to_be_visible()
    expect(find('#favorite')).to_have_attribute('aria-pressed', 'true')
    find('#scenes').click()
    expect(find('.scene')).to_have_count(1)
    find('.scene .icon').click()
    expect(find('.scene')).to_have_count(0)
    find('#closeDialog').click()
    print('PASS login, matrix, responsive layouts, scenes, pause, PNG, themes and preview modes', flush=True)

    # Speed up only the test interval. Check two advances and manual cancellation.
    find('#interval').evaluate("e => e.options[e.selectedIndex].value = '0.9'")
    find('#show').click()
    wait('state.module===9', timeout=6500)
    find('#previous').click()
    wait('state.module===8 && !showTimer')
    find('#language').click()
    size(1440, 980)
    find('[data-tab="service"]').click()
    page.wait_for_timeout(400)
    snap('service')
    find('[data-tab="files"]').click()
    expect(find('.file-row')).to_have_count(33)
    page.wait_for_timeout(400)
    snap('files', False)
    find('#fileSearch').fill('mod_clock.py')
    expect(find('.file-row')).to_have_count(1)
    with page.expect_download() as original:
        find('.file-actions button').first.click()
    assert original.value.path().read_bytes() == (ROOT / 'animations/mod_clock.py').read_bytes()
    find('#fileSearch').fill('')
    find('#language').click()
    find('#uploadFile').set_input_files({'name': 'mod_panel_test.py', 'mimeType': 'text/x-python',
                                         'buffer': b'raise Exception("Do not execute uploads")\n'})
    expect(find('#targetPath')).to_have_value('animations/mod_panel_test.py')
    find('#uploadButton').click()
    expect(find('#updateBanner')).to_be_visible()
    find('#className').fill('PanelTest')
    find('#displayName').fill('Panel test')
    find('#registerButton').click()
    expect(find('#toast')).to_contain_text('registered')
    find('#applyUpdate').click()
    expect(find('#updateBanner')).to_be_hidden(timeout=12000)
    find('[data-tab="control"]').click()
    expect(find('[data-module]')).to_have_count(17)
    find('[data-module="15"]').click()
    expect(find('#moduleStat')).to_have_text('Panel test')
    expect(find('#capture')).to_be_disabled()
    find('[data-tab="service"]').click()
    find('#serviceButton').click()
    expect(find('#serviceBanner')).to_be_visible(timeout=12000)
    expect(find('#moduleStat')).to_have_text('Service')
    find('#restartButton').click()
    expect(find('#serviceBanner')).to_be_hidden(timeout=12000)
    find('[data-tab="control"]').click()
    expect(find('#capture')).to_be_enabled()
    find('#logout').click()
    expect(find('#login')).to_be_visible()
    assert all(r.startswith(url + '/') or r == url for r in requests)
    assert not errors, errors
    print('PASS slideshow, download, upload, registration, recovery and logout')


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--browser', help='Path to Chromium or Edge')
    parser.add_argument('--screenshots', action='store_true', help='Refresh docs/web-panel images from demo data')
    args = parser.parse_args()
    with preview() as origin, sync_playwright() as pw:
        browser = pw.chromium.launch(executable_path=args.browser)
        try:
            check(browser.new_page(locale='pl-PL'), origin, ROOT / 'docs/web-panel' if args.screenshots else None)
        finally:
            browser.close()
