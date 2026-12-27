"""Exercise the real panel in Chromium against a disposable localhost preview.

Requires Playwright and a Chromium browser. Never connects to a physical device.
"""
import argparse
from base64 import b64decode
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
            page.screenshot(path=str(images / (name + '.png')), full_page=full, animations='disabled')

    def size(width, height):
        page.set_viewport_size({'width': width, 'height': height})
        page.wait_for_timeout(120)
        assert page.evaluate('document.documentElement.scrollWidth <= innerWidth'), width
        assert page.evaluate("""() => [...document.querySelectorAll('.studio .bar,.player,.gallery .bar,.showbar,.head,.timeline,.art-board .bar,.designer,.art-send')]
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
    expect(find('[data-module]')).to_have_count(18)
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
    find('[data-module="16"]').click()
    wait("state.effect==='boost' && state.section==='neon' && state.mode===2 && sequence!==null")
    expect(find('#flightStrip')).to_be_visible()
    expect(find('#effectButton')).to_have_text('Dopalacz')
    page.wait_for_timeout(450)
    snap('controls')
    # Typing in the launcher or cancelling a staged brightness must be local.
    commands = []
    page.on('request', lambda r: commands.append(r.post_data) if r.method == 'POST' else None)
    page.keyboard.press('Control+k')
    expect(find('#findQuery')).to_be_focused()
    find('#findQuery').fill('gra w zycie')
    expect(find('.find-row')).to_have_count(1)
    expect(find('.find-row')).to_contain_text('Gra w życie')
    find('#findQuery').fill('nonsens')
    expect(find('#noMatch')).to_be_visible()
    page.keyboard.press('Escape')
    find('#levelOpen').click()
    find('#levelValue').fill('256')
    expect(find('#levelApply')).to_be_disabled()
    find('#levels [value="9"]').click()
    expect(find('#levelPercent')).to_have_text('4%')
    page.keyboard.press('Escape')
    assert not commands
    find('#levelOpen').click()
    find('#levels [value="9"]').click()
    find('#levelApply').click()
    wait('state.brightness===9 && !busy && sequence!==null')
    assert len(commands) == 1
    assert any('live=1&pack=4' in r for r in requests)
    page.keyboard.press('/')
    find('#findQuery').fill('rainbow')
    expect(find('.find-row')).to_have_text('Tęcza')
    page.keyboard.press('Enter')
    wait('state.module===10 && !busy')
    find('#findOpen').click()
    find('#findQuery').fill('3d')
    expect(find('.find-row')).to_have_count(2)
    page.keyboard.press('ArrowDown')
    expect(find('.find-row[aria-selected="true"]')).to_contain_text('Tunel')
    page.keyboard.press('Enter')
    wait("state.module===16 && state.effect==='boost' && !busy")
    find('#levelOpen').click()
    find('#levelValue').fill('64')
    page.keyboard.press('Enter')
    wait('state.brightness===64 && !busy')
    print('PASS local search, keyboard navigation, cancel, value bounds and precise dimming', flush=True)
    find('#effectButton').click()
    wait("state.effect==='boosting' && !busy")
    expect(find('#effectButton')).to_be_disabled()
    find('[data-module="15"]').click()
    wait("state.effect==='portal' && state.module===15 && state.mode===2")
    find('#effectButton').click()
    wait("state.effect==='opening' && !busy")
    expect(find('#effectButton')).to_be_disabled()
    wait("state.effect==='flying'")
    find('[data-module="16"]').click()
    wait("state.effect==='boost' && state.module===16")
    print('PASS 3D flight controls, tunnel stages and portal', flush=True)
    # Drag the actual matrix and reset the case without changing the clock.
    expect(find('#depth')).to_have_attribute('aria-pressed', 'true')
    box = find('#matrix').bounding_box()
    x, y = box['x'] + box['width'] / 2, box['y'] + box['height'] / 2
    page.mouse.move(x, y)
    page.mouse.down()
    page.mouse.move(x + 95, y + 20, steps=5)
    page.mouse.up()
    wait('yaw > 0 && pitch < -16')
    find('#resetView').click()
    wait('yaw === -23 && pitch === -16')
    find('#depth').click()
    expect(find('#resetView')).to_be_hidden()
    find('#depth').click()
    size(390, 844)
    page.wait_for_timeout(600)
    expect(find('#depthLabel')).to_have_text('3D')
    snap('mobile', False)
    page.evaluate("document.querySelector('.gallery').scrollIntoView()")
    wait('!stageVisible && liveView() && !pocket.hidden')
    expect(find('#miniShell')).to_have_class('angled')
    expect(find('#miniName')).to_have_text('Tunel 3D')
    snap('mobile-gallery', False)
    initial_y = page.evaluate('scrollY')
    find('[data-module="15"]').click()
    wait("state.module===15 && !busy && !pocket.hidden")
    expect(find('#miniName')).to_have_text('Pulsar 3D')
    assert abs(page.evaluate('scrollY') - initial_y) <= 2
    find('#miniNext').click()
    wait('state.module===16 && !busy')
    find('#miniPause').click()
    wait('state.paused && !busy')
    find('#miniPause').click()
    wait('!state.paused && !busy')
    ready()
    count = len(requests)
    page.wait_for_timeout(2500)
    samples = [r for r in requests[count:] if 'live=1' in r]
    assert len(samples) == 1 and 'after=' not in samples[0], samples
    find('#miniReturn').click()
    wait('stageVisible && liveView() && sequence !== null')
    page.wait_for_timeout(750)
    expect(find('#miniPlayer')).to_be_hidden()
    find('[data-module="7"]').click()
    wait("state.module===7 && !state.effect && sequence!==null")
    expect(find('#flightStrip')).to_be_hidden()

    # The editor and GIF encoder should work without any upload to the clock.
    posted = []
    page.on('request', lambda r: posted.append(r.post_data) if r.method == 'POST' and r.url.endswith('/control') else None)
    find('[data-tab=create]').click()
    expect(find('#frameStrip button')).to_have_count(4)
    for width in (320, 355, 375, 390, 520, 768, 801, 820, 980, 1024, 1180, 1280, 1440):
        size(width, 860)
    size(1440, 980)
    page.wait_for_timeout(400)
    snap('studio')
    size(390, 844)
    snap('studio-mobile', False)
    size(1280, 920)
    with page.expect_download() as downloaded:
        find('#exportArt').click()
    gif = downloaded.value.path().read_bytes()
    assert gif.startswith(b'GIF89a\xc0\x00\xc0\x00') and gif.endswith(b';')
    assert gif.count(b'\x21\xf9\x04\x04\x20\x00\x00\x00') == 4
    first = page.evaluate("$('art').toDataURL()")
    find('#previewArt').click()
    wait("$('frameStrip').children[1].classList.contains('active')")
    find('#previewArt').click()
    find('#fromClock').click()
    expect(find('#frameStrip button')).to_have_count(1)
    find('#undo').click()
    assert page.evaluate("$('art').toDataURL()") == first
    find('#templates button').nth(1).click()
    assert page.evaluate("$('art').toDataURL()") != first
    find('#newArt').click()
    expect(find('#sendArt')).to_be_disabled()
    expect(find('#deleteFrame')).to_be_disabled()
    find('#mirror').click()
    find('#swatches button').nth(1).click()
    rect = find('#art').bounding_box()
    step = rect['width'] / 16
    x, y = rect['x'] + step * .5, rect['y'] + step * .5
    page.mouse.move(x, y)
    page.mouse.down()
    page.mouse.move(x + 3 * step, y)
    page.mouse.up()
    pixels = """()=>Array.from({length:16},(_,i)=>
        $('art').getContext('2d').getImageData(25+i*50,25,1,1).data[0]>220)"""
    assert page.evaluate(pixels) == [True] * 4 + [False] * 8 + [True] * 4
    page.keyboard.press('Control+z')
    expect(find('#sendArt')).to_be_disabled()
    page.keyboard.press('Control+y')
    expect(find('#sendArt')).to_be_enabled()
    find('#mirror').click()
    find('#addFrame').click()
    expect(find('#frameStrip button')).to_have_count(2)
    find('[data-brush=fill]').click()
    page.mouse.click(x + 8 * step, y)
    assert all(page.evaluate(pixels))
    find('[data-brush=erase]').click()
    page.mouse.click(x + 3 * step, y)
    assert not page.evaluate(pixels)[3]
    find('#clear').click()
    assert not any(page.evaluate(pixels))
    find('#deleteFrame').click()
    expect(find('#frameStrip button')).to_have_count(1)
    find('#artFile').set_input_files({'name': 'sample.png', 'mimeType': 'image/png',
                                      'buffer': b64decode(first.split(',')[1])})
    expect(find('#toast')).to_contain_text('16 × 16')
    expect(find('#sendArt')).to_be_enabled()
    find('#undo').click()
    find('#saveArt').click()
    find('#projectName').fill('<img> test')
    find('#projectForm [type=submit]').click()
    expect(find('#projectCount')).to_have_text('1')
    find('[data-kind=text]').click()
    find('#message').fill('ZAŻÓŁĆ GĘŚLĄ JAŹŃ ♥')
    find('[data-scale="2"]').click()
    find('#speed').select_option('slow')
    expect(find('#clipDuration')).to_have_value('60')
    expect(find('#sendArt')).to_be_enabled()
    find('#message').fill('x' * 26)
    expect(find('#sendArt')).to_be_disabled()
    find('#message').fill('🙂')
    expect(find('#sendArt')).to_be_disabled()
    find('[data-scale="1"]').click()
    find('#message').fill('CZEŚĆ!')
    find('#speed').select_option('normal')
    find('#clipDuration').select_option('5')
    expect(find('#sendArt')).to_be_enabled()
    assert not posted
    find('#sendArt').click()
    wait("tab==='control' && state.studio?.kind==='text' && sequence!==null")
    expect(find('#clipBanner')).to_be_visible()
    assert len(posted) == 1 and len(posted[0]) < 1024 and 'CZE' not in posted[0]
    wait('!state.studio && state.module===7 && state.brightness===64 && state.mode===2', timeout=9000)
    assert len(posted) == 1, 'Clock must resume without a stop request'
    find('[data-tab=create]').click()
    find('#projects').click()
    expect(find('#projectList img')).to_have_count(0)
    find('#projectList .scene button').first.click()
    expect(find('#frameStrip button')).to_have_count(1)
    find('#sendArt').click()
    wait("tab==='control' && state.studio?.kind==='pixels' && sequence!==null")
    data = b64decode(page.evaluate("btoa(lastPixels.raw)"))
    # The first row is reversed. Only eight red LEDs were painted, four per end.
    assert data == bytes([13, 64, 19]) * 4 + bytes(8 * 3) + bytes([13, 64, 19]) * 4 + bytes(240 * 3)
    find('#endClip').click()
    wait('!state.studio && state.module===7 && state.mode===2')
    find('[data-tab=create]').click()
    find('#projects').click()
    find('#projectList .icon').click()
    expect(find('#projectList .scene')).to_have_count(0)
    find('#closeProjects').click()
    find('[data-tab=control]').click()
    wait('hasFrame && sequence!==null')
    print('PASS 3D, phone dock, editor, GIF, local import, Polish text, LED bytes and return', flush=True)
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
    find('#findOpen').click()
    find('#findQuery').fill('Test <scene>')
    expect(find('.find-row')).to_have_count(1)
    expect(find('.find-row scene')).to_have_count(0)
    find('.find-row').click()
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
    total = sum(len(list((ROOT / folder).glob('*.py'))) for folder in ('core', 'animations')) + 2
    expect(find('.file-row')).to_have_count(total)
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
    expect(find('[data-module]')).to_have_count(19)
    find('[data-module="17"]').click()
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
